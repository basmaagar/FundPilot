"""Ce qui est fait à toute image reçue, avant de la garder où que ce soit (mémoire, dossier, S3) : le type vient du contenu, jamais du nom ni de
l'en-tête du navigateur ; la taille en pixels est lue avant de décoder ; les métadonnées (EXIF, position GPS, XMP, commentaires, vignette) et tout
ce qui suit la fin de l'image sont retirés, sans toucher aux pixels. Seule exception : une photo que l'EXIF dit tournée est redressée puis
réencodée, car sans lui elle resterait couchée."""
import re
import struct

import cv2
import numpy as np

from .base import MAX_IMAGE_BYTES, StoreError, image_type

MAX_PIXELS, MAX_COTE = 60_000_000, 16_000
_MARQUEUR = re.compile(rb"\xff[^\x00\xd0-\xd7\xff]")       # dans les données JPEG, FF 00 et FF D0-D7 ne sont pas des marqueurs
_PNG_GARDES = {b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS", b"gAMA", b"cHRM", b"sRGB", b"iCCP", b"sBIT", b"bKGD", b"pHYs"}
_SUFFIXE = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}
_TOURNER = {2: lambda i: cv2.flip(i, 1), 3: lambda i: cv2.rotate(i, cv2.ROTATE_180), 4: lambda i: cv2.flip(i, 0), 5: cv2.transpose,
            6: lambda i: cv2.rotate(i, cv2.ROTATE_90_CLOCKWISE), 7: lambda i: cv2.flip(cv2.transpose(i), -1),
            8: lambda i: cv2.rotate(i, cv2.ROTATE_90_COUNTERCLOCKWISE)}


def _orientation(exif):
    """La valeur (1 à 8) de l'orientation dans un bloc EXIF ; 1 si elle manque ou si le bloc est abîmé."""
    try:
        exif = exif[6:] if exif[:6] == b"Exif\0\0" else exif
        o = {b"II": "<", b"MM": ">"}[exif[:2]]
        debut = struct.unpack_from(o + "I", exif, 4)[0]
        for k in range(min(struct.unpack_from(o + "H", exif, debut)[0], 200)):
            tag, _, _, v = struct.unpack_from(o + "HHIH", exif, debut + 2 + 12 * k)
            if tag == 0x0112:
                return v if 1 <= v <= 8 else 1
    except (KeyError, struct.error):
        pass
    return 1


def _jpeg(d):
    out, i, taille, sens = [b"\xff\xd8"], 2, None, 1
    while True:
        while d[i:i + 2] == b"\xff\xff":
            i += 1
        if d[i] != 0xFF:
            raise ValueError
        m = d[i + 1]
        if m == 0xD9:
            return b"".join(out) + b"\xff\xd9", taille, sens            # rien de ce qui suit la fin n'est gardé
        n = struct.unpack_from(">H", d, i + 2)[0] + 2
        seg = d[i:i + n]
        if n < 4 or len(seg) != n:
            raise ValueError
        if 0xC0 <= m <= 0xCF and m not in (0xC4, 0xC8, 0xCC):
            h, w = struct.unpack_from(">HH", seg, 5)
            taille = (w, h)
        if m == 0xE1 and seg[4:10] == b"Exif\0\0":
            sens = _orientation(seg[4:])
        if m == 0xE0 and seg[4:9] == b"JFIF\0":
            out.append(seg if n == 18 else b"\xff\xe0\x00\x10" + seg[4:16] + b"\0\0")       # sans la vignette
        elif m == 0xEE and seg[4:9] == b"Adobe" or m == 0xE2 and seg[4:16] == b"ICC_PROFILE\0" or not (0xE0 <= m <= 0xEF or m == 0xFE):
            out.append(seg)
        i += n
        if m == 0xDA:
            suite = _MARQUEUR.search(d, i)
            if not suite:
                raise ValueError
            out.append(d[i:suite.start()])
            i = suite.start()


def _png(d):
    out, i, taille, sens = [d[:8]], 8, None, 1
    while True:
        n, nom = struct.unpack_from(">I4s", d, i)
        bloc = d[i:i + n + 12]
        if len(bloc) != n + 12:
            raise ValueError
        if nom == b"IHDR":
            taille = struct.unpack_from(">II", bloc, 8)
        if nom == b"eXIf":
            sens = _orientation(bloc[8:-4])
        if nom in _PNG_GARDES:
            out.append(bloc)
        if nom == b"IEND":
            return b"".join(out), taille, sens
        i += n + 12


def _webp(d):
    out, i, taille, sens = [], 12, None, 1
    fin = min(len(d), 8 + struct.unpack_from("<I", d, 4)[0])
    while i + 8 <= fin:
        nom, n = struct.unpack_from("<4sI", d, i)
        bloc = d[i:i + 8 + n + n % 2]
        corps = bloc[8:8 + n]
        if len(corps) != n:
            raise ValueError
        if nom == b"VP8X":
            taille = (1 + int.from_bytes(corps[4:7], "little"), 1 + int.from_bytes(corps[7:10], "little"))
            bloc = bloc[:8] + bytes([corps[0] & ~0x0C]) + bloc[9:]           # ni EXIF ni XMP annoncés
        elif nom == b"VP8 " and corps[3:6] == b"\x9d\x01\x2a":
            taille = taille or tuple(x & 0x3FFF for x in struct.unpack_from("<HH", corps, 6))
        elif nom == b"VP8L" and corps[:1] == b"\x2f":
            v = struct.unpack_from("<I", corps, 1)[0]
            taille = taille or ((v & 0x3FFF) + 1, (v >> 14 & 0x3FFF) + 1)
        elif nom == b"EXIF":
            sens = _orientation(corps)
        if nom in (b"VP8X", b"VP8 ", b"VP8L", b"ALPH", b"ICCP"):
            out.append(bloc)
        i += 8 + n + n % 2
    corps = b"WEBP" + b"".join(out)
    return b"RIFF" + struct.pack("<I", len(corps)) + corps, taille, sens


def nettoyer(data, max_bytes=MAX_IMAGE_BYTES):
    """-> (image sans métadonnées, type MIME). StoreError si ce n'est pas une vraie image JPEG, PNG ou WebP, entière et de taille raisonnable."""
    if not data or len(data) > max_bytes:
        raise StoreError("empty or too large")
    mime = image_type(data)
    if mime is None:
        raise StoreError("not an image")
    try:
        propre, taille, sens = {"image/jpeg": _jpeg, "image/png": _png, "image/webp": _webp}[mime](bytes(data))
    except (ValueError, IndexError, struct.error):
        raise StoreError("not an image") from None
    if not taille or min(taille) < 1:
        raise StoreError("not an image")
    if taille[0] * taille[1] > MAX_PIXELS or max(taille) > MAX_COTE:         # avant de décoder : quelques Ko peuvent annoncer des milliards de pixels
        raise StoreError("too large (pixels)")
    img = cv2.imdecode(np.frombuffer(propre, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise StoreError("not an image")
    if sens != 1:
        ok, buf = cv2.imencode(_SUFFIXE[mime], _TOURNER[sens](img), [cv2.IMWRITE_JPEG_QUALITY, 95] if mime == "image/jpeg" else [])
        if not ok:
            raise StoreError("not an image")
        propre = buf.tobytes()
    if len(propre) > max_bytes:
        raise StoreError("empty or too large")
    return propre, mime
