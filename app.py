"""FundPilot - accueil. Deux chemins vers le même dossier :
  A. « Je connais mon programme » : on le choisit, on répond aux questions de ses règles, on voit le verdict.
  B. « Je pars de mon objectif » : on répond aux questions de l'assistant, qui classe les pistes.
Puis, pour créer le dossier complet : vérification d'identité, rédaction des documents, envoi.

Lancer :  streamlit run app.py        (depuis la racine du projet)
Rien ne quitte votre ordinateur. Les pages : pages/1_Programme.py, pages/3_Goal.py, pages/4_Identite.py, pages/2_Assistant.py.
"""
import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ui import persist, theme

st.set_page_config(page_title="FundPilot - financement des entreprises au Maroc", layout="wide")
theme.apply()
theme.topbar()
ss = st.session_state
persist.restore(ss)

theme.hero("Financement des entreprises au Maroc", "Du bon programme au <em>dossier déposé</em>.",
           "FundPilot trouve le financement qui vous correspond, vérifie votre éligibilité avec des règles sourcées, "
           "rédige votre dossier en français et le dépose pour vous.")

route = ss.get("goal_route")
if route:
    verified = bool(ss.get("face", {}).get("match") and ss.get("liveness"))
    with st.container(border=True, key="card_resume"):
        st.markdown(f"**Dossier en cours : {route['name']}**")
        st.caption("Votre identité est vérifiée : vous pouvez préparer le dossier." if verified
                   else "Prochaine étape : vérifier votre identité pour créer le dossier.")
        if st.button("Reprendre" if verified else "Vérifier mon identité", type="primary", key="resume"):
            st.switch_page("pages/2_Assistant.py" if verified else "pages/4_Identite.py")
    st.write("")

a, b = st.columns(2, gap="large")
with a.container(key="hero_a"):
    st.markdown('<p class="fp-eyebrow">Programme connu</p>', unsafe_allow_html=True)
    st.markdown("### Je connais mon programme")
    st.write("Intelaka, Damane Express, Tamwil Moumtaz… Choisissez-le : quelques questions suffisent pour savoir si vous y avez droit.")
    if st.button("Choisir un programme", type="primary", key="go_programme"):
        st.switch_page("pages/1_Programme.py")
with b.container(key="hero_b"):
    st.markdown('<p class="fp-eyebrow">Votre besoin</p>', unsafe_allow_html=True)
    st.markdown("### Je pars de mon objectif")
    st.write("Dites ce que vous voulez financer. FundPilot compare les pistes selon le montant, le coût et les délais, et recommande la meilleure.")
    if st.button("Trouver la meilleure piste", type="primary", key="go_goal"):
        st.switch_page("pages/3_Goal.py")

st.write("")
st.markdown('<p class="fp-eyebrow">Comment cela se passe</p>', unsafe_allow_html=True)
theme.how_it_works([("Choix", "Votre programme, ou la piste que FundPilot recommande."),
                    ("Piste", "Votre éligibilité, avec les raisons et les sources."),
                    ("Identité", "CIN et visage, sur cet ordinateur. Nécessaire pour créer le dossier."),
                    ("Dossier", "Les documents Word en français, prêts à relire."),
                    ("Envoi", "Dépôt sur le portail et suivi, avec votre accord.")])
st.caption("Vos photos d'identité sont effacées après usage et ne sont jamais envoyées à un modèle. Les indications d'éligibilité ne sont pas une décision officielle.")
