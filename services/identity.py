"""Étape III : consentement, photos de la CIN (caméra de l'ordinateur, fichiers, téléphone), lecture, correction, visage, poses, décision.

Les images restent dans la mémoire du serveur, au plus la durée du coffre (vault.max_age_s), et partent dès que l'on passe au dossier."""
import base64
import json
import logging
import os
import random
import threading
import time
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

import storage
from identity import card_detect, face_match, live_capture
from identity import ocr_extract as ocr
from identity import pose_challenge as pose
from storage import net
from storage.base import MAX_IMAGE_BYTES, StoreError
from storage.handoff import Handoff, qr_png
from storage.images import nettoyer
from storage.pages import NOT_BUILT, phone_page

from . import ServiceError

LOW_CONF = 0.80
SIDE = {"front": "Recto", "back": "Verso"}
SLOT = {"front": "recto", "back": "verso", "selfie": "selfie"}
POSE = {"left": "la GAUCHE", "right": "la DROITE", "up": "le HAUT", "down": "le BAS"}
ENGINES = ["tesseract", "rapidocr", "ensemble", "paddle"]
FORM_ORDER = [("last_name", "Nom"), ("first_name", "Prénom"), ("birth_date", "Date de naissance (AAAA-MM-JJ)"),
              ("birth_place", "Lieu de naissance"), ("cin_number", "Numéro de CIN"), ("expiry_date", "Date d'expiration (AAAA-MM-JJ)"),
              ("sex", "Sexe"), ("civil_status_number", "Numéro d'état civil"), ("card_number", "Numéro de carte"),
              ("father_name", "Père"), ("mother_name", "Mère"), ("address", "Adresse")]
IMAGES = ("uploads", "live", "phone", "cards", "reports", "ocr")                    # images et lecture brute : courte durée
RESULTS = ("confirmed", "face", "liveness", "poses", "pose_ok")
PHONE_PAGE = Path(__file__).resolve().parent.parent / "web" / "dist" / "telephone.html"     # construite par « npm --prefix web run build » ; lue au premier usage
_lock = threading.RLock()
log = logging.getLogger("fundpilot.identity")


# ---------------------------------------------------------------- objets lourds, une fois par serveur
@lru_cache(maxsize=None)
def get_backend(name):
    return face_match.BACKENDS[name]()


@lru_cache(maxsize=1)
def get_pose_detector():
    return pose.PoseDetector()


@lru_cache(maxsize=1)
def _handoff():
    vault = storage.get_vault()
    root = getattr(vault.store, "root", Path("data"))
    h = Handoff(vault, port=int(os.environ.get("FUNDPILOT_HANDOFF_PORT", "8765")), secret_path=root / ".handoff.key",
                page=phone_page(PHONE_PAGE))
    vault.purge_expired()
    return h                                                # n'écoute pas encore le réseau : seulement quand un lien est demandé


def get_handoff():
    with _lock:
        return _handoff()


# ---------------------------------------------------------------- fonctions partagées avec la page Streamlit
def decode(data):
    return cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)


def encode(img, quality=95):
    return cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, quality])[1].tobytes()


def warp(data, side, cropped):
    """Détecte, redresse et contrôle une photo de carte, sans passer par le disque."""
    return card_detect.process_image(decode(data), cropped, side)


def capture_side(side, source, on_view, timeout=90, stopped=lambda: False):
    """La caméra de l'ordinateur avec le cadre-guide, jusqu'à la capture de la carte. -> (carte ou None, erreur ou '')."""
    cap = live_capture.open_camera(source)
    if not cap.isOpened():
        return None, "Impossible d'ouvrir la caméra. Vérifiez l'indice, fermez les autres applications qui l'utilisent, ou utilisez l'onglet « Téléverser »."
    sc, t0, card = live_capture.SideCapturer(side), time.time(), None
    try:
        while time.time() - t0 < timeout and not stopped():
            ok, frame = cap.read()
            if not ok:
                break
            view, card, _ = sc.step(frame)
            h, w = view.shape[:2]
            on_view(cv2.resize(view, (800, int(800 * h / w))))
            if card is not None:
                break
    finally:
        cap.release()
    if card is None:
        return None, "Rien n'a été capturé. Remplissez le cadre, utilisez un fond uni et une bonne lumière, puis réessayez."
    return card, ""


