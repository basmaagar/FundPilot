"""FundPilot - assistant : une conversation (agents LangGraph) qui vous interroge, classe les programmes, répond avec des sources
et prépare un dossier de candidature pour chaque programme que vous confirmez (il faut une identité vérifiée)."""
import json
import os
import secrets
from datetime import date
import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from agents import schema, tools as atools
from agents.graph import Deps
from agents.llm import GeminiLLM, LLM
from agents.pack import pack_markdown
from agents.runner import Assistant
from dossier import agent as dag, fields as dfields, templates as dtpl
from kb import documents as kbdocs
from kb import eligibility as elig
from rag.search import Retriever
from delivery import receipt as dreceipt
from submitter import history as shistory, job as sjob
from submitter.run import PROGRAM_TEXT
from ui import labels as FRL, views
from kb import goal as kgoal
from ui.services import get_delivery

st.set_page_config(page_title="FundPilot - assistant", layout="wide")
from ui import theme
theme.apply()
theme.topbar()
ss = st.session_state


@st.cache_resource(show_spinner="Chargement de l'index de recherche...")
def get_retriever():
    return Retriever()


@st.cache_resource
def get_assistant(key, use_llm):
    llm = GeminiLLM(key) if (use_llm and key) else LLM()
    return Assistant(Deps(kb=elig.load_kb(), retriever=get_retriever(), llm=llm, key=key or None, delivery=get_delivery(), lang="fr"))


def secret_key():
    try:
        return st.secrets.get("GEMINI_API_KEY")
    except Exception:
        return None


KEY = ss.get("gem_key") or os.environ.get("GEMINI_API_KEY") or secret_key() or ""
use_llm = bool(ss.get("use_llm_box", True)) and bool(KEY)
R = get_retriever()

A = get_assistant(KEY if use_llm else "", bool(use_llm and KEY))
from ui import persist
thread = persist.restore(ss)

# identity from the main page (verified = face match + liveness)
verified = bool(ss.get("face", {}).get("match") and ss.get("liveness"))
identity = {"verified": verified, "data": ss.get("confirmed", {})}
if "stage_asst" not in ss:
    ss["stage_asst"] = "dossier"
SEND = ss["stage_asst"] == "send"
theme.stepper(4 if SEND else 3)
if SEND:
    theme.heading("Étape V · Envoi", "Envoyer votre dossier", "L'agent remplit le formulaire du portail avec votre identité vérifiée et vos documents. "
                  "Rien n'est transmis avant votre approbation.")
else:
    theme.heading("Étape IV · Dossier", "Préparer votre dossier", "Choisissez les programmes retenus, répondez aux questions manquantes, "
                  "puis FundPilot rédige les documents Word en français.")
if not A.started(thread):
    A.start(thread, identity)
elif verified and not A.state(thread).get("identity", {}).get("verified"):
    A.set_identity(thread, identity)
if verified:
    st.caption("Identité vérifiée : les dossiers peuvent être préparés et envoyés.")
else:
    st.warning("Pour créer votre dossier complet, confirmez d'abord votre identité (étape III).")
    if st.button("Vérifier mon identité", type="primary", key="to_identity"):
        st.switch_page("pages/4_Identite.py")

state = A.state(thread)
# 1. what the Goal page collected becomes the profile (once per distinct set of answers; the answers are kept for a refresh)
_sig = json.dumps(ss.get("goal_profile") or {}, sort_keys=True, default=str)
if ss.get("goal_profile") and ss.get("_goal_sig") != _sig:
    A.set_profile(thread, ss["goal_profile"])
    ss["_goal_sig"] = _sig
    state = A.state(thread)
# 2. what the verified ID card gives for free (age, sex): added when missing, never over something already known
_known = state.get("profile", {})
_free = {k: v for k, v in atools.identity_profile(identity, date.today()).items() if k not in _known} if verified else {}
if _free:
    A.set_profile(thread, _free)
    state = A.state(thread)
if ss.get("goal_route"):
    _gr = ss["goal_route"]
    st.info(f"Depuis votre objectif : **{_gr['name']}**. Les programmes de cette piste sont déjà retenus ci-dessous.")
