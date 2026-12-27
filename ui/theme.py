"""Identité visuelle de FundPilot : gris clair chaud, doré ancien, titres en Cormorant Garamond, texte en Hanken Grotesk.
Les polices sont dans static/fonts (servies par Streamlit : rien n'est chargé depuis Internet). Le thème de base est dans .streamlit/config.toml ;
ce module ajoute les détails que la configuration ne couvre pas : la barre d'étapes, les cartes, l'en-tête de page."""
import html

import streamlit as st

STEPS = ["Choix", "Piste", "Identité", "Dossier", "Envoi"]
GOLD, INK, PAPER, LINE = "#8C6A2B", "#262521", "#F4F3F0", "#DAD6CC"

CSS = f"""
<style>
@font-face {{ font-family: 'Cormorant Garamond'; font-weight: 500; font-style: normal; font-display: swap;
  src: url(app/static/fonts/cormorant-garamond-latin-500-normal.woff2) format('woff2'); }}
@font-face {{ font-family: 'Cormorant Garamond'; font-weight: 600; font-style: normal; font-display: swap;
  src: url(app/static/fonts/cormorant-garamond-latin-600-normal.woff2) format('woff2'); }}
@font-face {{ font-family: 'Cormorant Garamond'; font-weight: 500; font-style: italic; font-display: swap;
  src: url(app/static/fonts/cormorant-garamond-latin-500-italic.woff2) format('woff2'); }}
@font-face {{ font-family: 'Hanken Grotesk'; font-weight: 400; font-display: swap; src: url(app/static/fonts/hanken-grotesk-latin-400-normal.woff2) format('woff2'); }}
@font-face {{ font-family: 'Hanken Grotesk'; font-weight: 500; font-display: swap; src: url(app/static/fonts/hanken-grotesk-latin-500-normal.woff2) format('woff2'); }}
@font-face {{ font-family: 'Hanken Grotesk'; font-weight: 600; font-display: swap; src: url(app/static/fonts/hanken-grotesk-latin-600-normal.woff2) format('woff2'); }}

html, body, [class*="st-"] {{ font-family: 'Hanken Grotesk', 'Helvetica Neue', Arial, sans-serif; }}
h1, h2, h3, .fp-serif {{ font-family: 'Cormorant Garamond', Georgia, 'Times New Roman', serif !important; font-weight: 500 !important; letter-spacing: -0.005em; color: {INK}; }}
h1 *, h2 *, h3 * {{ font-family: inherit !important; font-weight: inherit !important; }}
h1 {{ font-size: 2.9rem !important; line-height: 1.08 !important; }}
h2, h3 {{ font-size: 1.7rem !important; line-height: 1.15 !important; }}
.block-container {{ max-width: 1040px; padding-top: 2.4rem; }}
#MainMenu, footer, [data-testid="stDecoration"], [data-testid="stToolbar"], [data-testid="stHeader"] {{ visibility: hidden; }}


/* barre supérieure : marque à gauche, liens texte, langue discrète à droite */
[data-testid="stSidebarNav"] {{ display:none; }}
.st-key-topbar {{ border-bottom:1px solid {LINE}; padding-bottom:.55rem; margin-bottom:1.6rem; align-items:center; }}
.st-key-topbar .fp-wordmark {{ font-family:'Cormorant Garamond',Georgia,serif; font-weight:600; font-size:1.55rem; letter-spacing:.02em; color:{INK}; line-height:1; }}
.st-key-topbar a, .st-key-topbar a * {{ font-size:.72rem !important; letter-spacing:.16em; text-transform:uppercase; color:#6f6b61 !important; text-decoration:none !important; background:transparent !important; border:0 !important; padding:.2rem 0 !important; min-height:0 !important; }}
.st-key-topbar a:hover, .st-key-topbar a:hover * {{ color:{GOLD} !important; }}
.st-key-topbar a[aria-current="page"], .st-key-topbar a[aria-current="page"] * {{ color:{INK} !important; border-bottom:1px solid {GOLD} !important; border-radius:0 !important; }}
.st-key-lang_pick button, .st-key-lang_pick [role="radio"], .st-key-lang_pick [data-testid^="stBaseButton"] {{ background:transparent !important; border:0 !important; box-shadow:none !important; font-size:.72rem !important; letter-spacing:.16em; color:#8a867b !important; min-height:0 !important; padding:.15rem .35rem !important; }}
.st-key-lang_pick [aria-checked="true"], .st-key-lang_pick [aria-pressed="true"], .st-key-lang_pick [data-testid="stBaseButton-segmented_controlActive"] {{ color:{INK} !important; font-weight:600 !important; border-bottom:1px solid {GOLD} !important; border-radius:0 !important; }}

/* page d'accueil */
.fp-hero {{ padding:2.2rem 0 1.4rem; }}
.fp-hero h1 {{ font-size:3.6rem !important; line-height:1.04 !important; max-width:22ch; margin:.2rem 0 1rem !important; }}
.fp-hero h1 em {{ color:{GOLD}; font-style:italic; }}
.fp-hero .fp-lede {{ max-width:56ch; font-size:1.12rem; }}
[class*="st-key-hero"] {{ background:#fff; border:1px solid {LINE} !important; border-top:3px solid {GOLD} !important; border-radius:2px !important; padding:1.1rem 1.1rem .6rem; min-height:15rem; }}
[class*="st-key-hero"] h3 {{ font-size:1.9rem !important; margin:.1rem 0 .5rem !important; }}
.fp-how {{ display:grid; grid-template-columns:repeat(5,1fr); gap:1.4rem; margin:.4rem 0 1.2rem; padding:0; list-style:none; counter-reset:n; }}
.fp-how li {{ border-top:1px solid {LINE}; padding-top:.7rem; font-size:.92rem; color:#4d4a42; }}
.fp-how li b {{ display:block; font-family:'Cormorant Garamond',Georgia,serif; font-size:1.25rem; color:{INK}; font-weight:600; }}
.fp-how li i {{ font-family:'Cormorant Garamond',Georgia,serif; color:{GOLD}; font-size:1.05rem; display:block; }}
@media (max-width: 900px) {{ .fp-how {{ grid-template-columns:1fr; }} .fp-hero h1 {{ font-size:2.5rem !important; }} }}

/* marque et barre d'étapes */
.fp-brand {{ display:flex; justify-content:space-between; align-items:baseline; border-bottom:1px solid {LINE}; padding-bottom:.7rem; margin-bottom:1.6rem; }}
.fp-brand b {{ font-family:'Cormorant Garamond',Georgia,serif; font-weight:600; font-size:1.55rem; letter-spacing:.02em; color:{INK}; }}
.fp-brand span {{ font-size:.74rem; letter-spacing:.2em; text-transform:uppercase; color:#8a867b; }}
.fp-steps {{ display:flex; gap:0; margin:0 0 2.2rem 0; padding:0; list-style:none; }}
.fp-steps li {{ flex:1; padding-top:.7rem; border-top:1px solid {LINE}; font-size:.78rem; letter-spacing:.14em; text-transform:uppercase; color:#9a968b; }}
.fp-steps li i {{ font-family:'Cormorant Garamond',Georgia,serif; font-size:1.05rem; letter-spacing:0; margin-right:.5rem; font-style:italic; text-transform:none; }}
.fp-steps li.done {{ border-top:1px solid {GOLD}; color:#6d6a61; }}
.fp-steps li.now {{ border-top:2px solid {GOLD}; color:{INK}; font-weight:600; }}
.fp-steps li.now i {{ color:{GOLD}; }}

/* en-tête d'écran */
.fp-eyebrow {{ font-size:.74rem; letter-spacing:.22em; text-transform:uppercase; color:{GOLD}; font-weight:600; margin:0 0 .5rem 0; }}
.fp-lede {{ font-size:1.08rem; line-height:1.6; color:#55524a; max-width:38rem; margin:.2rem 0 1.6rem 0; }}

/* cartes et boutons : filets fins, angles quasi droits, pas d'ombres */
[data-testid="stVerticalBlockBorderWrapper"] {{ background:#fff; border:1px solid {LINE} !important; border-radius:2px !important; box-shadow:none !important; }}
.stButton > button, .stDownloadButton > button, [data-testid="stFormSubmitButton"] > button {{ border-radius:2px; letter-spacing:.04em; font-weight:500; box-shadow:none; }}
.stButton > button[kind="primary"], [data-testid="stFormSubmitButton"] > button[kind="primaryFormSubmit"] {{ background:{GOLD}; border:1px solid {GOLD}; color:#fff; }}
.stButton > button[kind="primary"]:hover {{ background:#74561f; border-color:#74561f; }}
.stButton > button[kind="secondary"] {{ background:transparent; border:1px solid #bdb8ab; color:{INK}; }}
.stButton > button[kind="secondary"]:hover {{ border-color:{GOLD}; color:{GOLD}; }}
[data-testid="stMetricValue"] {{ font-family:'Cormorant Garamond',Georgia,serif; font-weight:500; }}
[data-testid="stAlert"] {{ border-radius:2px; box-shadow:none; background:#fff !important; border:1px solid {LINE}; border-left:3px solid {GOLD}; }}
[data-testid="stAlert"], [data-testid="stAlert"] * {{ color:{INK} !important; }}
[data-tag], [data-baseweb="tag"] {{ background:#EDE6D3 !important; border-radius:2px !important; }}
[data-tag], [data-tag] *, [data-baseweb="tag"], [data-baseweb="tag"] * {{ color:{INK} !important; }}
[data-testid="stAlertContainer"] {{ background:#fff !important; }}
/* les icônes Material sont une police à ligatures : ne pas leur appliquer la police du texte */
/* dépôt de fichiers en français (Streamlit n'a pas de traduction pour ce composant) */
[data-testid="stFileUploaderDropzone"] button [data-testid="stMarkdownContainer"] {{ display:none !important; }}
[data-testid="stFileUploaderDropzone"] button > div::after {{ content:"Choisir un fichier"; font-size:.85rem; margin-left:.4rem; }}
[data-testid="stFileUploaderDropzoneInstructions"] span {{ display:none !important; }}
[data-testid="stFileUploaderDropzoneInstructions"]::after {{ content:"Un fichier · 25 Mo au plus"; font-size:.8rem; color:#6B675E; }}
[class*="st-key-pup_"] [data-testid="stFileUploaderDropzoneInstructions"]::after {{ content:"PDF, PNG ou JPEG · 10 Mo au plus"; }}
[class*="st-key-up_"] [data-testid="stFileUploaderDropzoneInstructions"]::after {{ content:"Word, PDF ou texte · 25 Mo au plus"; }}
[data-testid="stIconMaterial"], [class*="material-symbols"], span[translate="no"] {{ font-family:'Material Symbols Rounded','Material Symbols Outlined' !important; }}
[data-testid="stSidebar"] {{ background:#ECEAE5; border-right:1px solid {LINE}; }}
[data-testid="stTabs"] [role="tab"] {{ letter-spacing:.06em; }}
[data-testid="stHorizontalBlock"] {{ align-items: stretch; }}
[data-testid="stColumn"] > [data-testid="stVerticalBlock"],
[data-testid="stColumn"] > [data-testid="stVerticalBlock"] > [data-testid="stLayoutWrapper"],
[data-testid="stColumn"] > [data-testid="stVerticalBlock"] > [data-testid="stLayoutWrapper"] > [data-testid="stVerticalBlock"] {{ height:100%; }}
[class*="st-key-card"] {{ background:#fff; border:1px solid {LINE} !important; border-radius:2px !important; box-shadow:none; }}
[class*="st-key-card"] p {{ margin-bottom:.5rem; }}
[class*="st-key-lead"] {{ background:#fff; border:1px solid {GOLD} !important; border-top:3px solid {GOLD} !important; border-radius:2px !important; padding:.6rem .4rem; }}
hr {{ border-color:{LINE}; }}
@media (max-width: 640px) {{ h1 {{ font-size:2.1rem !important; }} .fp-steps li {{ font-size:.62rem; letter-spacing:.06em; }} .fp-steps li i {{ display:none; }} }}
</style>
"""