def read_card(front, back, cropped, engine):
    """Deux photos -> (cartes redressées, rapports de qualité, lecture ou None, erreur ou '')."""
    cards, reports = {}, {}
    for side, data in (("front", front), ("back", back)):
        cards[side], _, reports[side] = warp(data, side, cropped)
    if any(c is None for c in cards.values()):
        return cards, reports, None, ""
    try:
        layout = ocr.load_layout()
        f = ocr.read_front(cards["front"], engine, layout)
        b = ocr.read_back(cards["back"], engine, layout)
        ocr.crosscheck_with_mrz([f, b])
    except Exception as e:                              # moteur absent, plantage du moteur...
        return cards, reports, None, f"Échec de l'OCR : {e}"
    return cards, reports, {"front": f, "back": b}, ""


def compare_face(card, selfie, backend_name):
    """-> (résultat {score, threshold, match, backend} ou None, erreur ou '')."""
    backend = get_backend(backend_name)
    id_out, sf_out = face_match.embed_id_card(backend, card), backend.embed(decode(selfie))
    if id_out is None:
        return None, "Aucun visage trouvé sur le portrait de la carte. Reprenez la photo du recto."
    if sf_out is None:
        return None, "Aucun visage trouvé dans le selfie."
    th_file = face_match.OUT_DIR / "threshold.json"
    info = json.loads(th_file.read_text()) if th_file.exists() else {}
    th = info.get("threshold", backend.default_threshold)
    score = float(id_out[0] @ sf_out[0])
    return {"score": round(score, 4), "threshold": round(th, 4), "match": bool(score >= th), "backend": backend.name}, ""


def check_pose(name, photo):
    """-> (pose correcte, lacet, tangage), ou None si aucun visage."""
    lm = get_pose_detector().landmarks(decode(photo))
    if lm is None:
        return None
    yaw, pitch = pose.head_angles(lm)
    return bool(pose.pose_ok(name, yaw, pitch)), yaw, pitch


def verified(ss):
    return bool((ss.get("face") or {}).get("match") and ss.get("liveness"))


def decision(ss):
    """Le résultat enregistrable (sans photo). Les valeurs restent en anglais : d'autres modules les lisent."""
    return {"timestamp": datetime.now().isoformat(timespec="seconds"), "verdict": "VERIFIED" if verified(ss) else "NOT VERIFIED",
            "data": ss["confirmed"], "face": ss["face"], "liveness": bool(ss.get("liveness")), "poses": ss.get("poses", [])}


def save_decision(record):
    out = Path("data/applications")
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"application_{datetime.now():%Y%m%d_%H%M%S}.json"
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


# ---------------------------------------------------------------- actions de l'API
def _pop(ss, *keys):
    for k in keys:
        ss.pop(k, None)


def _new_images(ss):
    """De nouvelles photos : l'ancienne lecture et l'ancienne vérification ne valent plus."""
    _pop(ss, "cards", "reports", "ocr", *RESULTS)
    ss["img_t"] = time.time()


def drop_images(ss):
    stop_live(ss)
    if ss.get("phone_link"):
        get_handoff().revoke(ss["sid"])
    _pop(ss, *IMAGES, "phone_link", "img_t")


def forget_private(ss):
    """La page a été rechargée : aucune photo ni lecture brute ne survit, en session comme dans le coffre. Le résultat déjà confirmé reste."""
    drop_images(ss)
    if ss.get("sid"):
        vault = get_handoff().vault
        if vault.received(ss["sid"]):
            vault.purge_session(ss["sid"], reason="refresh")


def end_verification(ss):
    """Appelé par l'écran dès que l'identité est vérifiée : les photos et la lecture brute ne servent plus, elles partent tout de suite. Le résultat reste."""
    try:
        forget_private(ss)
    except Exception as e:                                  # le stockage du téléphone (S3) ne répond pas : la durée maximale s'appliquera
        log.warning("photos du téléphone pas encore supprimées : %s", type(e).__name__)


def purge_images(ss, max_age_s=None):
    """Filet de sécurité : les images ne restent jamais plus longtemps que dans le coffre."""
    age = max_age_s or int(os.environ.get("FUNDPILOT_RETENTION_MIN", "30")) * 60
    if ss.get("img_t") and time.time() - ss["img_t"] > age:
        drop_images(ss)