KB = elig.load_kb()
SOURCES = {s["id"]: s for s in KB["sources"]}
PROGS = {p["id"]: p for p in KB["programs"]}
profile_now = state.get("profile", {})
results = elig.evaluate_all(profile_now, KB)

PORTAL_URL_DEFAULT = os.environ.get("FUNDPILOT_PORTAL_URL", "https://basmaagar.github.io/guichet-demo/")
SUBMIT_PROGRAMS = tuple(PROGRAM_TEXT)                 # the demo portal has a form for each of the 13 programmes
_frag = getattr(st, "fragment", None) or getattr(st, "experimental_fragment", None)


STATUS_FR = {"error": "erreur", "cannot_continue": "impossible de continuer", "refused": "refusé", "declined": "refusé par vous", "stopped": "arrêté"}


def portal_live(pid):
    """Follows the running agent: steps so far, and the question it is waiting on."""
    d = ss.get("sub_job", {}).get(pid)
    if not d:
        return
    stt = sjob.state(d)
    ev = stt.get("events", [])
    res, pend = stt.get("result"), stt.get("pending")
    if ev:
        st.caption(f"{len(ev)} étape(s) faite(s). Dernière : {ev[-1]['tool']} {ev[-1].get('label') or ''}")
    if pend and pend["type"] == "human":
        st.warning("Une personne doit faire cette étape dans la fenêtre du navigateur : " + pend["question"])
    elif pend and pend["type"] == "approve":
        st.warning("Tout est rempli. Vérifiez le résumé, puis approuvez ou refusez l'envoi.")
        with st.expander("Résumé de ce qui sera envoyé au portail", expanded=True):
            st.text(pend["summary"][:4000])
        c1, c2 = st.columns(2)
        if c1.button("Approuver et soumettre", type="primary", key=f"ok_{pid}"):
            sjob.answer(d, True)
            st.rerun()
        if c2.button("Ne pas soumettre", key=f"no_{pid}"):
            sjob.answer(d, False)
            st.rerun()
    elif pend and pend["type"] == "ask":
        st.info(pend["question"])
        k = pend["kind"]
        if k == "confirm":
            c1, c2 = st.columns(2)
            if c1.button("Oui, je confirme", key=f"y_{pid}"):
                sjob.answer(d, True)
                st.rerun()
            if c2.button("Non", key=f"n_{pid}"):
                sjob.answer(d, False)
                st.rerun()
        elif k == "choice" or pend.get("options"):
            pick = st.selectbox("Votre choix", pend["options"], key=f"c_{pid}")
            if st.button("Envoyer ce choix", key=f"cs_{pid}"):
                sjob.answer(d, pick)
                st.rerun()
        elif k == "file":
            up = st.file_uploader("Un fichier PDF ou Word", type=["pdf", "docx"], key=f"fu_{pid}")
            if up is not None and st.button("Envoyer ce fichier", key=f"fs_{pid}"):
                dest = Path(d) / ("upload_" + "".join(ch for ch in up.name if ch.isalnum() or ch in "._-"))
                dest.write_bytes(up.getvalue())
                sjob.answer(d, str(dest))
                st.rerun()
        else:
            txt = st.text_input("Votre réponse", key=f"t_{pid}")
            if st.button("Envoyer", key=f"ts_{pid}") and txt.strip():
                sjob.answer(d, txt.strip())
                st.rerun()
    if res:
        if res["status"] == "submitted":
            st.success(f"Soumis. Référence du récépissé : {res['reference']}" + (" (vérifiée par rapport à vos données)" if res.get("verified") else ""))
            for pr in res.get("problems", []):
                st.error(pr)
            confirmation(pid, res)
        else:
            st.error(f"Non soumis : {STATUS_FR.get(res['status'], res['status'])}. {res.get('summary') or ''}")
            if res["status"] == "error":
                st.code(sjob.worker_log(d) or "(pas de journal)")
        if st.button("Fermer cette exécution", key=f"close_{pid}"):
            sjob.clean(d)
            ss["sub_job"].pop(pid, None)
            st.rerun()
    elif not stt.get("alive", True):
        st.error("L'agent s'est arrêté de façon inattendue.")
        st.code(sjob.worker_log(d) or "(pas de journal)")


