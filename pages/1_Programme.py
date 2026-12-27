"""FundPilot - chemin A : « je connais mon programme ». On choisit le programme, on répond aux quelques questions dont ses règles ont besoin,
puis on voit le verdict (éligible, à confirmer, non éligible) avec ses raisons. Le verdict vient du moteur de règles, jamais d'un modèle."""
import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from dossier import templates as dtpl
from kb import documents as kbdocs
from kb import eligibility as elig
from kb import goal as kgoal
from ui import labels as FRL, persist, theme, views

st.set_page_config(page_title="FundPilot - programme", layout="wide")
theme.apply()
theme.topbar()
ss = st.session_state
persist.restore(ss)

KB = elig.load_kb()
SOURCES = {s["id"]: s for s in KB["sources"]}
PROGS = {p["id"]: p for p in KB["programs"]}


def pname(pid):
    return PROGS[pid].get("name_fr") or PROGS[pid]["name"]


def has_dossier(pid):
    return any(d["id"] in dtpl.BUILDERS for d in kbdocs.resolve(PROGS[pid], {}))


theme.stepper(0)
theme.heading("Étape I · Votre programme", "Quel programme visez-vous ?",
              "Choisissez-le dans la liste. Quelques questions, uniquement celles que ses règles exigent, disent si vous y avez droit.")

ids = list(PROGS)
if ss.get("prog_pick") not in ids:
    first = ((ss.get("goal_route") or {}).get("ids") or [None])[0]
    ss["prog_pick"] = first if first in ids else ids[0]
pid = st.selectbox("Programme", ids, key="prog_pick", format_func=pname)
prog = PROGS[pid]

with st.container(border=True, key="card_prog"):
    st.markdown(f"**{pname(pid)}**")
    st.write(views.P(prog["summary"]))
    for t in prog["terms"][:4]:
        st.markdown(f"- {views.P(t)}")
    docs = kbdocs.resolve(prog, {})
    if docs:
        st.caption("Pièces généralement demandées : " + ", ".join(d.get("label_fr") or d.get("label", d["id"]) for d in docs[:8])
                   + (" …" if len(docs) > 8 else ""))

answers = ss.setdefault("prog_answers", {})
res = elig.evaluate(prog, answers)
needs = list(dict.fromkeys(n for it in res["unknown"] for n in it.get("needs", [])))

# Les questions restent affichées une fois posées : une valeur donnée ne fait plus disparaître son champ.
asked = ss.setdefault("prog_asked", {})
first = elig.evaluate(prog, {})
known = asked.setdefault(pid, [])
for n in [n for it in first["unknown"] for n in it.get("needs", [])] + needs:
    if n not in known:
        known.append(n)
needs = list(known)

st.markdown("### Votre situation")
if needs:
    done = sum(1 for n in needs if answers.get(n) not in (None, "", []))
    st.caption("Seules les informations que les règles de ce programme exigent vous sont demandées. Vous pouvez modifier une réponse à tout moment.")
    st.progress(done / len(needs), text=f"{done} réponse(s) sur {len(needs)}")
    values = views.profile_form(answers, "prog", only=set(needs))
    if values and any(answers.get(k) != v for k, v in values.items()):
        answers.update(values)
        persist.save(ss)
        st.rerun()
else:
    st.caption("Aucune autre information n'est nécessaire pour évaluer ce programme.")

res = elig.evaluate(prog, answers)
label, icon = views.VERDICT[res["verdict"]]
st.markdown(f"### Verdict : {icon} {label}")
views.program_card(res, prog, SOURCES, answers)
st.caption("Indication issue d'un vérificateur de règles et d'une base aux sources datées, pas une décision officielle.")

st.write("")
c1, c2, _ = st.columns([1.2, 2.2, 2])
if c1.button("Retour à l'accueil", key="prog_home"):
    st.switch_page("app.py")
if res["verdict"] == "ineligible":
    st.warning("Selon les règles publiées, vous ne remplissez pas les conditions de ce programme. Choisissez-en un autre, ou laissez FundPilot chercher la meilleure piste.")
    if c2.button("Trouver la meilleure piste", key="prog_to_goal"):
        st.switch_page("pages/3_Goal.py")
elif not has_dossier(pid):
    st.info("FundPilot ne rédige pas encore les documents de ce programme. Vous pouvez en choisir un autre.")
else:
    if res["verdict"] == "unknown":
        st.caption("Certains points restent à confirmer : le dossier les signalera. Vous pouvez continuer.")
    if c2.button("Continuer : vérifier mon identité", type="primary", key="prog_continue"):
        ss["goal_route"] = {"name": pname(pid), "ids": [pid]}
        ss["goal_profile"] = dict(answers)
        persist.save(ss)
        st.switch_page("pages/4_Identite.py")
persist.save(ss)
