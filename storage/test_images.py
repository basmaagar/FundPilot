"""Fichiers piégés : faux type, image géante, EXIF avec position GPS, données cachées après l'image, photo tournée, fichiers coupés.
Lancer :  python -m unittest storage.test_images"""
import random
import struct
import tempfile
import time
import unittest
import zlib
from pathlib import Path

import cv2
import numpy as np

from storage.base import StoreError, session_key
from storage.images import nettoyer
from storage.local import LocalStore
from storage.memory import MemoryStore
from storage.vault import Vault, new_session_id

GPS = b"GPSLatitude 33.5731 N GPSLongitude 7.5898 W"


def image(w=64, h=40):
    """Quart haut gauche rouge, le reste gris : on voit si l'image a tourné."""
    i = np.full((h, w, 3), 128, np.uint8)
    i[:h // 2, :w // 2] = (0, 0, 255)
    return i


def coder(ext, img=None):
    return cv2.imencode(ext, image() if img is None else img, [cv2.IMWRITE_WEBP_QUALITY, 101] if ext == ".webp" else [])[1].tobytes()


def exif(sens=1, ordre="<"):
    """Un vrai bloc EXIF : orientation, sous-bloc GPS et sa position."""
    tete = (b"II" if ordre == "<" else b"MM") + struct.pack(ordre + "HI", 42, 8)
    ifd = struct.pack(ordre + "H", 2) + struct.pack(ordre + "HHIHH", 0x0112, 3, 1, sens, 0) + struct.pack(ordre + "HHII", 0x8825, 4, 1, 38) + struct.pack(ordre + "I", 0)
    return b"Exif\0\0" + tete + ifd + GPS


def jpeg_exif(sens=1, ordre="<", base=None):
    d = base or coder(".jpg")
    seg = lambda m, corps: b"\xff" + bytes([m]) + struct.pack(">H", len(corps) + 2) + corps
    return d[:2] + seg(0xE1, exif(sens, ordre)) + seg(0xE1, b"http://ns.adobe.com/xap/1.0/\0<x>" + GPS + b"</x>") + seg(0xED, b"Photoshop" + GPS) + seg(0xFE, GPS) + d[2:]


def bloc_png(nom, corps):
    return struct.pack(">I", len(corps)) + nom + corps + struct.pack(">I", zlib.crc32(nom + corps))


def png_exif(sens=1):
    d = coder(".png")
    return d[:33] + bloc_png(b"eXIf", exif(sens)[6:]) + bloc_png(b"tEXt", b"Comment\0" + GPS) + d[33:]


def webp_exif():
    d = coder(".webp")
    morceaux = b"VP8X" + struct.pack("<I", 10) + bytes([0x0C, 0, 0, 0]) + (63).to_bytes(3, "little") + (39).to_bytes(3, "little") + d[12:]
    corps = exif()[6:]
    morceaux += b"EXIF" + struct.pack("<I", len(corps)) + corps + b"\0" * (len(corps) % 2) + b"XMP " + struct.pack("<I", len(GPS)) + GPS + b"\0" * (len(GPS) % 2)
    return b"RIFF" + struct.pack("<I", len(morceaux) + 4) + b"WEBP" + morceaux


def lire(d):
    return cv2.imdecode(np.frombuffer(d, np.uint8), cv2.IMREAD_COLOR)


class TestMetadonnees(unittest.TestCase):
    def test_exif_gps_xmp_et_commentaires_retires_sans_toucher_aux_pixels(self):
        for nom, piege, propre in (("jpeg", jpeg_exif(), coder(".jpg")), ("jpeg MM", jpeg_exif(ordre=">"), coder(".jpg")), ("png", png_exif(), coder(".png")), ("webp", webp_exif(), coder(".webp"))):
            with self.subTest(nom):
                self.assertIn(GPS, piege)
                self.assertIsNotNone(lire(piege))
                d, mime = nettoyer(piege)
                self.assertEqual(mime, "image/" + nom.split()[0])
                for trace in (b"GPS", b"Exif", b"EXIF", b"eXIf", b"XMP", b"xap", b"Photoshop"):
                    self.assertNotIn(trace, d)
                self.assertTrue(np.array_equal(lire(d), lire(propre)))

    def test_une_image_propre_reste_identique(self):
        for ext in (".jpg", ".png", ".webp"):
            self.assertEqual(nettoyer(coder(ext))[0], coder(ext), ext)
        progressif = cv2.imencode(".jpg", image(), [cv2.IMWRITE_JPEG_PROGRESSIVE, 1, cv2.IMWRITE_JPEG_RST_INTERVAL, 2])[1].tobytes()
        self.assertEqual(nettoyer(progressif)[0], progressif)

    def test_une_photo_couchee_est_redressee(self):
        for sens in range(1, 9):
            for piege in (jpeg_exif(sens), png_exif(sens)):
                d, _ = nettoyer(piege)
                self.assertNotIn(b"GPS", d)
                attendu = lire(jpeg_exif(sens))                       # OpenCV applique lui-même l'orientation d'un JPEG
                got = lire(d)
                self.assertEqual(got.shape, attendu.shape, sens)
                self.assertLess(np.abs(got.astype(int) - attendu.astype(int)).mean(), 6, sens)

    def test_la_vignette_et_ce_qui_suit_l_image_disparaissent(self):
        d = coder(".jpg")
        seconde = jpeg_exif()                                          # une seconde photo collée après la première (format MPO)
        self.assertEqual(nettoyer(d + seconde)[0], d)
        self.assertEqual(nettoyer(coder(".png") + b"PK\x03\x04cache")[0], coder(".png"))
        jfif = b"\xff\xe0" + struct.pack(">H", 16 + 12) + d[6:18] + bytes([2, 2]) + b"V" * 12
        self.assertEqual(nettoyer(d[:2] + jfif + d[20:])[0], d)


class TestPieges(unittest.TestCase):
    def refuse(self, d, mot="not an image"):
        with self.assertRaisesRegex(StoreError, mot):
            nettoyer(d)

    def test_faux_types(self):
        for d in (b"%PDF-1.4", b"MZ\x90\0" * 50, b"<svg onload=alert(1)>", b"GIF89a" + b"\0" * 50, b"BM" + b"\0" * 60, b"\0\0\0\x18ftypheic" + b"\0" * 50, b"II*\0" + b"\0" * 50,
                  b"\xff\xd8\xff<script>alert(1)</script>", b"\x89PNG\r\n\x1a\nPK\x03\x04", b"RIFF\0\0\0\0WEBP" + b"\0" * 40):
            self.refuse(d)
        self.refuse(b"", "empty")
        self.refuse(b"\xff\xd8\xff" + bytes(9 * 1024 * 1024), "too large")

    def test_image_geante_refusee_avant_de_decoder(self):
        ihdr = lambda w, h: b"\x89PNG\r\n\x1a\n" + bloc_png(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + bloc_png(b"IDAT", zlib.compress(b"\0" * 100_000)) + bloc_png(b"IEND", b"")
        d = coder(".jpg")
        i = d.index(b"\xff\xc0")
        geant = d[:i + 5] + struct.pack(">HH", 60000, 60000) + d[i + 9:]
        t = time.time()
        for piege in (ihdr(50_000, 50_000), ihdr(2 ** 31 - 1, 2 ** 31 - 1), ihdr(17_000, 10), geant):
            self.assertLess(len(piege), 5000)
            self.refuse(piege, "pixels")
        self.assertLess(time.time() - t, 1)

    def test_fichiers_coupes_ou_abimes_jamais_une_autre_erreur(self):
        hasard = random.Random(7)
        for base in (jpeg_exif(6), png_exif(3), webp_exif()):
            for n in range(0, len(base) - 1, max(1, len(base) // 150)):
                try:
                    nettoyer(base[:n])
                except StoreError:
                    pass
            for _ in range(200):
                d = bytearray(base)
                for _ in range(4):
                    d[hasard.randrange(12, len(d))] = hasard.randrange(256)
                try:
                    nettoyer(bytes(d))
                except StoreError:
                    pass

    def test_ni_la_memoire_ni_le_dossier_ne_gardent_la_position(self):
        with tempfile.TemporaryDirectory() as t:
            for store in (MemoryStore(), LocalStore(t + "/v", encrypt=False)):
                v, sid = Vault(store, 1800, Path(t) / "audit.jsonl"), new_session_id()
                v.record_consent(sid)
                v.put_image(sid, "front", jpeg_exif())
                store.accept_upload(store.presigned_upload(session_key(sid, "back"))["url"].rsplit("/", 1)[1], jpeg_exif(8))
                for face in ("front", "back"):
                    self.assertNotIn(b"GPS", v.get_image_bytes(sid, face))
                self.assertEqual(v.get_image(sid, "back").shape[:2], (64, 40))
                with self.assertRaises(StoreError):
                    v.put_image(sid, "front", b"\xff\xd8\xff faux")
            self.assertFalse([p for p in Path(t).rglob("*") if p.is_file() and GPS in p.read_bytes()])


if __name__ == "__main__":
    unittest.main()
