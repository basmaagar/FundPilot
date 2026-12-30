"""FundPilot - assistant : une conversation (agents LangGraph) qui vous interroge, classe les programmes, répond avec des sources
et prépare un dossier de candidature pour chaque programme que vous confirmez (il faut une identité vérifiée)."""
import re
import os
import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from agents.graph import Deps
from agents.llm import GeminiLLM, LLM
from rag.gemini import api_key as gemini_api_key, key_status
from agents.pack import pack_markdown
from agents.runner import Assistant
from dossier import cv as cvmod
from dossier import agent as dag, fields as dfields, pieces as dpieces, specimens as dspec
from kb import eligibility as elig
from rag.search import Retriever
from submitter import facts as SF, history as shistory, job as sjob, needs as SN, policy as SPOL
from submitter.run import PROGRAM_TEXT
from services import dossier as dsvc, portal as psvc
from services.texts import PROGS, SOURCES, pname
from ui import views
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


if secret_key():
    os.environ.setdefault("GEMINI_API_KEY", secret_key())     # clés : .env ou secrets Streamlit, jamais saisies dans l'interface
KEY = gemini_api_key() or ""
use_llm = bool(KEY)
R = get_retriever()

A = get_assistant(KEY if use_llm else "", bool(use_llm and KEY))
from ui import persist
thread = persist.restore(ss)
psvc.forget_orphans(ss)                                    # après un rechargement : les agents restés seuls s'arrêtent, avec leurs documents

# identity from the main page (verified = face match + liveness)
identity = dsvc.identity_of(ss)
verified = identity["verified"]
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
state = dsvc.sync(ss, A, thread)                         # identité vérifiée, réponses de l'étape Piste, âge et sexe de la carte
if verified:
    st.caption("Identité vérifiée : les dossiers peuvent être préparés et envoyés.")
else:
    st.warning("Pour créer votre dossier complet, confirmez d'abord votre identité (étape III).")
    if st.button("Vérifier mon identité", type="primary", key="to_identity"):
        st.switch_page("pages/4_Identite.py")

if ss.get("goal_route"):
    _gr = ss["goal_route"]
    st.info(f"Depuis votre objectif : **{_gr['name']}**. Les programmes de cette piste sont déjà retenus ci-dessous.")
KB = elig.load_kb()
profile_now = state.get("profile", {})
results = elig.evaluate_all(profile_now, KB)

PORTAL_URL_DEFAULT = psvc.default_url()
SUBMIT_PROGRAMS = tuple(PROGRAM_TEXT)                 # the demo portal has a form for each programme
_frag = getattr(st, "fragment", None) or getattr(st, "experimental_fragment", None)


STATUS_FR = psvc.STATUS_FR


def _icon(e):
    return "✅" if e.get("ok") else "⚠️"


def _line(e):
    bits = [f"`{e['tool']}`"]
    if e.get("label"):
        bits.append(str(e["label"]))
    if e.get("source"):
        bits.append("← " + ", ".join(e["source"] if isinstance(e["source"], list) else [e["source"]]))
    if e.get("file"):
        bits.append(str(e["file"]))
    if e.get("error"):
        bits.append("— " + str(e["error"]))
    return f"{e['i']}. {_icon(e)} " + " · ".join(bits)


def steps_view(ev, running):
    """The agent's tool calls, as they happen: the tool, the field's label, the fact it came from. Never the typed value."""
    if not ev:
        return
    with st.expander(f"Ce que fait l'agent : {len(ev)} appel(s) d'outil" + (" (en cours)" if running else ""), expanded=running):
        st.markdown("\n".join(_line(e) for e in ev[-60:]))
        st.caption("Chaque saisie cite le fait dont elle vient. Les valeurs saisies ne sont pas affichées ici.")


