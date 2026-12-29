"""Fichiers piégés envoyés par les vraies routes : ce qui est gardé en session est propre, le reste est refusé.
Lancer :  python -m unittest api.test_envois"""
import io
import unittest
import zipfile

from api.test_api import Base, T

from dossier import pieces
from services import dossier, identity
from storage.test_images import GPS, coder, jpeg_exif, lire, png_exif

NOMS = {"../x.pdf": "x.pdf", "..\\..\\Windows\\x.pdf": "x.pdf", "/etc/passwd.pdf": "passwd.pdf", "C:\\Users\\moi\\cin.pdf": "cin.pdf", "a\0b\r\nc.pdf": "abc.pdf",
        "facture\u202efdp.exe.pdf": "facturefdp.exe.pdf", "<b>x</b>.pdf": "b.pdf", ".pdf": "fichier.pdf", "x" * 400 + ".pdf": "x" * 76 + ".pdf", "relevé d'août.pdf": "relevé d'août.pdf"}


class TestEnvois(Base):
    def piece(self, nom, data, piece="cin_copy"):
        return self.c.post(f"/api/dossier/intelaka/pieces/{piece}", files={"file": (nom, data)})

    def tenue(self):
        return self.session().ss["pieces"]["intelaka"].get("cin_copy")

    def test_photo_de_la_carte(self):
        up = lambda nom, d, mime="image/jpeg": self.c.post("/api/identity/photo/front", files={"file": (nom, d, mime)})
        self.ok(up("../../x.jpg", jpeg_exif(6)))
        gardee = self.session().ss["uploads"]["front"]
        self.assertNotIn(b"GPS", gardee)
        self.assertEqual(lire(gardee).shape[:2], (64, 40))                 # redressée
        self.assertNotIn("x.jpg", str(list(self.session().ss)))            # le nom envoyé n'est gardé nulle part
        for faux in (T.PDF, b"MZ" + b"\0" * 99, b"\xff\xd8\xff" + b"\0" * 99, b"GIF89a" + b"\0" * 99, b""):
            self.assertEqual(up("cin.jpg", faux).status_code, 400)
        self.assertEqual(self.session().ss["uploads"]["front"], gardee)
        self.assertEqual(up("cin.jpg", b"\xff\xd8\xff" + b"\0" * (9 * 1024 * 1024)).status_code, 400)

    def test_visage_et_poses_passent_par_le_meme_controle(self):
        from unittest import mock
        vus = []
        self.c.get("/api/session")
        self.session().ss.update(confirmed={"last_name": "X"}, cards={k: lire(coder(".jpg")) for k in ("front", "back")}, reports={k: {"ok": True} for k in ("front", "back")})
        up = lambda url: self.c.post(url, files={"file": ("p.jpg", jpeg_exif())})
        with mock.patch.object(identity, "compare_face", side_effect=lambda c, s, b: (vus.append(s), ({"match": True, "score": .6, "threshold": .3, "backend": "t"}, ""))[1]), \
                mock.patch.object(identity, "check_pose", side_effect=lambda n, p: (vus.append(p), (True, .3, 0.))[1]):
            self.ok(up("/api/identity/face/check"))
            self.ok(up("/api/identity/pose/0"))
        self.assertEqual([b"GPS" in d for d in vus], [False, False])

    def test_piece_jointe(self):
        self.ready()
        for nom, attendu in NOMS.items():
            self.assertEqual(pieces.clean_name(nom), attendu)
        self.ok(self.piece("../../../x.pdf", T.PDF))
        self.assertEqual(self.tenue()[0], "x.pdf")
        for nom, faux in (("cin.jpg", T.PDF), ("cin.jpg", b"\xff\xd8\xff" + b"\0" * 99), ("cin.png", b"\x89PNG\r\n\x1a\n----"), ("cin.pdf", coder(".jpg")), ("cin.pdf.exe", T.PDF), ("cin.svg", b"<svg/>"),
                          ("cin", T.PDF), ("cin.jpg", b"")):
            self.assertEqual(self.piece(nom, faux).status_code, 400, nom)
        self.assertEqual(self.tenue()[0], "x.pdf")                          # la pièce valable n'a pas bougé
        self.ok(self.piece("..\\CIN recto.JPG", jpeg_exif(3)))
        nom, data = self.tenue()
        self.assertEqual((nom, b"GPS" in data), ("CIN recto.JPG", False))
        self.ok(self.piece("cin.png", png_exif()))
        self.assertNotIn(b"GPS", self.tenue()[1])

    def test_le_pack_ne_contient_ni_chemin_ni_position(self):
        self.ready()
        self.ok(self.piece("../../cin.jpg", jpeg_exif()))
        pack = dossier.pack_files({"files": {}}, [{"id": "cin_copy", "label": "Copie de la CIN"}], {"cin_copy": self.tenue()})
        self.assertEqual(list(pack), ["pieces/P01_Copie_de_la_CIN.jpg"])
        self.assertNotIn(GPS, *pack.values())

    def test_business_plan(self):
        self.ready()
        up = lambda nom, d: self.c.post("/api/dossier/intelaka/plan", files={"file": (nom, d)})
        zip_ = io.BytesIO()
        with zipfile.ZipFile(zip_, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("word/document.xml", b"<a>" + b"0" * (31 * 1024 * 1024))
        for nom, d in (("plan.txt", b"MZ\0\0\0"), ("plan.txt", T.PDF), ("plan.pdf", b"PK\x03\x04"), ("plan.docx", b"PK\x03\x04"), ("plan.exe", b"x"), ("plan.docx", zip_.getvalue())):
            self.assertEqual(up(nom, d).status_code, 400, nom)
        self.assertIn("message", self.ok(up("../../plan.txt", "Ville : Rabat".encode())))


if __name__ == "__main__":
    unittest.main()