def apply():
    """À appeler une fois par page, juste après st.set_page_config."""
    st.markdown(CSS, unsafe_allow_html=True)


def brand(right="Financement des entreprises au Maroc"):
    st.markdown(f'<div class="fp-brand"><b>FundPilot</b><span>{html.escape(right)}</span></div>', unsafe_allow_html=True)


def stepper(current):
    """current : indice 0..4 dans STEPS."""
    items = []
    for i, name in enumerate(STEPS):
        cls = "done" if i < current else "now" if i == current else ""
        items.append(f'<li class="{cls}"><i>{["I", "II", "III", "IV", "V"][i]}</i>{html.escape(name)}</li>')
    st.markdown('<ol class="fp-steps">' + "".join(items) + "</ol>", unsafe_allow_html=True)


def heading(eyebrow, title, lede=None):
    st.markdown(f'<p class="fp-eyebrow">{html.escape(eyebrow)}</p>', unsafe_allow_html=True)
    st.markdown(f"# {title}")
    if lede:
        st.markdown(f'<p class="fp-lede">{html.escape(lede)}</p>', unsafe_allow_html=True)


NAV = [("app.py", "Accueil"), ("pages/1_Programme.py", "Programme"), ("pages/3_Goal.py", "Objectif"), ("pages/4_Identite.py", "Identité"),
       ("pages/2_Assistant.py", "Dossier et envoi")]


