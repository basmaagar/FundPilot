"""FundPilot - financement par objectif : un parcours guidé court. Une question par écran, des réponses à choisir partout où
c'est possible, des montants exacts partout où il faut un chiffre. Tout est déterministe (kb/goal.py + le moteur de règles) :
aucune IA ne décide de l'éligibilité, des montants ni de l'ordre. Français par défaut, anglais au choix (sélecteur FR / EN en haut à droite)."""
import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from agents import schema
from delivery import DeliveryError
from delivery import note as dnote
from kb import goal as G
from services import goal as goalsvc
from services.goal import KB, MAD, MAX_QUESTIONS, STAGES
from ui import persist, services, theme

st.set_page_config(page_title="FundPilot - financement par objectif", layout="centered")
theme.apply()
ss = st.session_state
persist.restore(ss)
if "lang" not in ss:
    ss["lang"] = "fr"
ss["lang"] = theme.topbar(ss["lang"])
LANG = ss["lang"]


T = goalsvc.texts(LANG)
L, GOAL_HELP, STATUS, CRIT_HELP, OPT, Q, COST_TIER = T.L, T.GOAL_HELP, T.STATUS, T.CRIT_HELP, T.OPT, T.Q, T.COST_TIER


if "w" not in ss:
    ss["w"] = goalsvc.fresh()
W = ss["w"]


def go(stage, **upd):
    """Move forward: remember where we were so Back can return exactly there."""
    goalsvc.forward(W, stage, **upd)
    st.rerun()


def back():
    if goalsvc.back(W):
        st.rerun()


def restart():
    ss["w"] = goalsvc.fresh()
    st.rerun()


def goal_dict():
    return goalsvc.goal_dict(W)


def base_profile():
    return goalsvc.base_profile(W)


def money(x):
    return goalsvc.money(x, LANG)


def nav():
    if W["hist"] and st.button(L("Retour", "Back"), key=f"back_{W['stage']}_{len(W['hist'])}"):
        back()


GOALS, CRITS = T.GOALS, T.CRITS

# ---- header -------------------------------------------------------------------------------------------------------------
si = STAGES.index(W["stage"])
theme.stepper(1 if W["stage"] == "result" else 0)
if W["stage"] == "result":
    theme.heading(L("Étape II · Piste", "Step II · Route"), L("Vos pistes de financement", "Your funding routes"),
                  L("Classées selon ce qui compte pour vous. Chaque chiffre est un plafond issu d'une source datée, jamais une promesse.",
                    "Ordered by what matters to you. Every figure is a ceiling from a dated source, never a promise."))
else:
    theme.heading(L(f"Étape I · Votre objectif · {si + 1} sur 5", f"Step I · Your goal · {si + 1} of 5"),
                  L("Votre projet de financement", "Your funding project"),
                  L("Quelques questions, une à la fois. Nous écartons ce qui ne vous concerne pas, et vous gardez la main à chaque étape.",
                    "A few questions, one at a time. We rule out what does not apply to you, and you stay in control at every step.")
                  if W["stage"] == "goal" else None)
if W["goal"] and W["stage"] != "goal":
    st.caption(L("Objectif : ", "Goal: ") + GOALS[W["goal"]] + (L(f" - {money(goal_dict()['need_mdh'] * MAD)} à financer", f" - {money(goal_dict()['need_mdh'] * MAD)} to finance") if W["cost"] else ""))

# ---- 1. goal -----------------------------------------------------------------------------------------------------------------
if W["stage"] == "goal":
    st.subheader(L("À quoi sert l'argent ?", "What is the money for?"))
    keys = list(G.GOALS)
    for row in range(0, len(keys), 2):
        for col, k in zip(st.columns(2), keys[row:row + 2]):
            with col.container(border=True, key=f"card_goal_{k}"):
                st.markdown(f"**{GOALS[k]}**")
                st.caption(GOAL_HELP[k])
                if st.button(L("Choisir", "Choose"), key=f"goal_{k}", width="stretch"):
                    go("status", goal=k, answers={}, skipped=[], asked=0)

