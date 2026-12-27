"""FundPilot, étape III : vérification d'identité : CIN -> OCR -> formulaire de correction -> comparaison du visage -> poses.

Lancer l'application :  streamlit run app.py        (depuis la racine du projet ; cette page est atteinte depuis l'accueil)

Rien ne quitte votre ordinateur. Seul le JSON final (sans photos) est enregistré dans data/applications/.
"""
import json
import os
import random
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))      # les modules d'identité sont à la racine du projet

from identity import card_detect
from identity import face_match
from identity import ocr_extract as ocr
from identity import pose_challenge as pose
from identity import live_capture as live_cap
from identity import ocr_fallback
from rag.gemini import api_key as gemini_api_key
import storage
from storage import net
from storage.handoff import Handoff, qr_png

st.set_page_config(page_title="FundPilot - vérification d'identité", layout="wide")
from ui import theme
theme.apply()
theme.topbar()
LOW_CONF = 0.80
SIDE = {"front": "Recto", "back": "Verso"}
SLOT = {"front": "recto", "back": "verso", "selfie": "selfie"}
POSE = {"left": "la GAUCHE", "right": "la DROITE", "up": "le HAUT", "down": "le BAS"}
FORM_ORDER = [("last_name", "Nom"), ("first_name", "Prénom"), ("birth_date", "Date de naissance (AAAA-MM-JJ)"),
              ("birth_place", "Lieu de naissance"), ("cin_number", "Numéro de CIN"), ("expiry_date", "Date d'expiration (AAAA-MM-JJ)"),
              ("sex", "Sexe"), ("civil_status_number", "Numéro d'état civil"), ("card_number", "Numéro de carte"),
              ("father_name", "Père"), ("mother_name", "Mère"), ("address", "Adresse")]


# ---------------------------------------------------------------- cached heavy objects
@st.cache_resource
def get_backend(name):
    return face_match.BACKENDS[name]()


@st.cache_resource
def get_pose_detector():
    return pose.PoseDetector()


@st.cache_resource
def get_handoff():
    """One vault and one phone-handoff server for the whole app (local vault, or S3 if FUNDPILOT_STORE=s3)."""
    vault = storage.get_vault()
    port = int(os.environ.get("FUNDPILOT_HANDOFF_PORT", "8765"))
    root = getattr(vault.store, "root", Path("data"))
    h = Handoff(vault, port=port, secret_path=root / ".handoff.key")      # the local vault hands out relative upload links: they work on any address
    vault.purge_expired()                              # safety net at start-up
    return h.start()


class BytesUpload:
    """Behaves like an uploaded file (getvalue) for photos that arrived from the phone."""
    def __init__(self, data):
        self._bytes = data

    def getvalue(self):
        return self._bytes


def decode(upload):
    return cv2.imdecode(np.frombuffer(upload.getvalue(), np.uint8), cv2.IMREAD_COLOR)


def warp(upload, side, cropped):
    """Detect, warp and quality-check an uploaded photo (card_detect works on files)."""
    with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as f:
        f.write(upload.getvalue())
    try:
        return card_detect.process(Path(f.name), cropped, side)
    finally:
        Path(f.name).unlink(missing_ok=True)


def to_rgb(img):
    return cv2.cvtColor(img, cv2.COLOR_BGR2RGB)


def merge_fields(front, back):
    return ocr.merge_sides(front, back)


class MemUpload:
    """Behaves like an uploaded file (getvalue) for a card captured live."""
    def __init__(self, card):
        self._bytes = cv2.imencode(".jpg", card, [cv2.IMWRITE_JPEG_QUALITY, 95])[1].tobytes()

    def getvalue(self):
        return self._bytes


def run_live(side, source, holder, timeout=90):
    """Show the camera with the guide box in `holder` until the card is captured. Returns the card or None."""
    cap = live_cap.open_camera(source)
    if not cap.isOpened():
        holder.error("Impossible d'ouvrir la caméra. Vérifiez l'indice, fermez les autres applications qui l'utilisent, ou utilisez l'onglet « Téléverser ».")
        return None
    sc, t0, card = live_cap.SideCapturer(side), time.time(), None
    try:
        while time.time() - t0 < timeout:
            ok, frame = cap.read()
            if not ok:
                break
            view, card, _ = sc.step(frame)
            h, w = view.shape[:2]
            holder.image(to_rgb(cv2.resize(view, (800, int(800 * h / w)))))
            if card is not None:
                break
    finally:
        cap.release()
    if card is None:
        holder.warning("Rien n'a été capturé. Remplissez le cadre, utilisez un fond uni et une bonne lumière, puis réessayez.")
    return card