def settings(ss):
    return ss.setdefault("id_settings", {"engine": ENGINES[0], "backend": next(iter(face_match.BACKENDS)), "cropped": False})


def set_settings(ss, data):
    s = settings(ss)
    if data.get("engine") in ENGINES:
        s["engine"] = data["engine"]
    if data.get("backend") in face_match.BACKENDS:
        s["backend"] = data["backend"]
    if isinstance(data.get("cropped"), bool):
        s["cropped"] = data["cropped"]


def _vault(ss):
    ss.setdefault("sid", storage.new_session_id())
    return get_handoff().vault


def consent(ss, agree):
    vault = _vault(ss)
    sid = ss["sid"]
    if agree:
        vault.record_consent(sid)
    elif vault.has_consent(sid):
        vault.withdraw(sid)
        drop_images(ss)


def forget(ss):
    """« Supprimer mes données maintenant » : photos, lecture, résultat, et un nouvel identifiant."""
    _vault(ss).withdraw(ss["sid"])
    drop_images(ss)
    _pop(ss, *RESULTS)
    ss["sid"] = storage.new_session_id()


def set_photo(ss, side, data):
    if side not in SIDE:
        raise ServiceError("Face inconnue.")
    data = clean_image(data)
    _new_images(ss)
    ss.setdefault("uploads", {})[side] = data


def clean_image(data):
    """La photo sans ses métadonnées (EXIF, position), ou une erreur claire : seule cette version est gardée, même en mémoire."""
    if not data or len(data) > MAX_IMAGE_BYTES:
        raise ServiceError(f"La photo est vide ou dépasse {MAX_IMAGE_BYTES // (1024 * 1024)} Mo.")
    try:
        return nettoyer(data)[0]
    except StoreError as e:
        raise ServiceError("Cette image est trop grande : 60 millions de pixels au plus." if "too large" in str(e)
                           else "Ce fichier n'est pas une image JPEG, PNG ou WebP lisible.") from None


def clear_photos(ss):
    drop_images(ss)
    _pop(ss, *RESULTS)


def _sources(ss):
    """Les deux photos à lire, et si elles sont déjà recadrées : caméra d'abord, puis téléphone, puis fichiers."""
    live, phone, up = ss.get("live") or {}, ss.get("phone") or {}, ss.get("uploads") or {}
    for src, cropped in ((live, True), (phone, False), (up, settings(ss)["cropped"])):
        if "front" in src and "back" in src:
            return src["front"], src["back"], cropped
    return None


# ---- caméra de l'ordinateur : un fil d'exécution, une capture à la fois
_camera = threading.Lock()


def start_live(ss, side, source="0"):
    if side not in SIDE:
        raise ServiceError("Face inconnue.")
    if not str(source).isdigit():
        raise ServiceError("Indiquez le numéro de la caméra (0 = webcam par défaut).")
    stop_live(ss)
    if not _camera.acquire(timeout=3):
        raise ServiceError("La caméra est déjà utilisée. Attendez la fin de la capture en cours.")
    job = ss["live_job"] = {"side": side, "running": True, "stop": False, "frame": None, "card": None, "error": ""}

    def run():
        try:
            card, job["error"] = capture_side(side, source, lambda v: job.update(frame=encode(v, 80)), stopped=lambda: job["stop"])
            if card is not None:
                job["card"] = encode(card)
        except Exception as e:
            job["error"] = f"La caméra s'est arrêtée ({type(e).__name__})."
        finally:
            job["running"] = False
            _camera.release()
    threading.Thread(target=run, daemon=True).start()


def stop_live(ss):
    job = ss.pop("live_job", None)
    if job:
        job["stop"] = True


def _collect_live(ss):
    """La capture terminée rejoint les photos de la session."""
    job = ss.get("live_job")
    if job and not job["running"] and job["card"]:
        ss.pop("live_job")
        _new_images(ss)
        ss.setdefault("live", {})[job["side"]] = job["card"]


# ---- téléphone
def phone_link(ss, host=None):
    h = get_handoff()
    vault = _vault(ss)
    if not vault.has_consent(ss["sid"]):
        raise ServiceError("Cochez d'abord la case de consentement : rien n'est envoyé sans elle.")
    if host:
        if host not in [ip for ip, _, _ in h.candidates()]:
            raise ServiceError("Adresse inconnue.")
        h.public_host = host
    _pop(ss, "phone")
    h.start()                                               # l'écoute sur le réseau local commence ici, et s'arrête avec le dernier lien
    ss["phone_link"] = h.create_link(ss["sid"])