def confirmation(pid, res):
    """Once per receipt: write it in the local history and, if an address was given, queue the confirmation email (n8n + Gmail)."""
    ref = res["reference"]
    info = ss.setdefault("sub_notify", {}).get(pid, {})
    docs = info.get("docs", [])
    dl = get_delivery()
    if not shistory.has(ref):
        shistory.add(ref, pid, PROGS[pid]["name"], res.get("verified"), docs)
    to, rid = info.get("to"), ss.setdefault("sub_mail", {}).get(ref)
    if to and not rid and res.get("verified"):
        try:
            rec = dreceipt.send_receipt(dl, to, PROGS[pid]["name"], ref, res.get("verified"), docs,
                                        cin=identity.get("data", {}).get("cin_number"), program_id=pid)
            rid = ss["sub_mail"][ref] = rec["request_id"]
            shistory.add(ref, pid, PROGS[pid]["name"], res.get("verified"), docs, email_request=rid, email_domain=to.split("@")[1].lower())
        except dreceipt.DeliveryError as e:
            st.warning(f"L'e-mail de confirmation n'a pas été envoyé : {e}")
    if rid:
        stt = dl.status(rid) or {}
        label = {"queued": "envoi en cours par n8n...", "sent": "envoyé", "failed": "ÉCHEC", "unknown": "pas de réponse de n8n (vérifiez ses exécutions)"}.get(stt.get("status"), stt.get("status"))
        (st.error if stt.get("status") in ("failed", "unknown") else st.info)(f"E-mail de confirmation à {to or 'vous'} : {label}" + (f" ({stt['detail']})" if stt.get("detail") else ""))
    elif to and not res.get("verified"):
        st.warning("Pas d'e-mail de confirmation : le récépissé ne correspond pas à vos données, vérifiez-le d'abord sur le portail.")


if _frag:
    portal_live = _frag(run_every=1.5)(portal_live)


def history_list(pid):
    rows = [r for r in shistory.all_records() if r.get("program_id") == pid]
    if not rows:
        return
    st.markdown("**Soumissions précédentes**")
    dl = get_delivery()
    for r in rows[:10]:
        mail = ""
        if r.get("email_request"):
            mail = " | e-mail : " + str((dl.status(r["email_request"]) or {}).get("status", "?"))
        st.caption(f"{r['at']}  {r['reference']}  {'récépissé conforme' if r.get('verified') else 'récépissé NON conforme'}  {len(r.get('documents', []))} document(s){mail}")


def portal_section(pid, prog, out, chosen, record):
    st.divider()
    st.markdown("**Soumettre au portail de démonstration**")
    if pid not in SUBMIT_PROGRAMS:
        st.caption("Le portail de démonstration n'a pas de formulaire pour ce programme.")
        return
    if not identity.get("verified"):
        st.info("Vérifiez d'abord votre identité : l'agent n'utilise que des données d'identité vérifiées.")
        return
    if out["report"]["ready_count"] < out["report"]["total"]:
        st.warning("Certains documents sont incomplets (voir le rapport). Vous pouvez essayer, mais le portail risque de refuser la demande.")
    st.caption("Une fenêtre de navigateur s'ouvre sur cet ordinateur et l'agent remplit le formulaire du portail avec votre identité vérifiée, vos réponses et ces documents. "
               "Il vous demande tout ce qu'il ne sait pas, et rien n'est envoyé avant votre approbation. Utilisez uniquement le portail de démonstration avec des données de test.")
    if st.session_state.get("sub_job", {}).get(pid):
        portal_live(pid)
        return
    url = st.text_input("Adresse du portail", PORTAL_URL_DEFAULT, key=f"purl_{pid}")
    dl = get_delivery()
    mail_ok = bool(dl.enabled and dl.webhook_url)
    to = st.text_input("Envoyer un e-mail de confirmation à (facultatif)", (record or {}).get("email", "") if mail_ok else "", key=f"pto_{pid}",
                       disabled=not mail_ok, help="Envoyé via n8n et Gmail une fois le récépissé du portail lu et conforme à vos données. "
                       "Il contient la référence, les noms des documents et un numéro de CIN masqué.")
    if not mail_ok:
        st.caption("Les e-mails de confirmation nécessitent n8n (FUNDPILOT_N8N_WEBHOOK_URL). La soumission reste enregistrée dans l'historique ci-dessous.")
    pol = st.radio("Qui remplit le formulaire", ["Règles (sans modèle, gratuit)", "Gemini (s'adapte à d'autres portails)"], key=f"ppol_{pid}", horizontal=True,
                   disabled=not KEY)
    if st.button("Remplir le portail", type="primary", key=f"fill_{pid}"):
        files = {did: (dtpl.FILENAMES[did] + ".docx", out["files"][dtpl.FILENAMES[did] + ".docx"]) for did in chosen
                 if dtpl.FILENAMES[did] + ".docx" in out["files"]}
        d = sjob.start(url.strip(), pid, "gemini" if pol.startswith("Gemini") else "rules", identity, state.get("profile", {}),
                       record or {}, files, key=KEY if pol.startswith("Gemini") else None)
        ss.setdefault("sub_job", {})[pid] = d
        import hashlib
        ss.setdefault("sub_notify", {})[pid] = {"to": to.strip() or None,
            "docs": [(n, hashlib.sha256(b).hexdigest()) for _, (n, b) in sorted(files.items())]}
        st.rerun()
    history_list(pid)