# ---------------------------------------------------------------- UI
theme.stepper(2)
theme.heading("Étape III · Identité", "Vérifier votre identité", "Votre CIN et votre visage sont comparés sur cet ordinateur. "
              "Les images restent locales et sont effacées après usage ; seul le secours Gemini, désactivé par défaut et soumis à votre consentement, enverrait des extraits.")
from ui import persist as _persist
_persist.restore(st.session_state)                      # après un rafraîchissement : retrouver le programme retenu
if ss_route := st.session_state.get("goal_route"):
    st.caption(f"**Programme retenu :** {ss_route['name']}. La vérification d'identité est nécessaire pour créer le dossier complet.")
else:
    st.info("Aucun programme n'est encore retenu. Vous pouvez vérifier votre identité maintenant, mais choisissez un programme "
            "ou un objectif depuis l'accueil pour créer votre dossier.")
with st.expander("Réglages avancés (lecture de la carte, reconnaissance faciale)"):
    engine = st.selectbox("Moteur OCR", ["tesseract", "rapidocr", "ensemble", "paddle"],
                          help="ensemble = RapidOCR + Tesseract, meilleure lecture par champ. Lancez python -m tools.bench_ocr pour comparer.")
    use_gemini = st.checkbox("Secours Gemini vision (un champ à la fois)", value=False,
                             help="Seuls les champs peu fiables sont envoyés, et seulement si vous y consentez plus bas.")
    gem_key = (gemini_api_key() or "") if use_gemini else ""      # clé lue dans .env, jamais saisie ici
    if use_gemini and not gem_key:
        st.caption("Aucune clé Gemini configurée (`GEMINI_API_KEYS` dans `.env`) : le secours reste désactivé.")
    backend_name = st.selectbox("Moteur de reconnaissance faciale", list(face_match.BACKENDS))
    cropped = st.checkbox("Les photos sont déjà recadrées sur la carte", value=False)
    st.caption("Astuce : lancez d'abord face_match.py pour que le seuil vienne de vos propres mesures FAR/FRR.")
ss = st.session_state
from ui import persist
persist.restore(ss)
handoff = get_handoff()
vault = handoff.vault
sid = ss.setdefault("sid", storage.new_session_id())

# ---- 0. privacy and consent
st.header("Confidentialité et consentement")
agree = st.checkbox(vault.consent_text(), value=vault.has_consent(sid), key="consent_box")
gemini_ok = st.checkbox("J'autorise aussi l'envoi de recadrages de champs à Google Gemini quand l'OCR hésite "
                        "(uniquement si activé dans le menu latéral).", value=vault.has_consent(sid, "gemini_crop_fallback"),
                        key="consent_gemini", disabled=not agree)
if agree:
    purposes = ("identity_check", "gemini_crop_fallback") if gemini_ok else ("identity_check",)
    if not vault.has_consent(sid) or vault.has_consent(sid, "gemini_crop_fallback") != gemini_ok:
        vault.record_consent(sid, purposes)
elif vault.has_consent(sid):
    vault.withdraw(sid)
    st.info("Consentement retiré : vos photos ont été supprimées.")
if st.button("Supprimer mes données maintenant"):
    vault.withdraw(sid)
    for k in ("live", "cards", "reports", "ocr", "confirmed", "face", "liveness", "poses", "phone"):
        ss.pop(k, None)
    ss.sid = storage.new_session_id()
    st.rerun()
st.caption(f"Stockage : {type(vault.store).__name__}" + (" (chiffré)" if getattr(vault.store, "encrypted", False) else "")
           + f" - images supprimées après traitement, au plus {vault.max_age_s // 60} min.")
if use_gemini and not vault.has_consent(sid, "gemini_crop_fallback"):
    st.warning("Le secours Gemini est activé mais vous ne l'avez pas autorisé plus haut : il ne sera pas utilisé.")