def take_phone(ss):
    """Copie en mémoire les photos reçues et les supprime aussitôt du stockage."""
    vault, sid = _vault(ss), ss["sid"]
    got = vault.received(sid)
    if not {"front", "back"} <= set(got):
        raise ServiceError("Il manque encore une face de la carte.")
    try:
        photos = {slot: clean_image(vault.get_image_bytes(sid, slot)) for slot in got}      # par S3, elles n'ont pas été contrôlées à l'arrivée
    finally:
        vault.purge_session(sid, reason="processed")
    get_handoff().revoke(sid)                               # le lien a servi
    _new_images(ss)
    _pop(ss, "phone_link")
    ss["phone"] = photos


# ---- lecture, correction, visage, poses
def read(ss):
    src = _sources(ss)
    if not src:
        raise ServiceError("Il faut le recto et le verso de la carte.")
    cards, reports, result, err = read_card(*src, settings(ss)["engine"])
    _pop(ss, "ocr", *RESULTS)                           # une nouvelle carte se vérifie depuis le début
    ss["cards"], ss["reports"] = cards, reports
    if err:
        raise ServiceError(err)
    if result:
        ss["ocr"] = result


def unread(ss):
    """Les champs que la lecture locale n'a pas trouvés : la photo est à reprendre, ou le champ à saisir à la main."""
    if "ocr" not in ss:
        return []
    got = ocr.merge_sides(ss["ocr"]["front"], ss["ocr"]["back"])
    return [k for k, _ in FORM_ORDER if k not in got]


def confirm(ss, form):
    """`form["manual_ok"]` : la personne a comparé à sa carte les champs non lus qu'elle a saisis. Exigé dès qu'il y en a un."""
    if "ocr" not in ss and "confirmed" not in ss:
        raise ServiceError("Lisez d'abord la carte.")
    data = {k: str(form[k]).strip()[:300] for k, _ in FORM_ORDER if str(form.get(k) or "").strip()}
    if not data:
        raise ServiceError("Aucune donnée à confirmer.")
    by_hand = [label for k, label in FORM_ORDER if k in data and k in unread(ss)]
    if by_hand and form.get("manual_ok") is not True:
        raise ServiceError("Confirmez que vous avez comparé à votre carte les champs saisis à la main : " + ", ".join(by_hand) + ".")
    ss["confirmed"] = data


def set_face(ss, selfie=None):
    """`selfie` : octets, ou None pour prendre celui du téléphone."""
    selfie = selfie or (ss.get("phone") or {}).get("selfie")
    card = (ss.get("cards") or {}).get("front")
    if "confirmed" not in ss or card is None:
        raise ServiceError("Lisez la carte et confirmez les données d'abord.")
    selfie = clean_image(selfie)
    face, err = compare_face(card, selfie, settings(ss)["backend"])
    if err:
        raise ServiceError(err)
    ss["face"] = face
    if face["match"] and "poses" not in ss:
        new_poses(ss)


def new_poses(ss):
    ss["poses"], ss["pose_ok"] = pose.random_poses(2, random), {}
    ss.pop("liveness", None)


def set_pose(ss, i, photo):
    if not (ss.get("face") or {}).get("match") or i not in range(len(ss.get("poses") or [])):
        raise ServiceError("Comparez d'abord votre visage.")
    photo = clean_image(photo)
    got = check_pose(ss["poses"][i], photo)
    name = POSE[ss["poses"][i]]
    ss.setdefault("pose_ok", {})[i] = {"ok": False, "text": "Aucun visage trouvé."} if got is None else {
        "ok": got[0], "text": f"{name} : {'OK' if got[0] else 'mauvaise pose'} (lacet {got[1]:+.2f}, tangage {got[2]:+.2f})"}
    if len(ss["pose_ok"]) == len(ss["poses"]):
        ss["liveness"] = all(p["ok"] for p in ss["pose_ok"].values())