def missing_form(pid, d, res, prog, out, chosen, record):
    """What the run could not fill: asked once, then the run starts again from the answers."""
    miss = res.get("missing") or []
    st.warning("L'agent s'est arrêté AVANT l'envoi : il manque " + str(len(miss)) + " information(s). Complétez-les, puis relancez : rien n'a été envoyé au portail.")
    ans = ss.setdefault("portal_ans", {}).setdefault(pid, {})
    held = ss.setdefault("pieces", {}).setdefault(pid, {})
    with st.form(f"miss_{pid}"):
        vals, files, consent = {}, {}, None
        for i, m in enumerate(miss):
            key = f"{pid}_{i}"
            if m["kind"] == "confirm":
                consent = st.checkbox("J'autorise l'agent à cocher en mon nom les déclarations sur l'honneur et les conditions générales (je les ai lues).", key=f"mc_{key}")
            elif m["kind"] == "file":
                doc = next((dd for rx, dd in SPOL.DOC_RULES if re.search(rx, SPF.plain(m["label"]))), None)
                files[m["label"]] = (doc, st.file_uploader(m["label"] + (" (obligatoire)" if True else ""), type=["pdf", "png", "jpg", "jpeg"], key=f"mf_{key}"))
            elif m["kind"] == "choice" and m.get("options"):
                vals[m["label"]] = st.selectbox(m["label"], m["options"], key=f"ms_{key}")
            else:
                vals[m["label"]] = st.text_input(m["label"], key=f"mt_{key}", help=m.get("hint") or None)
        if st.form_submit_button("Compléter et relancer", type="primary"):
            bad = []
            for lab, v in vals.items():
                k = SN.key_for_label(lab, pid)
                err = SN.validate(k, v) or ("Réponse vide." if k.startswith("extra:") and not str(v).strip() else "")
                if err:
                    bad.append(f"{lab} : {err}")
                else:
                    ans[k] = v
            for lab, (doc, up) in files.items():
                if up is None:
                    continue
                ok_, why, name_, data_ = dpieces.receive(up.name, up.getvalue())
                if not ok_:
                    bad.append(f"{lab} : {why}")
                elif doc:
                    held[doc] = (name_, data_)
                else:
                    bad.append(f"{lab} : cette pièce n'est pas dans la liste de FundPilot ; joignez-la depuis la page Pièces justificatives.")
            if consent:
                ss.setdefault("portal_consent", {})[pid] = True
            if bad:
                for b_ in bad:
                    st.error(b_)
            else:
                sjob.clean(d)
                launch(pid, prog, out, chosen, record)


def stop_button(pid, where, key):
    """Always within reach while the agent works: it is killed at once, the stop is written in the audit log."""
    if where.button("Arrêter", key=f"{key}_{pid}", help="Ferme tout de suite l'agent et son navigateur. L'état est gardé."):
        psvc.arreter(ss, pid)
        st.rerun()


def review(pid, t):
    """Exactly what will be sent: every field and document, the values hidden until the person asks to see them."""
    show = st.checkbox("Afficher les valeurs (elles ne sont visibles que sur cet écran)", key=f"voir_{pid}_{t['empreinte'][:8]}")
    pieces = sum(x["nature"] == "piece" for x in t["liste"])
    st.markdown("**Ce qui sera transmis au portail**")
    st.caption(f"{len(t['liste']) - pieces} champ(s) et {pieces} pièce(s), relevés dans le portail lui-même. Rien d'autre n'est envoyé.")
    st.dataframe([{"Page": x["page"], "Type": psvc.NATURES[x["nature"]] + (" (caché)" if x["cache"] else ""), "Champ ou pièce": x["libelle"],
                   "Valeur": f"{x['valeur']} ({x['taille']} octets)" if x["nature"] == "piece" else x["valeur"] if show or x["nature"] == "case" else "••••••"} for x in t["liste"]],
                 hide_index=True, width="stretch")
    if t["ecarts"]:
        st.error("Le portail affiche des valeurs que l'agent n'a pas relevées : " + ", ".join(x["libelle"] for x in t["ecarts"]) + ". Vérifiez-les avant d'approuver.")
    return show