# ---- programmes retenus : ceux du parcours Goal, ceux confirmés dans l'aide, ou ceux choisis ici -----------------------
dtpl_ids = {pid for pid in PROGS if any(d["id"] in dtpl.BUILDERS for d in kbdocs.resolve(PROGS[pid], profile_now))}
confirmed_in_chat = list(state.get("packs", {}))
route_ids = [x for x in (ss.get("goal_route") or {}).get("ids", []) if x in dtpl_ids]
sel_now = [x for x in ss.get("sel_programs", []) if x in dtpl_ids]
new_chat = [c for c in confirmed_in_chat if c not in ss.get("_seen_chat", [])]
add = list(new_chat)
if ss.get("_route_sig") != route_ids:                   # a new route from the Goal page: keep it AND whatever was already chosen
    add += route_ids
    ss["_route_sig"] = route_ids
ss["sel_programs"] = [x for x in dict.fromkeys(sel_now + add) if x in dtpl_ids]
ss["_seen_chat"] = confirmed_in_chat


def _show(k, v):
    if isinstance(v, bool):
        return "oui" if v else "non"
    if isinstance(v, list):
        return ", ".join(str(schema.FR.option(k, x)) if isinstance(x, str) else str(x) for x in v)
    return str(schema.FR.option(k, v)) if isinstance(v, str) else str(v)


def pname(pid):
    return PROGS[pid].get("name_fr") or PROGS[pid]["name"]


def go(stage):
    ss["stage_asst"] = stage
    st.rerun()


llm = GeminiLLM(KEY) if (use_llm and KEY) else None