# ---------------------------------------------------------------- vue
def _fields(ss):
    if "ocr" not in ss:
        return None
    merged, out = ocr.merge_sides(ss["ocr"]["front"], ss["ocr"]["back"]), []
    for key, label in FORM_ORDER:
        f = merged.get(key)
        if f is None:
            out.append({"key": key, "label": f"{label} (non lu)", "value": "", "read": False, "sure": True, "note": ""})
            continue
        sure = bool(f["conf"] >= LOW_CONF and not f.get("flags"))
        note = f"source {f['source']}, confiance {f['conf']:.0%}" + ("" if sure else "  -  VÉRIFIEZ CE CHAMP")
        if f.get("flags"):
            note += "  |  " + "; ".join(f["flags"])
        out.append({"key": key, "label": label + ("" if sure else " (!)"), "value": str(f["value"]), "read": True, "sure": sure, "note": note})
    saved = ss.get("confirmed")
    return [{**f, "value": saved.get(f["key"], "")} for f in out] if saved else out


def _qr(url):
    png = qr_png(url)
    return "data:image/png;base64," + base64.b64encode(png).decode() if png else None


def _phone_view(ss, handoff):
    vault, sid = handoff.vault, ss["sid"]
    if ss.get("phone_link") and set(SLOT) <= set(vault.received(sid)):
        take_phone(ss)                                   # les trois photos sont là : on continue tout seul
    got, link = vault.received(sid), ss.get("phone_link")
    ping = f"{handoff.base_url()}/ping"
    return {"built": get_handoff().page is not NOT_BUILT, "taken": bool(ss.get("phone")), "hosts": [{"ip": ip, "label": f"{ip}  ({n})" if n else ip} for ip, n, _ in handoff.candidates()],
            "host": handoff.public_host, "link": link, "qr": _qr(link) if link else None, "received": [SLOT[g] for g in got],
            "card_ready": {"front", "back"} <= set(got), "ping": ping, "ping_qr": _qr(ping), "firewall": net.firewall_command(handoff.port)}


def view(ss):
    vault, s = _vault(ss), settings(ss)
    handoff, sid = get_handoff(), ss["sid"]
    _collect_live(ss)
    phone = _phone_view(ss, handoff)
    job, live, up = ss.get("live_job"), ss.get("live") or {}, ss.get("uploads") or {}
    cards = None
    if "cards" in ss:
        cards = [{"side": k, "label": SIDE[k], "found": ss["cards"][k] is not None, "ok": bool(ss["reports"][k].get("ok")),
                  "problems": [str(p) for p in ss["reports"][k].get("problems", [])]} for k in SIDE]
    mrz = ((ss.get("ocr") or {}).get("back") or {}).get("mrz")
    poses = [{"name": POSE[p], "result": (ss.get("pose_ok") or {}).get(i)} for i, p in enumerate(ss.get("poses") or [])]
    can_decide = "confirmed" in ss and "face" in ss
    return {"route": (ss.get("goal_route") or {}).get("name"), "consent_text": vault.consent_text(), "consent": vault.has_consent(sid),
            "encrypted": bool(getattr(vault.store, "encrypted", False)),
            "store": "mémoire du serveur" if type(vault.store).__name__ == "MemoryStore" else type(vault.store).__name__, "minutes": vault.max_age_s // 60, "settings": s, "engines": ENGINES, "backends": list(face_match.BACKENDS),
            "live": {"captured": [k for k in SIDE if k in live], "running": bool(job and job["running"]), "side": job["side"] if job else None,
                     "error": job["error"] if job and not job["running"] else ""},
            "uploaded": [k for k in SIDE if k in up], "phone": phone, "ready": _sources(ss) is not None, "cards": cards,
            "flags": [str(f) for r in (ss.get("ocr") or {}).values() for f in r["flags"]],
            "mrz": None if not mrz else {"ok": bool(mrz["checks"]["all"]), "failed": [k for k, v in mrz["checks"].items() if not v and k != "all"]},
            "fields": _fields(ss), "confirmed": "confirmed" in ss, "can_compare": "confirmed" in ss and (ss.get("cards") or {}).get("front") is not None,
            "phone_selfie": "selfie" in (ss.get("phone") or {}), "face": ss.get("face"), "poses": poses, "verified": can_decide and verified(ss),
            "decision": decision(ss) if can_decide else None}


def image(ss, kind, side):
    """La carte redressée (kind = card) ou la photo reçue (kind = live), en JPEG."""
    if kind == "card":
        img = (ss.get("cards") or {}).get(side)
        return None if img is None else encode(img, 88)
    return (ss.get("live") or {}).get(side)