def portal_live(pid):
    """Follows the running agent: its tool calls, and the only two things it waits for: the robot check and your approval of the send."""
    d = ss.get("sub_job", {}).get(pid)
    if not d:
        return
    stt = sjob.state(d)
    if not stt.get("result") and stt.get("alive", True):
        stop_button(pid, st, "stop")
    ev = stt.get("events", [])
    res, pend = stt.get("result"), stt.get("pending")
    if stt.get("policy"):
        st.caption("Agent : " + ("Gemini (appels d'outils, s'adapte aux formulaires inconnus)" if stt["policy"] == "gemini" else "règles et appariement des champs (sans modèle)") + ". Il ne vous pose aucune question en route.")
    if stt.get("fallback_reason"):
        st.warning("Le modèle n'est plus disponible (quota ou réseau) : l'agent continue avec les règles, sans vous redemander quoi que ce soit.")
    steps_view(ev, running=not res and stt.get("alive", True))
    if pend and pend["type"] == "human":
        st.warning("Une personne doit faire cette étape dans la fenêtre du navigateur : " + pend["question"])
    elif pend and pend["type"] == "approve":
        st.warning("Tout est rempli et rien n'est encore envoyé. Relisez ce qui sera transmis, puis approuvez ou refusez l'envoi.")
        t = pend.get("transmis")
        if not t or review(pid, t):
            with st.expander("Le récapitulatif tel que le portail l'affiche", expanded=not t):
                st.text(pend["summary"][:4000])
        c1, c2 = st.columns(2)
        if c1.button("Approuver et soumettre", type="primary", key=f"ok_{pid}_{(t or {}).get('empreinte')}"):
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
                ok_, why_, name_, data_ = dpieces.receive(up.name, up.getvalue(), docx=True)
                if ok_:
                    dest = Path(d) / ("upload_" + "".join(ch for ch in name_ if ch.isalnum() or ch in "._-"))
                    dest.write_bytes(data_)
                    sjob.answer(d, str(dest))
                    st.rerun()
                st.error(why_)
        else:
            txt = st.text_input("Votre réponse", key=f"t_{pid}")
            if st.button("Envoyer", key=f"ts_{pid}") and txt.strip():
                sjob.answer(d, txt.strip())
                st.rerun()
    if res or not stt.get("alive", True):
        st.rerun()                                   # the run is over: the result is shown outside this auto-refreshing fragment (its forms must not be redrawn every 1.5 s)


def portal_result(pid, prog, out, chosen, record):
    d = ss.get("sub_job", {}).get(pid)
    stt = sjob.state(d)
    res = stt.get("result")
    steps_view(stt.get("events", []), running=False)
    if res:
        if res["status"] == "submitted":
            st.success(f"Soumis. Référence du récépissé : {res['reference']}" + (" (vérifiée par rapport à vos données)" if res.get("verified") else ""))
            for pr in res.get("problems", []):
                st.error(pr)
            confirmation(pid, res)
        elif res["status"] == "arrete":
            st.warning(psvc.ARRET_FR[res["envoi"]] + ("" if res["trace"] else " Attention : cet arrêt n'a pas pu être inscrit au journal d'audit."))
        elif res["status"] == "needs_info" and res.get("missing"):
            missing_form(pid, d, res, prog, out, chosen, record)
        else:
            st.error(f"Non soumis : {STATUS_FR.get(res['status'], res['status'])}. {res.get('summary') or ''}")
            if res["status"] == "error":
                st.code(sjob.worker_log(d) or "(pas de journal)")
        if st.button("Fermer cette exécution", key=f"close_{pid}"):
            sjob.clean(d)
            ss["sub_job"].pop(pid, None)
            st.rerun()
    else:
        st.error("L'agent s'est arrêté de façon inattendue.")
        st.code(sjob.worker_log(d) or "(pas de journal)")
        if st.button("Fermer", key=f"close_{pid}"):
            sjob.clean(d)
            ss["sub_job"].pop(pid, None)
            st.rerun()


