"""Ce que font les écrans, sans interface : fonctions Python pures appelées par l'API (api/) et par les pages Streamlit.

`ss` est partout l'état de la session : un dictionnaire (API) ou st.session_state (Streamlit), avec les mêmes clés.
Aucun module d'ici n'importe streamlit."""


class ServiceError(Exception):
    """Une erreur prévue : le texte, en français, est montré tel quel à la personne."""
