"""Speed and completeness of the drafting: one model call for all sections, refused ones redone in parallel, cache, suggestions, balance."""
import json
import unittest

from dossier import test_env  # noqa: F401 - never the real audit log of data/

from dossier import agent as A, finance, prose, sample as S, templates as T
from kb import eligibility as elig

PROG = next(p for p in elig.load_kb()["programs"] if p["id"] == "intelaka")


def context(rec):
    formal, _, _ = A.formalmod.make_formal(rec, None)
    return T.make_context(rec, PROG, S.SAMPLE_IDENTITY, S.SAMPLE_PROFILE, formal_texts=formal)


class Model:
    """Counts calls; answers sections with the deterministic text (valid), except the ones in `bad`."""
    available = True

    def __init__(self, ctx, bad=(), many_fails=False):
        self.ctx, self.bad, self.many_fails, self.calls = ctx, set(bad), many_fails, []
        self.good = {k: prose.fallback(k, ctx["record"], ctx) for k in prose.SECTIONS}

    def extract(self, prompt, system=""):
        return {}

    def extract_many(self, prompt, system=""):
        self.calls.append("many")
        if self.many_fails or "SECTIONS:" not in prompt:
            return None
        spec = json.loads(prompt.split("SECTIONS: ", 1)[1])
        return {k: ("trop court" if k in self.bad else self.good[k]) for k in spec}

    def write(self, prompt, system=""):
        self.calls.append("write")
        for k in self.bad:
            if prose.SECTIONS[k]["title"] in prompt:
                return self.good[k]
        return None


class Drafting(unittest.TestCase):
    def setUp(self):
        A._CACHE.clear()
        self.rec = dict(S.SAMPLE_RECORD)
        self.ctx = context(self.rec)
        self.secs = A.DOC_SECTIONS["business_plan"]

    def test_all_sections_come_from_one_call(self):
        m = Model(self.ctx)
        out = A.draft_many(self.secs, self.ctx, m)
        self.assertEqual(m.calls, ["many"])
        self.assertTrue(all(origin == "model" for _, origin in out.values()))

    def test_only_refused_sections_are_written_again(self):
        m = Model(self.ctx, bad=("marche", "risques"))
        out = A.draft_many(self.secs, self.ctx, m)
        self.assertEqual(sorted(m.calls), ["many", "write", "write"])
        self.assertEqual(out["marche"][1], "model")                       # the second try was accepted
        self.assertEqual(out["resume"][1], "model")

    def test_when_the_batch_fails_each_section_still_gets_its_own_try(self):
        m = Model(self.ctx, many_fails=True)
        out = A.draft_many(self.secs, self.ctx, m)
        self.assertEqual(m.calls.count("write"), len(self.secs))
        self.assertTrue(all(isinstance(t, str) and t for t, _ in out.values()))   # nothing is lost

    def test_same_facts_are_not_written_twice(self):
        m = Model(self.ctx)
        A.draft_many(self.secs, self.ctx, m)
        again = Model(self.ctx)
        out = A.draft_many(self.secs, self.ctx, again)
        self.assertEqual(again.calls, [])
        self.assertTrue(all(origin == "model" for _, origin in out.values()))

    def test_changed_facts_are_written_again(self):
        A.draft_many(self.secs, self.ctx, Model(self.ctx))
        rec = dict(self.rec, competitors="Un seul concurrent local, très installé, avec des prix plus bas.")
        ctx2 = context(rec)
        again = Model(ctx2)
        A.draft_many(self.secs, ctx2, again)
        self.assertEqual(again.calls, ["many"])

    def test_without_a_model_the_text_is_deterministic(self):
        out = A.draft_many(self.secs, self.ctx, None)
        self.assertTrue(all(origin == "template" for _, origin in out.values()))

    def test_build_reports_progress_and_ends_at_one(self):
        seen = []
        out = A.build_all(A.Dossier(["business_plan", "cv_promoters"], self.rec), PROG, S.SAMPLE_IDENTITY, S.SAMPLE_PROFILE, None,
                          progress=lambda f, t: seen.append((f, t)))
        self.assertEqual(seen[-1][0], 1.0)
        self.assertEqual([f for f, _ in seen], sorted(f for f, _ in seen))
        self.assertIn("Business_plan.docx", " ".join(out["files"]).replace(" ", "_"))