def confirmation(pid, res):
    """Once per receipt: write it in the local history and, if an address was given, queue the confirmation email (n8n + Gmail)."""
    dl = get_delivery()
    got = psvc.confirm_receipt(ss, pid, res, dl, identity)
    to, rid = got["to"], got["request"]
    if got["error"]:
        st.warning(f"L'e-mail de confirmation n'a pas été envoyé : {got['error']}")
    if rid:
        stt = dl.status(rid) or {}
        label = psvc.MAIL_FR.get(stt.get("status"), stt.get("status"))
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


def launch(pid, prog, out, chosen, record, to=None, url=None):
    """Starts the agent with the documents, the pieces the person gave, and the answers collected before the run."""
    psvc.launch(ss, pid, out, chosen, record, identity, state.get("profile") or {}, to=to, url=url)
    st.rerun()


def portal_section(pid, prog, out, chosen, record):
    st.divider()
    st.markdown("**Soumettre au portail de démonstration**")
    if pid not in SUBMIT_PROGRAMS:
        st.caption("Le portail de démonstration n'a pas de formulaire pour ce programme.")
        return
    if not identity.get("verified"):
        st.info("Vérifiez d'abord votre identité : l'agent n'utilise que des données d'identité vérifiées.")
        return
    _held = ss.get("pieces", {}).get(pid, {})
    _needs = dpieces.needed(prog, state.get("profile") or {})
    _st = dpieces.status(_needs, _held)
    if _st["total"]:
        st.caption(f"Pièces justificatives : {_st['provided']} sur {_st['total']} jointes. L'agent joint celles que vous avez déposées ; les autres ne bloquent pas la préparation.")
    if out["report"]["ready_count"] < out["report"]["total"]:
        st.warning("Certains documents sont incomplets (voir le rapport). Vous pouvez essayer, mais le portail risque de refuser la demande.")
    _d = st.session_state.get("sub_job", {}).get(pid)
    if _d:
        _s = sjob.state(_d)
        if _s.get("result") or not _s.get("alive", True):
            portal_result(pid, prog, out, chosen, record)
        else:
            stop_button(pid, st.sidebar, "stop_cote")          # still there when the page is scrolled
            portal_live(pid)
        return
    st.caption("Une fenêtre de navigateur s'ouvre sur cet ordinateur et l'agent remplit le formulaire du portail avec votre identité vérifiée, vos réponses et ces documents. "
               "Tout ce qu'il pourrait vous demander est demandé ici, avant le départ : en route il ne pose aucune question. Rien n'est envoyé avant votre approbation. "
               "Utilisez uniquement le portail de démonstration avec des données de test.")
    url = st.text_input("Adresse du portail", PORTAL_URL_DEFAULT, key=f"purl_{pid}")
    dl = get_delivery()
    mail_ok = bool(dl.enabled and dl.webhook_url)
    to = st.text_input("Envoyer un e-mail de confirmation à (facultatif)", (record or {}).get("email", "") if mail_ok else "", key=f"pto_{pid}",
                       disabled=not mail_ok, help="Envoyé via n8n et Gmail une fois le récépissé du portail lu et conforme à vos données. "
                       "Il contient la référence, les noms des documents et un numéro de CIN masqué.")
    if not mail_ok:
        st.caption("Les e-mails de confirmation nécessitent n8n (FUNDPILOT_N8N_WEBHOOK_URL). La soumission reste enregistrée dans l'historique ci-dessous.")
    facts0 = SF.build_facts(identity, state.get("profile") or {}, record or {})
    ans = ss.setdefault("portal_ans", {}).setdefault(pid, {})
    ask = SN.missing(pid, facts0, state.get("profile") or {}, ans)
    req_missing = [n_["label"] for n_ in _needs if n_.get("required") and n_["id"] not in _held]
    if req_missing:
        st.caption("Le portail exige aussi : " + ", ".join(req_missing[:6]) + (" ..." if len(req_missing) > 6 else "") +
                   ". Vous pouvez lancer sans : l'agent s'arrêtera avant l'envoi et dira ce qui manque.")
    with st.form(f"pre_{pid}"):
        got = {}
        if ask:
            st.markdown(f"**{len(ask)} information(s) que le portail demande et que votre dossier ne contient pas**")
        for m in ask:
            kk = f"pa_{pid}_{m['key']}"
            if m["kind"] == "choice" and m["options"]:
                cur = ans.get(m["key"])
                got[m["key"]] = st.selectbox(m["question"], m["options"], index=(m["options"].index(cur) if cur in m["options"] else None if m["blank"] else 0),
                                               placeholder="Choisir…", key=kk)
            else:
                got[m["key"]] = st.text_input(m["question"], value=ans.get(m["key"], ""), key=kk, help=m["hint"] or None)
        consent = st.checkbox("J'autorise l'agent à cocher en mon nom les déclarations sur l'honneur et les conditions générales du portail (je les ai lues).",
                              value=ss.get("portal_consent", {}).get(pid, False), key=f"pc_{pid}")
        go_ = st.form_submit_button("Lancer l'agent", type="primary")
    if go_:
        need = {m["key"] for m in SN.missing(pid, facts0, state.get("profile") or {}, {**ans, **got})}      # selon le statut choisi à l'instant
        more, got = need - set(got), {k: v for k, v in got.items() if k in need}
        bad = psvc.check_answers(got)
        if bad:
            for b_ in bad:
                st.error(b_)
        else:
            ans.update({k: str(v).strip() for k, v in got.items()})
            ss.setdefault("portal_consent", {})[pid] = bool(consent)
            if more:
                st.rerun()                                   # le statut choisi appelle d'autres questions : le formulaire les montre avant tout départ
            launch(pid, prog, out, chosen, record, to=to, url=url.strip())
    if not KEY:
        st.caption("Sans clé Gemini, l'agent remplit les formulaires qu'il connaît (règles et appariement des champs). Une clé lui permet de s'adapter à un portail inconnu.")
    history_list(pid)


