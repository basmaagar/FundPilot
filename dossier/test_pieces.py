"""Supporting documents: which ones a programme asks for, what is accepted, what is missing, numbering, and the specimens (demo only)."""
import io
import unittest
import zipfile

from dossier import agent as A, pieces as P, sample as S, specimens as SP, templates as T
from kb import eligibility as elig

KB = {p["id"]: p for p in elig.load_kb()["programs"]}
OLD = dict(S.SAMPLE_PROFILE, company_age_years=2)         # an established company: more pieces, some marked required
PDF = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n"
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20
JPG = b"\xff\xd8\xff\xe0" + b"0" * 20


class Needed(unittest.TestCase):
    def test_only_what_the_applicant_brings(self):
        for pid, prog in KB.items():
            for p in P.needed(prog, S.SAMPLE_PROFILE):
                self.assertNotIn(p["id"], T.FILENAMES, (pid, p["id"]))          # what FundPilot writes is not a piece to upload
                self.assertTrue(p["label"])

    def test_identity_copy_is_listed_for_every_programme(self):
        self.assertTrue(all("cin_copy" in {p["id"] for p in P.needed(prog, S.SAMPLE_PROFILE)} for prog in KB.values()))


class Check(unittest.TestCase):
    def test_accepts_the_three_formats_by_content(self):
        for name, data, ext in (("a.pdf", PDF, "pdf"), ("b.PNG", PNG, "png"), ("c.jpeg", JPG, "jpg"), ("d.jpg", JPG, "jpg")):
            self.assertEqual(P.check(name, data), (True, "", ext), name)

    def test_refuses_wrong_format_content_empty_and_big(self):
        self.assertFalse(P.check("a.exe", PDF)[0])
        self.assertFalse(P.check("a.pdf", PNG)[0])            # a PNG renamed .pdf
        self.assertFalse(P.check("a.pdf", b"")[0])
        self.assertFalse(P.check("a.pdf", PDF + b"0" * P.MAX_BYTES)[0])
        self.assertFalse(P.check("noextension", PDF)[0])


class Status(unittest.TestCase):
    def setUp(self):
        self.needs = P.needed(KB["intelaka"], OLD)

    def test_nothing_provided(self):
        s = P.status(self.needs, {})
        self.assertEqual((s["provided"], s["ratio"]), (0, 0.0))
        self.assertEqual(s["total"], len(self.needs))
        self.assertTrue(s["missing_required"])

    def test_adding_a_piece_moves_the_counters(self):
        s0 = P.status(self.needs, {})
        got = {"tax_compliance_certificate": ("att.pdf", PDF)}
        s1 = P.status(self.needs, got)
        self.assertEqual(s1["provided"], 1)
        self.assertGreater(s1["ratio"], s0["ratio"])
        self.assertEqual(len(s1["missing_required"]), len(s0["missing_required"]) - 1)

    def test_numbering_follows_the_programme_order_and_is_ascii(self):
        got = {"tax_compliance_certificate": ("é.pdf", PDF), "cin_copy": ("cin.png", PNG)}
        nm = P.numbered(self.needs, got)
        import re
        self.assertTrue(re.match(r"P\d\d_.+\.png$", nm["cin_copy"][0]), nm["cin_copy"][0])
        self.assertEqual(P.slug("Copie de la CIN (dirigeant, associés, porteur de projet)"), "Copie_de_la_CIN_dirigeant_associes")      # jamais un mot coupé
        self.assertEqual((P.slug("a" * 50), P.slug("Bail 2026"), P.slug("«»")), ("a" * 40, "Bail_2026", "piece"))
        order = [int(n[1:3]) for n, _ in nm.values()]
        self.assertEqual(order, sorted(order))
        self.assertTrue(all(n.isascii() for n, _ in nm.values()))
        self.assertEqual(len({n for n, _ in nm.values()}), 2)

    def test_annex_list(self):
        ann = P.for_documents(self.needs, {"cin_copy": ("c.pdf", PDF)})
        self.assertEqual(len(ann), len(self.needs))
        self.assertTrue(next(a for a in ann if a["label"].startswith("Copie de la CIN"))["provided"])


class InTheDocuments(unittest.TestCase):
    def build(self, held):
        needs = P.needed(KB["intelaka"], OLD)
        rec = dict(S.SAMPLE_RECORD)
        rec.update(A.derive_from_profile(rec, OLD))
        return A.build_all(A.Dossier(["financing_plan"], rec), KB["intelaka"], S.SAMPLE_IDENTITY, OLD, None, pieces=P.for_documents(needs, held))

    def text(self, out, name):
        with zipfile.ZipFile(io.BytesIO(out["files"][name])) as z:
            return z.read("word/document.xml").decode("utf-8")

    def test_missing_pieces_never_block_and_are_listed(self):
        out = self.build({})
        x = self.text(out, "Plan_de_financement.docx")
        self.assertIn("Index des pièces jointes", x)
        self.assertIn("à fournir", x)
        self.assertEqual(out["report"]["ready_count"], out["report"]["total"])            # the documents are complete anyway
        self.assertFalse(out["report"]["blocking"])
        self.assertTrue(any("Pièces obligatoires" in t for _, t in out["report"]["findings"]))

    def test_a_provided_piece_shows_its_file_name(self):
        out = self.build({"cin_copy": ("c.pdf", PDF)})
        import re
        self.assertTrue(re.search(r"P\d\d_Copie_de_la_CIN", self.text(out, "Plan_de_financement.docx")))
        self.assertIn(">jointe<", self.text(out, "Plan_de_financement.docx"))


class Specimens(unittest.TestCase):
    def setUp(self):
        self.needs = P.needed(KB["intelaka"], OLD)
        self.sp = SP.make(self.needs, S.SAMPLE_RECORD, S.SAMPLE_IDENTITY["data"])

    def test_never_an_identity_document(self):
        self.assertNotIn("cin_copy", self.sp)

    def test_every_other_piece_gets_a_valid_pdf_that_says_it_is_a_specimen(self):
        self.assertTrue(self.sp)
        for pid, (name, data) in self.sp.items():
            self.assertEqual(P.check(name, data)[0], True, pid)
            self.assertTrue(name.startswith("SPECIMEN_"))
            self.assertIn(b"SP\xc9CIMEN - D\xc9MONSTRATION", data)        # watermark, cp1252
            self.assertIn(b"SANS AUCUNE VALEUR", data)

    def test_no_real_organisation_is_named(self):
        for _, (_, data) in self.sp.items():
            low = data.decode("latin-1").lower()
            for word in ("tamwilcom", "attijariwafa", "cih", "bmce", "royaume du maroc", "cnss", "dgi", "anapec"):
                self.assertNotIn(word, low)

    def test_titles_never_carry_a_real_name_for_any_programme(self):
        for prog in KB.values():
            for p in P.needed(prog, OLD):
                t = SP.title_for(p["id"], p["label"]).lower()
                for word in SP.REAL_NAMES:
                    self.assertNotIn(word, t, (prog["id"], p["id"], t))


if __name__ == "__main__":
    unittest.main()