class NoGaps(unittest.TestCase):
    """A dossier whose questions were all answered never carries an 'À compléter' mark, for every programme and every document."""

    def test_every_programme_every_document(self):
        import io
        import zipfile
        from kb import documents as kdocs
        checked = 0
        for prog in elig.load_kb()["programs"]:
            ids = [d["id"] for d in kdocs.resolve(prog, S.SAMPLE_PROFILE) if d["id"] in T.FILENAMES]
            if not ids:
                continue
            rec = dict(S.SAMPLE_RECORD)
            rec.update(A.derive_from_profile(rec, S.SAMPLE_PROFILE))
            dos = A.Dossier(ids, rec)
            self.assertEqual(dos.missing(), [], (prog["id"], dos.missing()))
            files = A.build_all(dos, prog, S.SAMPLE_IDENTITY, S.SAMPLE_PROFILE, None)["files"]
            for name, data in files.items():
                if name.startswith("Rapport") or not name.endswith(".docx"):
                    continue
                with zipfile.ZipFile(io.BytesIO(data)) as z:
                    text = z.read("word/document.xml").decode("utf-8")
                self.assertNotIn("compléter :", text, (prog["id"], name))
                checked += 1
        self.assertGreater(checked, 20)

    def test_the_legal_form_comes_from_the_programme_answers_not_a_second_question(self):
        rec = dict(S.SAMPLE_RECORD)
        self.assertIn("legal_form", A.Dossier(["business_plan"], rec).missing())
        rec.update(A.derive_from_profile(rec, {"legal_status": "sarl", "sector": "agri_food"}))
        self.assertEqual((rec["legal_form"], rec["sector"]), ("SARL", "agri food"))
        self.assertNotIn("legal_form", A.Dossier(["business_plan"], rec).missing())

    def test_an_existing_answer_is_never_overwritten(self):
        self.assertEqual(A.derive_from_profile({"legal_form": "SA"}, {"legal_status": "sarl"}), {})


class Suggestions(unittest.TestCase):
    def setUp(self):
        self.rec = {"project_summary": "Atelier de fabrication de savon à l'huile d'argan à Agadir.", "offer": "Savons et soins naturels", "city": "Agadir"}

    class Sug:
        available = True

        def __init__(self, out):
            self.out = out

        def extract(self, prompt, system=""):
            return self.out

    def test_valid_proposals_are_returned(self):
        m = self.Sug({"risks": "Les principaux risques sont la hausse du prix de l'huile d'argan et un retard de livraison ; une réserve de stock les limite.",
                      "competitors": "Le marché compte surtout de petits ateliers locaux ; le projet se distingue par son offre soignée et son circuit court."})
        out = A.suggest_texts(self.rec, ["risks", "competitors", "marketing_plan"], m)
        self.assertEqual(sorted(out), ["competitors", "risks"])

    def test_invented_numbers_and_links_are_dropped(self):
        m = self.Sug({"risks": "Le marché pèse 4500 millions de dirhams et croît de 37 % par an selon une étude sérieuse du secteur.",
                      "competitors": "Voir www.exemple.ma pour la liste complète des concurrents du secteur dans la région."})
        self.assertEqual(A.suggest_texts(self.rec, ["risks", "competitors"], m), {})

    def test_nothing_without_a_model_or_a_summary_or_for_a_filled_field(self):
        self.assertEqual(A.suggest_texts(self.rec, ["risks"], None), {})
        self.assertEqual(A.suggest_texts({}, ["risks"], self.Sug({"risks": "x" * 80})), {})
        self.assertEqual(A.suggest_texts(dict(self.rec, risks="déjà écrit"), ["risks"], self.Sug({"risks": "y" * 80})), {})


class Balance(unittest.TestCase):
    def test_an_unbalanced_plan_gets_two_exact_corrections(self):
        rec = dict(S.SAMPLE_RECORD, own_contribution_mad=1000)
        opts = A.balance_options(rec)
        self.assertEqual(len(opts), 2)
        for o in opts:
            self.assertEqual(round(finance.compute(dict(rec, **{o["key"]: o["value"]}))["gap"]), 0)

    def test_a_balanced_plan_gets_none(self):
        self.assertEqual(A.balance_options(dict(S.SAMPLE_RECORD)), [])
        self.assertEqual(A.balance_options({}), [])


if __name__ == "__main__":
    unittest.main()