# ---- 2. situation ------------------------------------------------------------------------------------------------------------
elif W["stage"] == "status":
    st.subheader(L("Où en êtes-vous aujourd'hui ?", "Where are you today?"))
    for k, lab in STATUS.items():
        if st.button(lab, key=f"st_{k}", width="stretch", type="primary" if W["legal"] == k else "secondary"):
            go("numbers", legal=k)
    nav()

# ---- 3. exact figures -------------------------------------------------------------------------------------------------------
elif W["stage"] == "numbers":
    st.subheader(L("Les chiffres", "The figures"))
    st.caption(L("Des montants exacts en MAD, s'il vous plaît : les règles ont des seuils précis, un chiffre approximatif pourrait donner une mauvaise réponse.",
                 "Exact amounts in MAD, please: the rules have precise limits, so a rough figure could give a wrong answer."))
    with st.form("numbers"):
        cost = st.number_input(L("Coût total du projet (MAD)", "Total cost of the project (MAD)"), min_value=0, value=W["cost"], step=1,
                               placeholder=L("par exemple 1500000", "for example 1500000"))
        own = st.number_input(L("Part que vous financez vous-même (MAD)", "How much of it you will pay yourself (MAD)"), min_value=0, value=W["own"], step=1,
                              placeholder=L("0 si rien", "0 if nothing"))
        age_co = turn = jobs = None
        if W["legal"] != "none_yet":
            age_co = st.number_input(L("Il y a combien d'années l'entreprise a-t-elle été créée ? (0 si cette année)", "How many years ago was the company created? (0 if this year)"),
                                     min_value=0.0, max_value=200.0, value=W["age_co"], step=0.5, placeholder=L("par exemple 2", "for example 2"))
            turn = st.number_input(L("Chiffre d'affaires annuel, hors taxes (MAD)", "Annual turnover, excluding tax (MAD)"), min_value=0, value=W["turn"], step=1,
                                   placeholder=L("0 si aucun", "0 if none yet"))
        if W["goal"] == "hiring":
            jobs = st.number_input(L("Combien d'emplois stables allez-vous créer ?", "How many permanent jobs will you create?"), min_value=1, max_value=1000,
                                   value=W["jobs"], step=1)
        ok = st.form_submit_button(L("Continuer", "Continue"), type="primary")
    if ok:
        errs = goalsvc.numbers_errors(W, cost, own, age_co, turn, jobs, L)
        for e in errs:
            st.error(e)
        if not errs:
            go("priority", cost=int(cost), own=int(own), age_co=age_co, turn=None if turn is None else int(turn),
               jobs=None if jobs is None else int(jobs))
    nav()

# ---- 4. what matters ---------------------------------------------------------------------------------------------------------
elif W["stage"] == "priority":
    st.subheader(L("Qu'est-ce qui compte le plus pour vous ?", "What matters most to you?"))
    st.caption(L("Cela ne change que l'ordre des pistes. Vous pourrez le modifier sur le dernier écran.", "This only decides the order of the routes. You can change it on the last screen."))
    for k, lab in CRITS.items():
        with st.container(border=True, key=f"card_crit_{k}"):
            st.markdown(f"**{lab}**")
            st.caption(CRIT_HELP[k])
            if st.button(L("Celui-ci", "This one"), key=f"crit_{k}", width="stretch"):
                go("ask", crit=k)
    nav()