if not SEND:
    st.multiselect("Programmes retenus", [p for p in PROGS if p in dtpl_ids], key="sel_programs", format_func=pname,
                   help="Seuls les programmes pour lesquels FundPilot sait rédiger des documents sont proposés.")
    sel = ss["sel_programs"]
    if not sel:
        st.info("Choisissez au moins un programme. Pour comparer, ouvrez « Comparer tous les programmes » plus bas, "
                "ou revenez à l'étape Projet pour qu'on vous propose les meilleures pistes.")
    _got = [f"{kgoal.fieldname(k, 'fr')} : {_show(k, v)}" for k, v in profile_now.items() if k in schema.LABEL]
    if _got:
        st.caption("**Déjà repris de votre projet et de votre identité :** " + " · ".join(_got))
    with st.expander("Compléter mon profil"):
        st.caption("Remplissez ce que vous savez et laissez le reste : le vérificateur indique alors ce qui reste à confirmer au lieu de deviner.")
        ver = ss.setdefault("pf_ver", 0)
        values = views.profile_form(profile_now, ver)
        if st.button("Enregistrer mon profil", type="primary"):
            _, bad = A.set_profile(thread, values)
            for k, why in bad.items():
                st.error(f"{kgoal.fieldname(k, 'fr')} : {why}")
            ss.pf_ver = ver + 1
            if not bad:
                st.rerun()
    for pid in sel:
        prog, profile = PROGS[pid], state.get("profile", {})
        resolved = [d for d in kbdocs.resolve(prog, profile) if d["id"] in dtpl.BUILDERS]
        with st.expander(f"{prog.get('name_fr') or prog['name']} : {len(resolved)} document(s) que FundPilot peut rédiger", expanded=len(sel) == 1):
            if not resolved:
                st.write("FundPilot n'a pas encore de modèle pour les documents de ce programme.")
                continue
            if prog["application_requirements"]["documents_status"] != "published":
                st.caption("Aucune liste officielle de documents n'est publiée pour ce programme : la liste ci-dessous mélange documents rapportés et usuels. Confirmez-la auprès de la banque.")
            labels = {d["id"]: f"{dtpl.FILENAMES[d['id']].replace('_', ' ')}  [{views.TAG[d['confidence']]}]" for d in resolved}
            chosen = st.multiselect("Documents à construire", list(labels), default=list(labels), format_func=labels.get, key=f"docs_{pid}")
            store = ss.setdefault("dossiers", {})
            dos = dag.Dossier.from_dict(store[pid]) if pid in store and store[pid]["doc_ids"] == chosen else dag.Dossier(chosen, (store.get(pid) or {}).get("record"))
            mode = st.radio("Comment voulez-vous fournir les informations du projet ?", ["Téléverser mon business plan (.docx, .pdf, .txt)", "Répondre aux questions"], key=f"mode_{pid}")
            if mode.startswith("Téléverser"):
                up = st.file_uploader("Business plan", type=["docx", "pdf", "txt", "md"], key=f"up_{pid}")
                if up is not None and st.button("Lire ce document", key=f"read_{pid}"):
                    try:
                        st.success(dos.load_upload(up.name, up.getvalue(), llm))
                        if dos.rejected:
                            st.caption("Non retenu (introuvable dans le document ou invalide) : " + ", ".join(dfields.BY_KEY[k]["label"] for k in dos.rejected))
                    except dag.UploadError as e:
                        st.error(str(e))
                    store[pid] = dos.to_dict()
                if not llm:
                    st.caption("Sans clé Gemini, seules les lignes écrites « Libellé : valeur » sont reconnues. Avec une clé, le modèle lit le texte libre, et chaque nombre qu'il renvoie doit figurer dans votre document.")
            key, question = dos.question()
            if key:
                st.write(f"**{len(dos.missing())} information(s) manquante(s) pour ces documents.**")
                with st.form(f"q_{pid}_{key}", clear_on_submit=True):
                    ans = st.text_area(question, height=90)
                    if st.form_submit_button("Enregistrer cette réponse") and ans.strip():
                        ok, note = dos.answer(key, ans)
                        store[pid] = dos.to_dict()
                        (st.toast if ok else st.error)(note)
                        st.rerun()
            else:
                st.success("Tout ce qu'il faut pour les documents choisis est renseigné.")
            store[pid] = dos.to_dict()
            ss.setdefault("dossier_chosen", {})[pid] = chosen
            if st.button("Construire le dossier", key=f"build_{pid}", type="primary", disabled=not (chosen and verified),
                         help=None if verified else "L'identité doit être vérifiée pour créer le dossier."):
                with st.spinner("Rédaction des documents..."):
                    out = dag.build_all(dos, prog, identity, state.get("profile", {}), llm)
                ss.setdefault("dossier_out", {})[pid] = out
                A.set_dossier_files(thread, pid, out["files"])
            out = ss.get("dossier_out", {}).get(pid)
            if out:
                rep = out["report"]
                st.write(f"**{rep['ready_count']} documents sur {rep['total']} sont complets.** Ouvrez d'abord le rapport.")
                for lvl, text in rep["findings"]:
                    (st.error if lvl == "error" else st.warning)(text)
                cols = st.columns(3)
                for i, (name, data) in enumerate(sorted(out["files"].items())):
                    cols[i % 3].download_button(name, data, file_name=name, key=f"f_{pid}_{name}",
                                                mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document")
                st.caption("Ces fichiers sont désormais joints quand vous me demandez d'envoyer le dossier par e-mail.")


    outs = ss.get("dossier_out", {})
    ready = [x for x in sel if x in outs]
    st.write("")
    c1, c2, _ = st.columns([1, 1.6, 2])
    if c1.button("Retour", key="back_to_id"):
        st.switch_page("pages/4_Identite.py")
    if c2.button("Continuer : envoi", type="primary", disabled=not ready, key="to_send",
                 help=None if ready else "Construisez d'abord au moins un dossier."):
        go("send")
else:
    sel = [x for x in ss.get("sel_programs", []) if x in ss.get("dossier_out", {})]
    if not sel:
        st.info("Aucun dossier n'est encore construit. Revenez à l'étape Dossier.")
    for pid in sel:
        st.subheader(pname(pid))
        record = (ss.get("dossiers", {}).get(pid) or {}).get("record")
        portal_section(pid, PROGS[pid], ss["dossier_out"][pid], ss.get("dossier_chosen", {}).get(pid, []), record)
    deliveries = A.deliveries(thread)
    if deliveries:
        st.subheader("E-mails")
        for dv in deliveries:
            st.write(f"{dv['status']} : {', '.join(dv['program_ids'])} -> @{dv['recipient_domain']}" + (f" ({dv['detail']})" if dv.get("detail") else ""))
        st.button("Actualiser le statut")
    st.write("")
    if st.button("Retour au dossier", key="back_to_dossier"):
        go("dossier")

# ---- panneau d'aide : questions sourcées, comparaison des programmes, réglages -------------------------------------------
st.write("")
with st.expander("Poser une question"):
    st.caption("Réponses tirées de la base de connaissances, avec leurs sources. Elles n'ont aucun effet sur l'éligibilité, décidée par le moteur de règles.")
    msgs = [m for m in state.get("log", [])][-6:]
    for m in msgs:
        with st.chat_message("user" if m["role"] == "user" else "assistant"):
            st.markdown(m["text"].replace("\n", "  \n")[:1800])
    with st.form("help_q", clear_on_submit=True):
        q = st.text_input("Votre question", placeholder="Par exemple : quels documents faut-il pour Intelaka ?")
        if st.form_submit_button("Envoyer") and q.strip():
            with st.spinner("Recherche..."):
                A.send(thread, q.strip())
            st.rerun()

with st.expander("Comparer tous les programmes"):
    n = {v: sum(r["verdict"] == v for r in results) for v in views.VERDICT}
    c1, c2, c3 = st.columns(3)
    c1.metric("Éligibles", n["eligible"]); c2.metric("À confirmer", n["unknown"]); c3.metric("Non éligibles", n["ineligible"])
    for r in results:
        views.program_card(r, PROGS[r["program_id"]], SOURCES, profile_now)
    st.caption("Indications issues d'un vérificateur de règles et d'une base aux sources datées, pas une décision officielle.")

with st.expander("Réglages avancés"):
    st.text_input("Clé API Gemini", type="password", key="gem_key",
                  help="Ou définissez GEMINI_API_KEY / .streamlit/secrets.toml. Sans clé, tout fonctionne quand même, sans la lecture de texte libre.")
    st.checkbox("Utiliser Gemini (comprend le texte libre, explique, répond)", value=True, disabled=not KEY, key="use_llm_box")
    st.caption("L'IA extrait seulement des valeurs de vos phrases et répond à partir de la base. L'éligibilité est décidée par le moteur de règles, jamais par l'IA.")
    avail = R.available()
    st.caption("Recherche : **" + ("hybride (" + "/".join(avail) + " embeddings + mots-clés)" if avail else "mots-clés seulement") + "**"
               + ("" if avail else " - lancez `python -m rag.build_index --provider gemini`") + (f" - index périmé pour {R.stale} : reconstruisez-le" if R.stale else ""))
    st.caption("Moteur de graphe : " + ("LangGraph" if A.backend == "langgraph" else "intégré"))
    if st.button("Recommencer à zéro"):
        A.delete(thread)
        persist.reset(ss)
        for k in ("sel_programs", "stage_asst", "dossier_out", "dossiers", "dossier_chosen", "goal_route"):
            ss.pop(k, None)
        st.rerun()

persist.save(ss)   # keep ID result, dossier answers and files across a browser refresh (memory only)
