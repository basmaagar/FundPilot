"""FundPilot, étape III : vérification d'identité : CIN -> OCR -> formulaire de correction -> comparaison du visage -> poses.

Lancer l'application :  streamlit run app.py        (depuis la racine du projet ; cette page est atteinte depuis l'accueil)

Les photos sont lues sur cet ordinateur (avec FUNDPILOT_STORE=s3, celles du téléphone passent par AWS). Seul le JSON final (sans photos) est enregistré dans data/applications/.
"""
import os
import sys
from pathlib import Path

import cv2
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))      # les modules d'identité sont à la racine du projet

from identity import face_match
from services import ServiceError
from services import identity as idsvc
from services.identity import FORM_ORDER, LOW_CONF, POSE, SIDE, SLOT
import storage
from storage import net
from storage.handoff import Handoff, qr_png

st.set_page_config(page_title="FundPilot - vérification d'identité", layout="wide")
from ui import theme
theme.apply()
theme.topbar()


# ---------------------------------------------------------------- cached heavy objects
@st.cache_resource
def get_backend(name):
    return idsvc.get_backend(name)


@st.cache_resource
def get_pose_detector():
    return idsvc.get_pose_detector()


@st.cache_resource
def get_handoff():
    """One vault and one phone-handoff server for the whole app (in memory, or S3 if FUNDPILOT_STORE=s3)."""
    vault = storage.get_vault()
    port = int(os.environ.get("FUNDPILOT_HANDOFF_PORT", "8765"))
    root = getattr(vault.store, "root", Path("data"))
    h = Handoff(vault, port=port, secret_path=root / ".handoff.key", page=idsvc.phone_page(idsvc.PHONE_PAGE))      # the local vault hands out relative upload links: they work on any address
    vault.purge_expired()                              # safety net at start-up
    return h                                           # listens on the network only once a link is asked for


class BytesUpload:
    """Behaves like an uploaded file (getvalue) for photos that arrived from the phone."""
    def __init__(self, data):
        self._bytes = data

    def getvalue(self):
        return self._bytes


def to_rgb(img):
    return cv2.cvtColor(img, cv2.COLOR_BGR2RGB)


class MemUpload:
    """Behaves like an uploaded file (getvalue) for a card captured live."""
    def __init__(self, card):
        self._bytes = cv2.imencode(".jpg", card, [cv2.IMWRITE_JPEG_QUALITY, 95])[1].tobytes()

    def getvalue(self):
        return self._bytes


def run_live(side, source, holder, timeout=90):
    """Show the camera with the guide box in `holder` until the card is captured. Returns the card or None."""
    card, err = idsvc.capture_side(side, source, lambda view: holder.image(to_rgb(view)), timeout)
    if card is None:
        (holder.error if err.startswith("Impossible") else holder.warning)(err)
    return card


# ---------------------------------------------------------------- UI
theme.stepper(2)
theme.heading("Étape III · Identité", "Vérifier votre identité", "Votre CIN et votre visage sont comparés sur cet ordinateur. "
              "Les images sont lues ici, jamais par un modèle en ligne, et effacées après usage.")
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
    backend_name = st.selectbox("Moteur de reconnaissance faciale", list(face_match.BACKENDS))
    cropped = st.checkbox("Les photos sont déjà recadrées sur la carte", value=False)
    st.caption("Astuce : lancez d'abord face_match.py pour que le seuil vienne de vos propres mesures FAR/FRR.")
ss = st.session_state
from ui import persist
persist.restore(ss)
handoff = get_handoff()
vault = handoff.vault
sid = ss.setdefault("sid", storage.new_session_id())
if not ss.get("_id_opened"):                               # page rechargée : les photos reçues du téléphone ne survivent pas
    ss["_id_opened"] = True
    if vault.received(sid):
        vault.purge_session(sid, reason="refresh")