# ---- 5. only the questions that can change the answer ---------------------------------------------------------------------------
elif W["stage"] == "ask":
    g, bp = goal_dict(), base_profile()
    keep, out = G.candidates(g, bp, KB, lang=LANG)
    q = None if W["asked"] >= MAX_QUESTIONS else G.next_question(g, bp, set(W["skipped"]), set(schema.BY_KEY), KB)
    if q is None:                                    # nothing left to ask: no history entry, so Back returns to the last question
        W["stage"] = "result"
        st.rerun()
    field, n = q
    c1, c2 = st.columns(2)
    c1.metric(L("Programmes encore possibles", "Programmes still possible"), len(keep))
    c2.metric(L("Écartés", "Ruled out"), len(out), help="; ".join(f"{e['name']} : {e['reason']}" for e in out) or None)
    spec = schema.BY_KEY[field]
    st.subheader(Q.get(field) or schema.question(field))
    st.caption(L(f"Question posée car {n} programme{'s' if n > 1 else ''} encore en lice en {'dépendent' if n > 1 else 'dépend'}.",
                 f"Asked because {n} programme{'s' if n > 1 else ''} still in play {'depend' if n > 1 else 'depends'} on it."))
    key = f"q_{field}_{W['asked']}"
    NOTSURE = L("Je ne sais pas", "Not sure")

    def answer(value=None, skip=False):
        if skip or value is None:
            go("ask", skipped=W["skipped"] + [field], asked=W["asked"] + 1)
        go("ask", answers={**W["answers"], field: value}, asked=W["asked"] + 1)

    kind, opts = spec["kind"], spec["options"]
    if kind == "bool":
        b1, b2, b3 = st.columns(3)
        if b1.button(L("Oui", "Yes"), key=key + "y", width="stretch"):
            answer(True)
        if b2.button(L("Non", "No"), key=key + "n", width="stretch"):
            answer(False)
        if b3.button(NOTSURE, key=key + "s", width="stretch"):
            answer(skip=True)
    elif field == "province":
        sel = st.selectbox(L("Province ou préfecture", "Province or prefecture"), [""] + schema.PROVINCES, key=key + "p")
        b1, b2 = st.columns(2)
        if b1.button(L("Continuer", "Continue"), key=key + "ok", type="primary", disabled=not sel):
            answer(schema.coerce("province", sel)[0])
        if b2.button(NOTSURE, key=key + "s"):
            answer(skip=True)
    elif kind == "enum":
        labels = OPT.get(field, {})
        cols = st.columns(2 if len(opts) > 3 else len(opts))
        for i, o in enumerate(opts):
            if cols[i % len(cols)].button(labels.get(o, o), key=f"{key}_{o}", width="stretch"):
                answer(o)
        if st.button(NOTSURE, key=key + "s"):
            answer(skip=True)
    elif kind == "multi":
        labels = OPT.get(field, {})
        picked = st.multiselect(L("Cochez tout ce qui s'applique", "Select all that apply"), opts, format_func=lambda o: labels.get(o, o), key=key + "m")
        b1, b2 = st.columns(2)
        if b1.button(L("Continuer", "Continue"), key=key + "ok", type="primary", disabled=not picked):
            answer(picked)
        if b2.button(L("Aucune de ces situations", "None of these"), key=key + "no"):
            answer(skip=True)
    else:                                                          # an exact number
        is_mdh = field.endswith("_mdh")
        label = L("Montant (MAD)", "Amount (MAD)") if is_mdh else (L("Pourcentage", "Percentage") if field in schema.PERCENT else L("Nombre", "Number"))
        with st.form(key + "f"):
            val = st.number_input(label, min_value=0.0, value=None, step=1.0 if kind == "int" or is_mdh else 0.1, placeholder=L("valeur exacte", "exact value"))
            b1, b2 = st.columns(2)
            ok = b1.form_submit_button(L("Continuer", "Continue"), type="primary")
            dk = b2.form_submit_button(L("Je ne sais pas", "I do not know"))
        if ok:
            if val is None:
                st.error(L("Indiquez un nombre, ou choisissez « Je ne sais pas ».", "Enter a number, or choose 'I do not know'."))
            else:
                v, err = schema.coerce(field, val / MAD if is_mdh else val)
                if err:
                    st.error(L("Cette valeur n'est pas valide : ", "That value is not valid: ") + err)
                else:
                    answer(v)
        if dk:
            answer(skip=True)
    nav()
    if st.button(L("Voir mes pistes maintenant", "Show my routes now"), key="skip_all"):
        go("result")