# ---- 1. capture or upload
st.header("Votre CIN")
live = ss.setdefault("live", {})
tab_live, tab_up, tab_phone = st.tabs(["Caméra en direct", "Téléverser des photos", "Utiliser mon téléphone"])
with tab_live:
    cam = st.text_input("Caméra (0 = webcam par défaut)", "0")
    holder = st.empty()
    c1, c2, c3 = st.columns(3)
    todo = None
    if c1.button("Capturer le RECTO", type="primary"):
        todo = "front"
    if c2.button("Capturer le VERSO"):
        todo = "back"
    if c3.button("Effacer les captures"):
        ss.live = live = {}
        for k in ("cards", "reports", "ocr", "confirmed", "face", "liveness", "poses"):
            ss.pop(k, None)
    if todo:
        card = run_live(todo, cam, holder)
        if card is not None:
            live[todo] = card
            for k in ("cards", "reports", "ocr", "confirmed", "face", "liveness"):
                ss.pop(k, None)
            st.rerun()
    cols = st.columns(2)
    for col, side in zip(cols, ("front", "back")):
        if side in live:
            col.image(to_rgb(live[side]), caption=f"{SIDE[side]} capturé")
    if "front" in live and "back" in live:
        st.success("Les deux faces sont capturées. Cliquez sur « Lire la carte » ci-dessous.")
with tab_up:
    u1, u2 = st.columns(2)
    up_front = u1.file_uploader("Recto", type=["jpg", "jpeg", "png", "webp"], key="f")
    up_back = u2.file_uploader("Verso", type=["jpg", "jpeg", "png", "webp"], key="b")
def take_phone_photos():
    """Copies the received photos to memory and deletes them from the storage right away."""
    got = vault.received(sid)
    ss.phone = {slot: BytesUpload(vault.get_image_bytes(sid, slot)) for slot in got}
    vault.purge_session(sid, reason="processed")
    for k in ("cards", "reports", "ocr", "confirmed", "face", "liveness", "phone_link"):
        ss.pop(k, None)


_frag = getattr(st, "fragment", None) or getattr(st, "experimental_fragment", None)


def phone_panel():
    """Shows what arrived and goes on by itself once the three photos are there (every 2 seconds)."""
    got = vault.received(sid)
    st.write("Reçu depuis le téléphone :", ", ".join(SLOT[g] for g in got) if got else "rien pour l'instant")
    if {"front", "back", "selfie"} <= set(got):
        take_phone_photos()
        st.rerun()
    elif {"front", "back"} <= set(got):
        st.info("La carte est arrivée. En attente du selfie (facultatif).")
        if st.button("Continuer sans le selfie", key="phone_go"):
            take_phone_photos()
            st.rerun()


with tab_phone:
    if not vault.has_consent(sid):
        st.info("Cochez d'abord la case de consentement ci-dessus : rien n'est envoyé sans elle.")
    elif ss.get("phone"):
        st.success("Photos reçues et supprimées du stockage. Cliquez sur « Lire la carte » ci-dessous.")
    else:
        cands = handoff.candidates()
        if not cands:
            st.error("Cet ordinateur n'est connecté à aucun réseau : le téléphone ne peut pas l'atteindre. Connectez-vous au Wi-Fi (ou activez le point d'accès "
                     "mobile de Windows et connectez-y le téléphone), puis rechargez la page.")
        if len(cands) > 1:
            names = [f"{ip}  ({n})" if n else ip for ip, n, _ in cands]
            pick = st.selectbox("Adresse de l'ordinateur que le téléphone utilisera", names, help="Choisissez celle du même Wi-Fi que le téléphone. "
                                "Les adaptateurs virtuels (Docker, WSL, VirtualBox) ne fonctionnent pas.")
            ip = cands[names.index(pick)][0]
            if ip != handoff.public_host:
                handoff.public_host = ip
                ss.pop("phone_link", None)
        if st.button("Afficher le QR code"):
            ss.phone_link = handoff.create_link(sid)
        if ss.get("phone_link"):
            url = ss.phone_link
            png = qr_png(url)
            if png:
                st.image(png, width=240)
            else:
                st.warning("L'image QR nécessite le paquet « qrcode » (pip install qrcode). Saisissez plutôt l'adresse ci-dessous dans le navigateur du téléphone.")
            st.code(url)
            st.caption("Scannez avec l'appareil photo du téléphone. Le téléphone doit être sur le même Wi-Fi (pas en données mobiles, pas sur un réseau invité). "
                       "Le lien dure 10 minutes et ne vaut que pour cette session.")
            if _frag:
                _frag(run_every=2)(phone_panel)()
            else:
                phone_panel()
                st.button("Vérifier l'arrivée des photos")
        with st.expander("Le téléphone n'arrive pas à ouvrir le lien ?"):
            ping = f"{handoff.base_url()}/ping"
            st.markdown("1. Scannez ce code de test. Si le téléphone affiche une coche verte, le réseau est bon et seul le vrai lien pose problème.")
            pp = qr_png(ping)
            if pp:
                st.image(pp, width=160)
            st.code(ping)
            st.markdown("2. Si rien ne s'ouvre : le téléphone et l'ordinateur ne sont pas sur le même réseau, ou Windows bloque le port. "
                        "Lancez ceci une fois dans PowerShell ouvert en administrateur, et gardez le Wi-Fi en réseau *privé* :")
            st.code(net.firewall_command(handoff.port))
            st.caption("Ou lancez `python -m storage.phone_check` dans le dossier du projet : il indique lequel de ces points pose problème.")