# ---- 0. privacy and consent
st.header("Confidentialité et consentement")
agree = st.checkbox(vault.consent_text(), value=vault.has_consent(sid), key="consent_box")
if agree:
    if not vault.has_consent(sid):
        vault.record_consent(sid)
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
    try:
        ss.phone = {slot: BytesUpload(vault.get_image_bytes(sid, slot)) for slot in got}
    finally:
        vault.purge_session(sid, reason="processed")
    handoff.revoke(sid)                                # the link has been used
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
        if handoff.page is idsvc.NOT_BUILT:
            st.error("Page du téléphone non construite : le transfert depuis le téléphone est indisponible. Lancez `npm --prefix web run build`, puis relancez FundPilot. "
                     "En attendant, utilisez la webcam ou des fichiers.")
        elif st.button("Afficher le QR code"):
            handoff.start()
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
                       "Le lien dure 10 minutes, ne sert qu'une fois, pour un seul téléphone, et ne vaut que pour cette session.")
            if _frag:
                _frag(run_every=2)(phone_panel)()
            else:
                phone_panel()
                st.button("Vérifier l'arrivée des photos")
        with st.expander("Le téléphone n'arrive pas à ouvrir le lien ?"):
            ping = f"{handoff.base_url()}/ping"
            st.markdown("1. Affichez le QR code, puis scannez ce code de test. Si le téléphone affiche une coche verte, le réseau est bon et seul le vrai lien pose problème.")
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
        ss.pop("ocr", None)
        try:
            photos = [idsvc.clean_image(f.getvalue()) for f in (up_front, up_back)]
            ss.cards, ss.reports, result, err = idsvc.read_card(*photos, cropped, engine)
            if result:
                ss.ocr = result
            if err:                                     # moteur absent, plantage du moteur...
                st.error(err)
        except ServiceError as e:
            st.error(str(e))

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
    merged = idsvc.ocr.merge_sides(ss.ocr["front"], ss.ocr["back"])
    for r in ss.ocr.values():
        for flag in r["flags"]:
            st.warning(flag)
    mrz = ss.ocr["back"].get("mrz")
    if mrz:
        ok = mrz["checks"]["all"]
        (st.success if ok else st.warning)("Chiffres de contrôle MRZ : " + ("tous valides" if ok else f"certains échouent {mrz['checks']}"))
    missing = idsvc.unread(ss)
    if missing:
        st.warning("Champs non lus : " + ", ".join(label for k, label in FORM_ORDER if k in missing) + ". Reprenez la photo de la carte ci-dessus "
                   "(bien à plat, sans reflet), ou saisissez ces champs à la main.")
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
        by_hand = st.checkbox("J'ai comparé à ma carte les champs que j'ai saisis à la main", key="manual_ok") if missing else False
        confirmed = st.form_submit_button("Confirmer les données")
    if confirmed:
        try:
            idsvc.confirm(ss, {**form, "manual_ok": by_hand})
            persist.save(ss)
            st.success("Données confirmées.")
        except ServiceError as e:
            st.error(str(e))

# ---- 3. face match
if "confirmed" in ss and (ss.get("cards") or {}).get("front") is not None:
    st.header("Comparaison du visage")
    selfie = (st.camera_input("Prendre un selfie") or st.file_uploader("...ou téléverser un selfie", type=["jpg", "jpeg", "png"])
              or (ss.get("phone") or {}).get("selfie"))
    if selfie:
        get_backend(backend_name)
        try:
            face, err = idsvc.compare_face(ss.cards["front"], idsvc.clean_image(selfie.getvalue()), backend_name)
        except ServiceError as e:
            face, err = None, str(e)
        if err:
            st.error(err)
        else:
            ss.face = face
            persist.save(ss)
            score, th = face["score"], face["threshold"]
            (st.success if face["match"] else st.error)(
                f"similarité {score:.3f} / seuil {th:.3f} -> {'CORRESPOND' if face['match'] else 'NE CORRESPOND PAS'}")

# ---- 4. pose challenge
if ss.get("face", {}).get("match"):
    st.header("Test de présence réelle : deux poses de la tête")
    if "poses" not in ss:
        ss.poses = idsvc.pose.random_poses(2)
    get_pose_detector()
    results = []
    for i, p in enumerate(ss.poses):
        shot = st.camera_input(f"Pose {i + 1} : tournez la tête vers **{POSE.get(p, p.upper())}**, puis prenez la photo", key=f"pose{i}")
        if shot:
            got = idsvc.check_pose(p, shot.getvalue())
            if got is None:
                st.error("Aucun visage trouvé.")
                results.append(False)
            else:
                ok, yaw, pitch = got
                (st.success if ok else st.error)(f"{POSE.get(p, p.upper())} : {'OK' if ok else 'mauvaise pose'} (lacet {yaw:+.2f}, tangage {pitch:+.2f})")
                results.append(ok)
    if len(results) == len(ss.poses):
        ss.liveness = all(results)
        persist.save(ss)
        if idsvc.verified(ss):
            idsvc.end_verification(ss)                 # photos et lecture brute supprimées tout de suite ; le résultat reste
    if st.button("Nouvelles poses au hasard"):
        for k in ("poses", "liveness"):
            ss.pop(k, None)
        st.rerun()

# ---- 5. decision
if "confirmed" in ss and "face" in ss:
    st.header("Résultat")
    record = idsvc.decision(ss)
    verdict = record["verdict"]                          # la valeur reste en anglais : d'autres modules la lisent
    (st.success if verdict == "VERIFIED" else st.warning)("IDENTITÉ VÉRIFIÉE" if verdict == "VERIFIED" else "IDENTITÉ NON VÉRIFIÉE")
    st.json(record)
    if verdict == "VERIFIED":
        if st.button("Continuer : préparer mon dossier", type="primary", key="to_dossier"):
            st.switch_page("pages/2_Assistant.py")
    else:
        st.caption("L'identité doit être vérifiée pour créer le dossier : reprenez la photo du visage ou le test de présence ci-dessus.")
    st.caption("« Enregistrer » écrit ce résultat, avec les données confirmées mais sans photo, dans un fichier de cet ordinateur (data/applications).")
    if st.button("Enregistrer"):
        path = idsvc.save_decision(record)
        st.success(f"Enregistré : {path}")