def topbar(lang=None):
    """En-tête de site : marque à gauche, liens texte au centre, FR / EN discret à droite (seulement si `lang` est donné).
    Renvoie la langue choisie ("fr" ou "en"), ou None si la page n'a pas de choix de langue."""
    with st.container(key="topbar"):
        cols = st.columns([1.6, 5.6, 1] if lang else [1.6, 6.6], vertical_alignment="center")
        cols[0].markdown('<div class="fp-wordmark">FundPilot</div>', unsafe_allow_html=True)
        with cols[1]:
            sub = st.columns([.9, 1.1, 1, .9, 1.6], vertical_alignment="center")
            for c, (path, label) in zip(sub, NAV):
                try:
                    c.page_link(path, label=label)
                except Exception:  # page introuvable (test isolé) : simple texte
                    c.markdown(f'<span style="font-size:.72rem;letter-spacing:.16em;text-transform:uppercase;color:#6f6b61;line-height:1">{html.escape(label)}</span>', unsafe_allow_html=True)
        if not lang:
            return None
        with cols[2]:
            pick = st.segmented_control("Langue", ["FR", "EN"], default=lang.upper(), key="lang_pick", label_visibility="collapsed")
        return (pick or lang).lower()


def hero(eyebrow, title_html, lede):
    """Grand titre d'accueil. `title_html` peut contenir <em> pour l'accent doré."""
    st.markdown(f'<div class="fp-hero"><p class="fp-eyebrow">{html.escape(eyebrow)}</p><h1>{title_html}</h1>'
                f'<p class="fp-lede">{html.escape(lede)}</p></div>', unsafe_allow_html=True)


def how_it_works(items):
    """Ligne de cinq repères (titre, phrase). Les textes sont ceux de l'application, jamais de l'utilisateur."""
    lis = "".join(f'<li><i>{["I", "II", "III", "IV", "V"][n]}</i><b>{html.escape(t)}</b>{html.escape(d)}</li>' for n, (t, d) in enumerate(items))
    st.markdown(f'<ul class="fp-how">{lis}</ul>', unsafe_allow_html=True)