if ss.get("phone") and "front" in ss.phone and "back" in ss.phone and not ("front" in live and "back" in live):
    up_front, up_back, cropped = ss.phone["front"], ss.phone["back"], False
if "front" in live and "back" in live:                  # live capture wins over uploads
    up_front, up_back, cropped = MemUpload(live["front"]), MemUpload(live["back"]), True

if up_front and up_back and st.button("Lire la carte", type="primary"):
    with st.spinner("Détection et lecture de la carte..."):
        cards, reports = {}, {}
        for side, up in (("front", up_front), ("back", up_back)):
            card, _, rep = warp(up, side, cropped)
            cards[side], reports[side] = card, rep
        ss.cards, ss.reports = cards, reports
        ss.pop("ocr", None)
        if all(c is not None for c in cards.values()):
            layout = ocr.load_layout()
            fallback = None
            if use_gemini and vault.has_consent(sid, "gemini_crop_fallback"):
                fallback = ocr_fallback.Fallback(gem_key or None)
            try:
                f = ocr.read_front(cards["front"], engine, layout, fallback)
                if fallback:
                    fallback.calls = 0
                b = ocr.read_back(cards["back"], engine, layout, fallback)
                ocr.crosscheck_with_mrz([f, b])
                ss.ocr = {"front": f, "back": b}
            except Exception as e:                      # engine missing, crash inside the engine, ...
                st.error(f"Échec de l'OCR : {e}")

if "cards" in ss:
    cols = st.columns(2)
    for col, side in zip(cols, ("front", "back")):
        card, rep = ss.cards[side], ss.reports[side]
        if card is None:
            col.error(f"{SIDE[side]} : carte introuvable. Reprenez la photo sur une surface unie et contrastée.")
            continue
        col.image(to_rgb(card), caption=f"{SIDE[side]} - {rep.get('orient', '')}")
        if not rep["ok"]:
            col.warning(f"{SIDE[side]} : " + ", ".join(rep["problems"]) + " - il vaut mieux reprendre la photo.")

# ---- 2. correction form
if "ocr" in ss:
    st.header("Vérifiez et corrigez les données")
    merged = merge_fields(ss.ocr["front"], ss.ocr["back"])
    for r in ss.ocr.values():
        for flag in r["flags"]:
            st.warning(flag)
    mrz = ss.ocr["back"].get("mrz")
    if mrz:
        ok = mrz["checks"]["all"]
        (st.success if ok else st.warning)("Chiffres de contrôle MRZ : " + ("tous valides" if ok else f"certains échouent {mrz['checks']}"))
    form = {}
    with st.form("correction"):
        for key, label in FORM_ORDER:
            f = merged.get(key)
            if f is None:
                form[key] = st.text_input(f"{label} (non lu)", value="", key=f"fld_{key}")
                continue
            sure = f["conf"] >= LOW_CONF and not f.get("flags")
            note = f"source {f['source']}, confiance {f['conf']:.0%}" + ("" if sure else "  -  VÉRIFIEZ CE CHAMP")
            if f.get("flags"):
                note += "  |  " + "; ".join(f["flags"])
            form[key] = st.text_input(f"{label}" + ("" if sure else " (!)"), value=f["value"], help=note, key=f"fld_{key}")
            if not sure:
                st.caption(f":orange[{label}: {note}]")
        confirmed = st.form_submit_button("Confirmer les données")
    if confirmed:
        ss.confirmed = {k: v.strip() for k, v in form.items() if v.strip()}
        persist.save(ss)
        st.success("Données confirmées.")