# ---- 6. result ---------------------------------------------------------------------------------------------------------------
else:
    g, bp = goal_dict(), base_profile()
    crit_keys = list(G.CRITERIA)
    crit = st.radio(L("Trier par", "Sorted by"), crit_keys, index=crit_keys.index(W["crit"]), format_func=CRITS.get, horizontal=True, key="res_crit")
    W["crit"] = crit
    res = G.rank_routes(g, bp, crit, KB, lang=LANG)
    allr = res["eligible"] + res["to_confirm"]
    if not allr:
        st.error(L("Aucun programme de la base ne correspond à cet objectif et à vos réponses. Les raisons sont en bas de page.",
                   "No programme in the knowledge base fits this goal and your answers. The reasons are at the bottom of the page."))
    else:
        top = allr[0]
        sure = top["verdict"] == "eligible"
        with st.container(border=True, key="lead_route"):
            st.markdown("**" + (L("Meilleure piste pour vous", "Best fit for you") if sure else
                                L("Meilleure piste possible, une fois les points ouverts confirmés", "Best possible fit, once the open points are confirmed"))
                        + f" ({CRITS[crit].lower()})**")
            st.markdown(f"### {top['name']}")
            if top["amount"]:
                share = min(100, round(top["amount"] / g["need_mdh"] * 100)) if g["need_mdh"] else 0
                st.markdown(L(f"Jusqu'à **{money(top['amount'] * MAD)}**, soit {share} % des {money(g['need_mdh'] * MAD)} dont vous avez besoin",
                              f"Up to **{money(top['amount'] * MAD)}**, covering {share}% of the {money(g['need_mdh'] * MAD)} you need"))
            else:
                st.markdown(L("Pas une somme forfaitaire : ", "Not a lump sum: ") + top["amount_how"])
            for x in top["reasons"][:3]:
                st.markdown("- " + x)
        st.markdown("#### " + L("Toutes les pistes", "All routes"))
        c_route, c_amt, c_cost, c_doc, c_speed, c_stat = (L("Piste", "Route"), L("Peut apporter (MAD)", "Can bring (MAD)"), L("Coût", "Cost"),
                                                           "Documents", L("Délai", "Speed"), L("Statut", "Status"))
        rows = []
        for i, r in enumerate(allr, 1):
            rows.append({"#": i, c_route: r["name"], c_amt: f"{r['amount'] * MAD:,.0f}".replace(",", " ") if r["amount"] else "-",
                         c_cost: COST_TIER[r["cost_tier"]], c_doc: r["docs"],
                         c_speed: L(f"~{r['days']} jours", f"~{r['days']} days") if r["days"] is not None else L("non publié", "not published"),
                         c_stat: L("Vous remplissez les règles", "You meet the rules") if r["verdict"] == "eligible" else L("À confirmer", "Need more info")})
        st.dataframe(rows, hide_index=True, width="stretch")
        names = [r["name"] for r in allr]
        pick = st.selectbox(L("Ouvrir une piste", "Open a route"), names, index=min(W["pick"], len(names) - 1), key="res_pick")
        W["pick"] = names.index(pick)
        r = allr[W["pick"]]
        t_why, t_docs, t_mail, t_go = st.tabs([L("Pourquoi", "Why"), "Documents", L("E-mail à moi-même", "Email to myself"), L("Étape suivante", "Next step")])
        with t_why:
            for x in r["reasons"]:
                st.markdown("- " + x)
            st.caption(L("Coût : ", "Cost: ") + r["cost"])
            st.caption(L("Délai : ", "Time: ") + r["time"])
        with t_docs:
            for d in G.checklist(r):
                st.markdown(f"- {G.doc_label(d, LANG)} - *{G.doc_tag(d, LANG)}*")
        with t_mail:
            subj, body = G.email_draft(g, res, r, LANG)
            st.text_input(L("Objet", "Subject"), subj, disabled=True, key="mail_sub_" + str(W["pick"]) + crit + LANG)
            body = st.text_area(L("Message", "Body"), body, height=280, key="mail_body_" + str(W["pick"]) + crit + LANG)
            st.download_button(L("Télécharger en fichier texte", "Download as a text file"), body, file_name="fundpilot_piste.txt")
            dlv = services.get_delivery()
            if not (dlv.enabled and dlv.webhook_url):
                st.caption(L("L'envoi par e-mail n'est pas configuré (n8n). Utilisez le téléchargement ci-dessus.", "Email sending is not set up (n8n). Use the download above."))
            else:
                to = st.text_input(L("Votre adresse e-mail", "Your email address"), key="mail_to", placeholder="vous@exemple.com")
                okc = st.checkbox(L("J'envoie ce message à cette adresse, la mienne. Il ne contient aucune donnée d'identité.",
                                    "I am sending this message to this address, which is mine. It contains no identity data."), key="mail_ok")
                if st.button(L("Envoyer", "Send"), type="primary", key="mail_send", disabled=not (to and okc)):
                    try:
                        rec = dnote.send_note(dlv, to, subj, body, kind="note", program_ids=r["ids"])
                        ss["mail_rid"] = rec["request_id"]
                    except DeliveryError as e:
                        st.error(str(e))
                rid = ss.get("mail_rid")
                if rid:
                    stt = dlv.status(rid)
                    label = {"queued": L("En file : n8n va l'envoyer.", "Queued: n8n is sending it."), "sent": L("Envoyé.", "Sent."),
                             "failed": L("Échec de l'envoi.", "Sending failed."), "created": L("Préparation...", "Preparing...")}
                    st.info(label.get((stt or {}).get("status"), L("Statut inconnu.", "Unknown status.")) +
                            (f" ({stt['detail']})" if stt and stt.get("detail") else ""))
                    if stt and stt.get("status") in ("queued", "created"):
                        st.button(L("Actualiser le statut", "Refresh status"), key="mail_refresh")
        with t_go:
            st.write(L("Prochaine étape : vérifier votre identité (CIN et visage, sur cet ordinateur). Vos réponses deviennent votre profil, "
                       "puis FundPilot prépare les documents Word de cette piste.",
                       "Next step: verify your identity (ID card and face, on this computer). Your answers become your profile, "
                       "then FundPilot prepares the Word documents for this route."))
            if st.button(L("Continuer : vérifier mon identité", "Continue: verify my identity"), type="primary", key="to_assistant"):
                goalsvc.keep(ss, res, r)
                persist.save(ss)
                st.switch_page("pages/4_Identite.py")
    if res["excluded"]:
        with st.expander(L(f"Écartés ({len(res['excluded'])})", f"Left out ({len(res['excluded'])})")):
            for e in res["excluded"]:
                st.markdown(f"- **{e['name']}** : {e['reason']}")
    st.caption(L("Les chiffres viennent de la base de connaissances datée de FundPilot et sont des plafonds (« jusqu'à »), pas des offres. Les programmes ne sont "
                 f"combinés que là où une source le permet ; pour tout autre couple, demandez à l'organisme avant de compter sur les deux. Dernière vérification des délais et cumuls : {G.RESEARCHED_ON}.",
                 "Figures come from FundPilot's dated knowledge base and are ceilings ('up to'), not offers. Programmes are combined only where a "
                 f"source says they can be; for any other pair, ask the operator before counting on both. Processing times and combinations last checked: {G.RESEARCHED_ON}."))
    b1, b2 = st.columns(2)
    if W["hist"] and b1.button(L("Retour", "Back"), key="res_back"):
        back()
    if b2.button(L("Recommencer", "Start again"), key="res_restart"):
        restart()