# ---- programmes retenus : ceux du parcours Goal, ceux confirmés dans l'aide, ou ceux choisis ici -----------------------
dtpl_ids = dsvc.programme_ids(profile_now)
dsvc.merge_selection(ss, state, dtpl_ids)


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
    _got = dsvc.known_lines(profile_now)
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
        resolved = dsvc.writable(prog, profile)
        with st.expander(f"{prog.get('name_fr') or prog['name']} : {len(resolved)} document(s) que FundPilot peut rédiger", expanded=len(sel) == 1):
            if not resolved:
                st.write("FundPilot n'a pas encore de modèle pour les documents de ce programme.")
                continue
            if prog["application_requirements"]["documents_status"] != "published":
                st.caption("Aucune liste officielle de documents n'est publiée pour ce programme : la liste ci-dessous mélange documents rapportés et usuels. Confirmez-la auprès de la banque.")
            labels = dsvc.doc_labels(resolved)
            chosen = st.multiselect("Documents à construire", list(labels), default=list(labels), format_func=labels.get, key=f"docs_{pid}")
            store = ss.setdefault("dossiers", {})
            dos = dsvc.open_dossier(store, pid, chosen)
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
                    st.caption("Sans clé Gemini, seules les lignes écrites « Libellé : valeur » sont reconnues. Avec une clé, le texte est envoyé à Google Gemini, qui lit aussi le texte libre, et chaque nombre qu'il renvoie doit figurer dans votre document.")
            dos.record.update(dag.derive_from_profile(dos.record, state.get("profile", {})))     # ce que vos réponses disent déjà
            miss = dos.missing()
            sugg = ss.setdefault("dossier_sugg", {}).setdefault(pid, {})
            if miss:
                st.write(f"**{len(miss)} information(s) à renseigner pour ces documents.** Remplissez ce que vous savez, tout en une fois.")
                can_suggest = [k for k in miss if k in dag.SUGGESTIBLE]
                if can_suggest and llm and dfields.has(dos.record, "project_summary"):
                    if st.button("Proposer les textes manquants à partir de mon projet", key=f"sugg_{pid}"):
                        with st.spinner("Rédaction des propositions..."):
                            sugg.update(dag.suggest_texts(dos.record, can_suggest, llm))
                        if not sugg:
                            st.info("Aucune proposition utilisable : écrivez ces points vous-même.")
                        st.rerun()
                if sugg:
                    st.caption("Les textes préremplis sont des **propositions** tirées de votre projet : relisez-les, corrigez-les. Rien n'est enregistré avant de valider la fiche.")
                with st.form(f"fiche_{pid}"):
                    typed = {}
                    for grp in dict.fromkeys(dfields.BY_KEY[k]["group"] for k in miss):
                        st.markdown(f"#### {dsvc.GROUPS_FR.get(grp, grp)}")
                        for k in [k for k in miss if dfields.BY_KEY[k]["group"] == grp]:
                            kind = dfields.BY_KEY[k]["kind"]
                            typed[k] = (st.text_input if kind in ("number", "int", "pct") else st.text_area)(
                                dfields.BY_KEY[k]["question"], value=sugg.get(k, ""), key=f"fi_{pid}_{k}_{bool(sugg.get(k))}",
                                **({} if kind in ("number", "int", "pct") else {"height": 90}))
                    if st.form_submit_button("Enregistrer la fiche", type="primary"):
                        errs = dsvc.save_fiche(dos, typed, sugg)
                        store[pid] = dos.to_dict()
                        if errs:
                            for e in errs:
                                st.error(e)
                        else:
                            st.rerun()
            else:
                st.success("Tout ce qu'il faut pour les documents choisis est renseigné.")
            if "cv_promoters" in chosen:
                with st.expander("CV du porteur : le détailler (optionnel, recommandé)"):
                    st.caption("Sans photo ni numéro de CIN. Plus le CV est précis, plus il est convaincant : il sort en PDF mis en page et en Word. "
                               "Une ligne par expérience ou par diplôme ; les champs séparés par « | ».")
                    cur = dsvc.current_cv(dos.record)
                    cvv = ss.setdefault("cv_ver", {})
                    ver_ = cvv.get(pid, 0)
                    prop = ss.setdefault("cv_prop", {})
                    if st.button("Proposer un profil à partir de mes informations", key=f"cvprof_{pid}"):
                        txt, org_ = cvmod.propose_profile(dos.record, cur, llm)
                        prop[pid] = txt
                        cvv[pid] = ver_ + 1
                        st.rerun()
                    with st.form(f"cvform_{pid}"):
                        c_prof = st.text_area("Profil (3 à 4 lignes)", value=prop.get(pid) or cur["profile"], height=100, key=f"cvp_{pid}_{ver_}",
                                              help="Une proposition est tirée de vos faits : relisez-la et corrigez-la avant d'enregistrer.")
                        c_exp = st.text_area("Expériences : période | poste | organisme | missions séparées par des ;", value=cvmod.format_experiences(cur["experiences"]),
                                             height=140, key=f"cve_{pid}_{ver_}", placeholder="2018-2024 | Responsable de production | Coopérative X, Salé | Pilotage d'une équipe ; Contrôle qualité")
                        c_edu = st.text_area("Formation : année | diplôme | établissement", value=cvmod.format_education(cur["education"]), height=90,
                                             key=f"cvd_{pid}_{ver_}", placeholder="2016 | Licence en gestion | Université Mohammed V, Rabat")
                        c1_, c2_ = st.columns(2)
                        c_sk = c1_.text_area("Compétences clés (séparées par des virgules)", value=", ".join(cur["skills"]), height=90, key=f"cvs_{pid}_{ver_}")
                        c_lg = c2_.text_area("Langues : langue : niveau", value=cvmod.format_languages(cur["languages"]), height=90, key=f"cvl_{pid}_{ver_}",
                                             placeholder="Arabe : langue maternelle, Français : courant")
                        c3_, c4_ = st.columns(2)
                        c_tl = c3_.text_area("Outils et logiciels", value=", ".join(cur["tools"]), height=90, key=f"cvt_{pid}_{ver_}")
                        c_ac = c4_.text_area("Réalisations (une par ligne)", value="\n".join(cur["achievements"]), height=90, key=f"cva_{pid}_{ver_}")
                        if st.form_submit_button("Enregistrer le CV", type="primary"):
                            dsvc.save_cv(dos, c_prof, c_exp, c_edu, c_sk, c_lg, c_tl, c_ac)
                            prop.pop(pid, None)
                            store[pid] = dos.to_dict()
                            st.rerun()
                    tips = cvmod.hints(dos.record.get("cv"))
                    if dos.record.get("cv") and tips:
                        st.caption("Pour un CV plus convaincant : " + " ; ".join(tips) + ".")
            opts = dag.balance_options(dos.record)
            if opts:
                st.warning("Le plan de financement n'est pas équilibré (besoins et ressources diffèrent). Choisissez comment l'équilibrer :")
                for o in opts:
                    if st.button(o["label"], key=f"bal_{pid}_{o['key']}"):
                        dos.record[o["key"]] = o["value"]
                        store[pid] = dos.to_dict()
                        st.rerun()
            store[pid] = dos.to_dict()
            ss.setdefault("dossier_chosen", {})[pid] = chosen

            # ---- pièces justificatives : visibles, jamais bloquantes
            needs_p = dpieces.needed(prog, state.get("profile", {}))
            held = ss.setdefault("pieces", {}).setdefault(pid, {})          # {id de pièce: (nom, octets)} : en mémoire, pas sauvegardé au rafraîchissement
            if needs_p:
                stp = dpieces.status(needs_p, held)
                st.markdown("#### Pièces justificatives à joindre")
                st.progress(stp["ratio"], text=f"{stp['provided']} pièce(s) sur {stp['total']} jointes"
                            + (f" · {len(stp['missing_required'])} obligatoire(s) manquante(s)" if stp["missing_required"] else ""))
                st.caption("Elles n'empêchent ni la construction du dossier ni l'envoi : celles que vous avez déjà sont jointes, les autres sont listées dans le plan de financement et dans le rapport. "
                           "Les fichiers restent en mémoire le temps de la session et ne sont jamais conservés sur disque.")
                cols_p = st.columns(2)
                for i, p_ in enumerate(needs_p):
                    pv = ss.setdefault("piece_ver", {})
                    vk = f"{pid}_{p_['id']}"
                    with cols_p[i % 2].container(border=True):
                        tag = "obligatoire" if p_["required"] else ("usuelle" if p_["confidence"] == "typical" else "demandée")
                        st.markdown(f"**{p_['label']}**  \n:gray[{tag}]" + (f" · :gray[{p_['help']}]" if p_["help"] else ""))
                        if p_["id"] in held:
                            nm, data_ = held[p_["id"]]
                            st.success(f"Jointe : {nm} ({len(data_) // 1024 or 1} Ko)")
                            if st.button("Retirer", key=f"prm_{vk}"):
                                held.pop(p_["id"], None)
                                pv[vk] = pv.get(vk, 0) + 1
                                st.rerun()
                        else:
                            up_ = st.file_uploader("Déposer le fichier (PDF, PNG ou JPEG)", type=list(dpieces.ACCEPTED), key=f"pup_{vk}_{pv.get(vk, 0)}",
                                                   label_visibility="collapsed")
                            if up_ is not None:
                                ok_, why_, name_, data_ = dpieces.receive(up_.name, up_.getvalue())
                                if ok_:
                                    held[p_["id"]] = (name_, data_)
                                    pv[vk] = pv.get(vk, 0) + 1
                                    st.rerun()
                                else:
                                    st.error(why_)
                if os.environ.get("FUNDPILOT_DEMO") == "1":
                    with st.expander("Mode démonstration : pièces spécimen"):
                        st.caption("Génère des pièces **fictives**, marquées « SPÉCIMEN - DÉMONSTRATION » sur chaque page, sans en-tête ni cachet d'aucun organisme. "
                                   "Réservé aux essais avec une identité synthétique. La copie de la CIN n'est jamais générée.")
                        if st.button("Joindre les pièces spécimen manquantes", key=f"spec_{pid}"):
                            for k_, v_ in dspec.make([n for n in needs_p if n["id"] not in held], dos.record, identity.get("data", {})).items():
                                held[k_] = v_
                            st.rerun()
            annex = dpieces.for_documents(needs_p, held)

            def pack_files(out_):
                return dsvc.pack_files(out_, needs_p, held)

            def build_now():
                bar = st.progress(0.0, text="Préparation...")
                out = dag.build_all(dos, prog, identity, state.get("profile", {}), llm, progress=lambda f, t: bar.progress(min(f, 1.0), text=t), pieces=annex)
                bar.empty()
                ss.setdefault("dossier_out", {})[pid] = out
                A.set_dossier_files(thread, pid, pack_files(out))
            if st.button("Construire le dossier", key=f"build_{pid}", type="primary", disabled=not (chosen and verified and not miss),
                         help=None if verified else "L'identité doit être vérifiée pour créer le dossier."):
                build_now()
            if miss and verified and chosen:
                with st.expander("Construire quand même, avec des mentions « À compléter »"):
                    st.caption("Les passages sans information porteront la mention « À compléter » : à remplir à la main avant tout dépôt.")
                    if st.button("Construire avec des trous", key=f"build_gaps_{pid}"):
                        build_now()
            out = ss.get("dossier_out", {}).get(pid)
            if out:
                rep = out["report"]
                st.write(f"**{rep['ready_count']} documents sur {rep['total']} sont complets.** Ouvrez d'abord le rapport.")
                for lvl, text in rep["findings"]:
                    (st.error if lvl == "error" else st.warning)(text)
                cols = st.columns(3)
                for i, (name, data) in enumerate(sorted(out["files"].items())):
                    cols[i % 3].download_button(name, data, file_name=name, key=f"f_{pid}_{name}",
                                                mime="application/pdf" if name.endswith(".pdf") else "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
                A.set_dossier_files(thread, pid, pack_files(out))             # le pack suit les pièces ajoutées ou retirées après la construction
                n_p = len(dpieces.numbered(needs_p, held))
                st.caption(f"Pack d'envoi : {len(out['files'])} fichier(s) du dossier" + (f" + {n_p} pièce(s) justificative(s)" if n_p else "")
                           + ". Il est joint quand vous demandez l'envoi par e-mail." + (" L'index des pièces dans le plan de financement se met à jour à la prochaine construction." if needs_p else ""))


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
    ks = key_status()
    st.caption(("Modèle de langage actif (" + (f"{ks['configured']} clés, {ks['usable']} disponibles" if ks["configured"] > 1 else "1 clé") + ")")
               if ks["configured"] else "Aucun modèle de langage configuré : tout fonctionne avec les solutions de repli. Les clés se définissent dans `.env` (`GEMINI_API_KEYS`).")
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