# ---- 3. face match
if "confirmed" in ss and ss.cards.get("front") is not None:
    st.header("Comparaison du visage")
    selfie = (st.camera_input("Prendre un selfie") or st.file_uploader("...ou téléverser un selfie", type=["jpg", "jpeg", "png"])
              or (ss.get("phone") or {}).get("selfie"))
    if selfie:
        backend = get_backend(backend_name)
        id_out = face_match.embed_id_card(backend, ss.cards["front"])
        sf_out = backend.embed(decode(selfie))
        if id_out is None:
            st.error("Aucun visage trouvé sur le portrait de la carte. Reprenez la photo du recto.")
        elif sf_out is None:
            st.error("Aucun visage trouvé dans le selfie.")
        else:
            th_file = face_match.OUT_DIR / "threshold.json"
            info = json.loads(th_file.read_text()) if th_file.exists() else {}
            th = info.get("threshold", backend.default_threshold)
            score = float(id_out[0] @ sf_out[0])
            ss.face = {"score": round(score, 4), "threshold": round(th, 4), "match": score >= th, "backend": backend.name}
            persist.save(ss)
            (st.success if score >= th else st.error)(
                f"similarité {score:.3f} / seuil {th:.3f} -> {'CORRESPOND' if score >= th else 'NE CORRESPOND PAS'}")

# ---- 4. pose challenge
if ss.get("face", {}).get("match"):
    st.header("Test de présence réelle : deux poses de la tête")
    if "poses" not in ss:
        ss.poses = pose.random_poses(2, random)
    det = get_pose_detector()
    results = []
    for i, p in enumerate(ss.poses):
        shot = st.camera_input(f"Pose {i + 1} : tournez la tête vers **{POSE.get(p, p.upper())}**, puis prenez la photo", key=f"pose{i}")
        if shot:
            lm = det.landmarks(decode(shot))
            if lm is None:
                st.error("Aucun visage trouvé.")
                results.append(False)
            else:
                yaw, pitch = pose.head_angles(lm)
                ok = pose.pose_ok(p, yaw, pitch)
                (st.success if ok else st.error)(f"{POSE.get(p, p.upper())} : {'OK' if ok else 'mauvaise pose'} (lacet {yaw:+.2f}, tangage {pitch:+.2f})")
                results.append(ok)
    if len(results) == len(ss.poses):
        ss.liveness = all(results)
        persist.save(ss)
    if st.button("Nouvelles poses au hasard"):
        for k in ("poses", "liveness"):
            ss.pop(k, None)
        st.rerun()

# ---- 5. decision
if "confirmed" in ss and "face" in ss:
    st.header("Résultat")
    verdict = "VERIFIED" if ss.face["match"] and ss.get("liveness") else "NOT VERIFIED"      # the stored value stays English: other modules read it
    (st.success if verdict == "VERIFIED" else st.warning)("IDENTITÉ VÉRIFIÉE" if verdict == "VERIFIED" else "IDENTITÉ NON VÉRIFIÉE")
    record = {"timestamp": datetime.now().isoformat(timespec="seconds"), "verdict": verdict,
              "data": ss.confirmed, "face": ss.face, "liveness": bool(ss.get("liveness")),
              "poses": ss.get("poses", [])}
    st.json(record)
    if verdict == "VERIFIED":
        if st.button("Continuer : préparer mon dossier", type="primary", key="to_dossier"):
            st.switch_page("pages/2_Assistant.py")
    else:
        st.caption("L'identité doit être vérifiée pour créer le dossier : reprenez la photo du visage ou le test de présence ci-dessus.")
    if st.button("Enregistrer"):
        out = Path("data/applications")
        out.mkdir(parents=True, exist_ok=True)
        path = out / f"application_{datetime.now():%Y%m%d_%H%M%S}.json"
        path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
        st.success(f"Enregistré : {path}")