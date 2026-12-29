"""Tests of the dossier package: parsing, finance, Word output, upload extraction, drafting checker, build.
Run from the project root:  python -m unittest dossier.test_dossier -v"""
import copy
import json
import os
import unittest

from dossier import test_env  # noqa: F401 - never the real audit log of data/
import zipfile
from io import BytesIO

from dossier import agent, fields as F, finance, formal as FM, programs, prose, sample as S, support, templates as T
from dossier.docx_writer import Docx

HERE = os.path.dirname(os.path.abspath(__file__))
KB = json.load(open(os.path.join(HERE, "..", "kb", "programs.json"), encoding="utf-8"))
P = {p["id"]: p for p in KB["programs"]}
DOCS = list(T.BUILDERS)


class Scripted:
    """A model stand-in returning canned text."""
    available = True

    def __init__(self, texts=(), extract=None):
        self.texts, self.extract_out, self.calls = list(texts), extract, 0

    def write(self, prompt, system=""):
        self.calls += 1
        return self.texts.pop(0) if self.texts else None

    def extract(self, prompt, system=""):
        return self.extract_out


class TestParsing(unittest.TestCase):
    def test_numbers(self):
        for raw, want in [("1 200 000", 1200000), ("1,2 MDH", 1200000), ("350k", 350000), ("1.200.000", 1200000), ("250 000 MAD", 250000), ("12,5", 12.5)]:
            self.assertEqual(F.to_number(raw), want, raw)
        self.assertIsNone(F.to_number("beaucoup"))

    def test_items(self):
        it = F.parse_items("Machine : 120 000 ; Local : 60 000 DH\nsans montant")
        self.assertEqual([(i["label"], i["amount_mad"]) for i in it], [("Machine", 120000), ("Local", 60000)])

    def test_coerce_rules(self):
        self.assertIsNone(F.coerce("cogs_pct", "150")[0])
        self.assertEqual(F.coerce("jobs_to_create", "3 emplois")[0], 3)
        self.assertIsNone(F.coerce("ice", "en cours / non communiqué")[0])
        self.assertIsNotNone(F.coerce("ice", "001234567000089")[0])

    def test_skip_words_only_for_non_text(self):
        self.assertTrue(F.parse_answer("interest_rate_pct", "je ne sais pas")[1])


class TestFinance(unittest.TestCase):
    def setUp(self):
        self.c = finance.compute(S.SAMPLE_RECORD)

    def test_loan_repaid_in_full(self):
        pay, rows = finance.loan_schedule(250000, 4.5, 60)
        self.assertAlmostEqual(sum(r["principal"] for r in rows), 250000, places=4)
        self.assertAlmostEqual(rows[-1]["balance"], 0, places=4)

    def test_balanced_plan_and_monthly_plan_matches_year(self):
        self.assertEqual(self.c["gap"], 0)
        self.assertEqual(len(self.c["monthly"]), 12)
        self.assertAlmostEqual(sum(m["debt_service"] for m in self.c["monthly"]), self.c["rows"][0]["debt_service"], places=2)

    def test_flags_unbalanced_and_missing(self):
        r = copy.deepcopy(S.SAMPLE_RECORD)
        r["own_contribution_mad"] = 10000
        codes = [f[0] for f in finance.compute(r)["flags"]]
        self.assertIn("financing_gap", codes)
        self.assertIn("missing_inputs", [f[0] for f in finance.compute({})["flags"]])

    def test_empty_record_does_not_crash(self):
        c = finance.compute({})
        self.assertEqual(c["uses_total"], 0)


class TestDocx(unittest.TestCase):
    def test_valid_package_and_accents(self):
        d = Docx("Titre é")
        d.title("Éléphant")
        d.p("Texte & <balises> **gras**")
        d.table([["a", "b"], ["1", "2"]])
        data = d.to_bytes()
        z = zipfile.ZipFile(BytesIO(data))
        self.assertIsNone(z.testzip())
        self.assertIn("word/document.xml", z.namelist())
        txt = agent.read_upload("x.docx", data)
        self.assertIn("Texte & <balises> gras", txt)
        self.assertIn("a : b", txt)

    def test_python_docx_opens_every_template(self):
        try:
            import docx
        except ImportError:
            self.skipTest("python-docx not installed")
        ctx = T.make_context(S.SAMPLE_RECORD, P["intelaka"], S.SAMPLE_IDENTITY, S.SAMPLE_PROFILE)
        for k in DOCS:
            docx.Document(BytesIO(T.build(k, ctx).to_bytes()))


class TestTemplates(unittest.TestCase):
    def test_sample_values_come_from_the_record_only(self):
        """A different, minimal project must not show anything of the fictional sample."""
        rec = {"company_name": "Café Zéro", "project_title": "Torréfaction", "city": "Fès", "investment_items": [{"label": "Torréfacteur", "amount_mad": 90000}],
               "amount_requested_mad": 70000, "own_contribution_mad": 20000, "loan_duration_months": 48}
        idt = {"data": {"first_name": "SARA", "last_name": "ALAMI", "cin_number": "CD654321", "birth_date": "1990-01-01", "address": "FES"}}
        ctx = T.make_context(rec, P["damane_express"], idt, {"legal_status": "sarl"})
        for k in DOCS:
            text = agent.read_upload("x.docx", T.build(k, ctx).to_bytes())
            for leak in ("Argan", "BENNANI", "Youssef", "Salé", "AB123456", "Savonnerie", "720"):
                self.assertNotIn(leak, text, f"{k} leaks {leak}")

    def test_missing_values_are_flagged_not_invented(self):
        ctx = T.make_context({}, P["intelaka"], {}, {})
        text = agent.read_upload("x.docx", T.build("business_plan", ctx).to_bytes())
        self.assertIn("À compléter", text)

    def test_every_document_builds_for_both_programs(self):
        for pid in ("intelaka", "damane_express"):
            ctx = T.make_context(S.SAMPLE_RECORD, P[pid], S.SAMPLE_IDENTITY, S.SAMPLE_PROFILE)
            for k in DOCS:
                self.assertGreater(len(T.build(k, ctx).to_bytes()), 2000)

    def test_program_terms_still_match_the_kb(self):
        for pid, t in programs.TERMS.items():
            text = json.dumps(P[pid], ensure_ascii=False).replace("%", "%")
            for needle in t["kb_check"]:
                self.assertIn(needle, text, f"{pid}: {needle} not in KB any more")

    def test_guarantee_and_ceiling(self):
        g = programs.guarantee("damane_express", 300000, 60)
        self.assertEqual(g["pct"], 75)
        self.assertEqual(g["commission_mad"], 4500)
        self.assertTrue(programs.guarantee("intelaka", 1_500_000, 60)["over_ceiling"])
        self.assertEqual(programs.guarantee("intelaka", 100000, 60, women_led=True)["pct"], 85)


class TestUpload(unittest.TestCase):
    def test_round_trip_numbers_and_items(self):
        ctx = T.make_context(S.SAMPLE_RECORD, P["intelaka"], S.SAMPLE_IDENTITY, S.SAMPLE_PROFILE)
        txt = agent.read_upload("bp.docx", T.build("business_plan", ctx).to_bytes())
        rec, rej = agent.extract_from_text(txt)
        self.assertEqual(rec["amount_requested_mad"], 250000)
        self.assertEqual(rec["revenue_year1_mad"], 720000)
        self.assertEqual(len(rec["investment_items"]), 5)
        self.assertNotIn("ice", rec)  # "non communiqué" is not an identifier

    def test_model_value_not_in_document_is_rejected(self):
        text = "Notre projet vend du miel. Crédit demandé : 100 000 MAD."
        llm = Scripted(extract={"amount_requested_mad": 100000, "own_contribution_mad": 999999, "project_summary": "vente de miel", "competitors": "aucun concurrent connu à Tokyo"})
        rec, rej = agent.extract_from_text(text, llm)
        self.assertEqual(rec["amount_requested_mad"], 100000)
        self.assertNotIn("own_contribution_mad", rec)
        self.assertIn("own_contribution_mad", rej)
        self.assertNotIn("competitors", rec)

    def test_bad_files(self):
        with self.assertRaises(agent.UploadError):
            agent.read_upload("x.exe", b"abc")
        with self.assertRaises(agent.UploadError):
            agent.read_upload("x.docx", b"not a zip")
        with self.assertRaises(agent.UploadError):
            agent.read_upload("x.txt", b"a" * (agent.MAX_UPLOAD + 1))

    def test_xml_entities_refused(self):
        buf = BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("word/document.xml", '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body/></w:document>')
        with self.assertRaises(agent.UploadError):
            agent.read_upload("x.docx", buf.getvalue())

    def test_upload_then_interview_only_asks_what_is_missing(self):
        d = agent.Dossier(["financing_plan"])
        before = len(d.missing())
        d.load_upload("p.txt", "Crédit demandé : 100 000 MAD\nApport personnel : 20 000 MAD\n".encode())
        self.assertEqual(d.record["amount_requested_mad"], 100000)
        self.assertEqual(len(d.missing()), before - 2)
        self.assertEqual(d.source, "upload")


class TestInterview(unittest.TestCase):
    def test_answer_and_skip(self):
        d = agent.Dossier(["financing_plan"])
        key, q = d.question()
        self.assertTrue(q)
        ok, _ = d.answer("amount_requested_mad", "250 000")
        self.assertTrue(ok)
        self.assertEqual(d.record["amount_requested_mad"], 250000)
        self.assertFalse(d.answer("own_contribution_mad", "bof")[0])
        self.assertTrue(d.answer("loan_duration_months", "je ne sais pas")[0])
        self.assertNotIn("loan_duration_months", d.missing())
        self.assertEqual(agent.Dossier.from_dict(json.loads(json.dumps(d.to_dict()))).record, d.record)


class TestDraftingChecker(unittest.TestCase):
    def setUp(self):
        self.ctx = T.make_context(S.SAMPLE_RECORD, P["intelaka"], S.SAMPLE_IDENTITY, S.SAMPLE_PROFILE)
        self.good = ("Le projet consiste à créer un atelier de savons artisanaux à base d'huile d'argan, vendus aux hôtels et aux boutiques de produits du terroir. "
                     "Il répond au besoin des clients qui cherchent un fournisseur local régulier et de qualité. L'investissement total est de 350 000 MAD, "
                     "financé par un apport de 100 000 MAD et un crédit de 250 000 MAD.")

    def test_accepts_grounded_text(self):
        self.assertEqual(agent.check_text(self.good, "resume", self.ctx), [])

    def test_rejects_invented_number_english_and_markup(self):
        self.assertTrue(any("nombres" in p for p in agent.check_text(self.good + " Nous visons 4 000 000 MAD de ventes.", "resume", self.ctx)))
        self.assertTrue(any("français" in p for p in agent.check_text("The project is to create a workshop and the team will sell the soaps with our partners for the hotels. " * 2, "resume", self.ctx)))
        self.assertTrue(agent.check_text(self.good + " Voir https://x.com", "resume", self.ctx))

    def test_model_text_used_when_valid_else_template(self):
        t, origin = agent.draft("resume", self.ctx, Scripted([self.good]))
        self.assertEqual((t, origin), (self.good, "model"))
        bad = self.good + " Chiffre d'affaires de 9 999 999 MAD."
        llm = Scripted([bad, bad])
        t, origin = agent.draft("resume", self.ctx, llm)
        self.assertEqual(origin, "template")
        self.assertEqual(llm.calls, 2)
        self.assertNotIn("9 999 999", t)

    def test_retry_uses_the_second_valid_answer(self):
        t, origin = agent.draft("resume", self.ctx, Scripted([self.good + " 777 clients.", self.good]))
        self.assertEqual(origin, "model")

    def test_no_model_means_template(self):
        self.assertEqual(agent.draft("resume", self.ctx, None)[1], "template")

    def test_no_model_call_when_facts_are_missing(self):
        ctx = T.make_context({}, P["intelaka"], {}, {})
        llm = Scripted([self.good])
        self.assertEqual(agent.draft("marche", ctx, llm)[1], "template")
        self.assertEqual(llm.calls, 0)


class TestBuild(unittest.TestCase):
    def test_build_complete_dossier(self):
        d = agent.Dossier(["business_plan", "financial_forecasts", "financing_plan", "feasibility_study", "cv_promoters"], S.SAMPLE_RECORD)
        out = agent.build_all(d, P["intelaka"], S.SAMPLE_IDENTITY, S.SAMPLE_PROFILE)
        self.assertEqual(len([n for n in out["files"] if n.endswith(".docx")]), 6)
        self.assertIn("Rapport_de_preparation.docx", out["files"])
        self.assertEqual(out["report"]["ready_count"], 5)
        self.assertFalse(out["report"]["blocking"])

    def test_unverified_identity_blocks(self):
        d = agent.Dossier(["cv_promoters"], S.SAMPLE_RECORD)
        out = agent.build_all(d, P["intelaka"], {}, S.SAMPLE_PROFILE)
        self.assertTrue(out["report"]["blocking"])

    def test_incomplete_record_lists_gaps(self):
        d = agent.Dossier(["business_plan"], {"company_name": "X"})
        out = agent.build_all(d, P["intelaka"], S.SAMPLE_IDENTITY, S.SAMPLE_PROFILE)
        doc = out["report"]["documents"][0]
        self.assertFalse(doc["ready"])
        self.assertIn("Crédit demandé", doc["missing"])

    def test_ceiling_warning(self):
        r = copy.deepcopy(S.SAMPLE_RECORD)
        r["amount_requested_mad"], r["own_contribution_mad"] = 1_500_000, 100_000
        r["investment_items"] = [{"label": "Usine", "amount_mad": 1_570_000}]
        d = agent.Dossier(["financing_plan"], r)
        out = agent.build_all(d, P["intelaka"], S.SAMPLE_IDENTITY, S.SAMPLE_PROFILE)
        self.assertTrue(any("plafond" in t for _, t in out["report"]["findings"]))


class TestFormalWording(unittest.TestCase):
    def test_rules_frame_and_clean(self):
        self.assertTrue(FM.rules("need_problem", "  les hôtels manquent de fournisseurs . ")[0].startswith("Le projet répond au constat suivant : les hôtels"))
        self.assertTrue(FM.rules("project_summary", "création d'un atelier de savons")[0].startswith("Le projet consiste en la création d'un atelier"))
        self.assertEqual(FM.rules("team_description", "seul")[0], "Le projet est porté par une seule personne.")
        self.assertTrue(FM.rules("offer", "savons (35 DH)")[0].endswith("."))

    def test_first_person_is_converted_or_reported(self):
        out, review = FM.rules("sales_channels", "je vends en ligne et notre boutique est ouverte")
        self.assertIn("le porteur de projet vend", out)
        self.assertIn("sa boutique", out)
        self.assertFalse(review)
        self.assertIn("l'entreprise se distingue", FM.rules("competitors", "nous nous distinguons par la qualité")[0])
        out, review = FM.rules("competitors", "nous nous démarquons par la qualité")
        self.assertTrue(review)  # not in the verb table: reported, not silently kept

    def test_numbers_are_never_changed_by_rules(self):
        self.assertEqual(FM._nums("savons (35 DH), 1 200 000 MAD"), FM._nums(FM.rules("offer", "savons (35 DH), 1 200 000 MAD")[0]))

    def test_checker(self):
        raw = "les hôtels de Rabat manquent de fournisseurs, 15 boutiques intéressées"
        good = "Les hôtels de Rabat ne disposent pas de fournisseurs réguliers, et 15 boutiques se sont déclarées intéressées."
        self.assertEqual(FM.check(raw, good), [])
        self.assertTrue(any("nombres" in p for p in FM.check(raw, good.replace("15", "150"))))
        self.assertTrue(any("nombres" in p for p in FM.check(raw, good.replace("15 boutiques", "des boutiques"))))
        self.assertTrue(any("noms propres" in p for p in FM.check(raw, good + " Le partenaire Danone soutient le projet.")))
        self.assertTrue(any("troisième" in p for p in FM.check(raw, "Nous livrons les hôtels de Rabat avec 15 boutiques intéressées.")))
        self.assertTrue(any("français" in p for p in FM.check(raw, "The hotels of Rabat lack suppliers and 15 shops are interested in the project of the team.")))

    def test_model_rewrite_kept_only_when_it_passes(self):
        raw = {"need_problem": "les hôtels manquent de fournisseurs locaux, 15 boutiques intéressées", "offer": "savons à 35 DH"}
        ok = "Les hôtels ne disposent pas de fournisseurs locaux et 15 boutiques se sont dites intéressées."
        bad = "L'entreprise propose des savons à 50 DH."
        llm = Scripted(extract=None)
        llm.extract = lambda prompt, system="": {"need_problem": ok, "offer": bad}
        res = FM.model_rewrite(raw, llm)
        self.assertEqual(res, {"need_problem": ok})  # the 'offer' rewrite changed the price, so it is refused

    def test_make_formal_origins_and_fallback(self):
        rec = {"need_problem": "les hôtels manquent de fournisseurs, 15 boutiques intéressées", "offer": "savons à 35 DH"}
        formal, origin, review = FM.make_formal(rec, None)
        self.assertEqual(set(origin.values()), {"rules"})
        llm = Scripted()
        llm.extract = lambda prompt, system="": {"need_problem": "Les hôtels ne disposent pas de fournisseurs et 15 boutiques sont intéressées.", "offer": "L'entreprise propose des savons à 35 DH."}
        formal, origin, review = FM.make_formal(rec, llm)
        self.assertEqual(origin, {"need_problem": "model", "offer": "model"})
        self.assertTrue(formal["offer"].endswith("35 DH."))

    def test_documents_use_the_formal_text_not_the_raw_input(self):
        ctx = T.make_context(S.SAMPLE_RECORD, P["intelaka"], S.SAMPLE_IDENTITY, S.SAMPLE_PROFILE)
        text = agent.read_upload("x.docx", T.build("business_plan", ctx).to_bytes())
        self.assertIn("Le projet répond au constat suivant", text)
        self.assertIn("Le projet consiste en la création", text)
        self.assertIn("L'offre comprend : savons", text)
        self.assertNotIn("nous nous distinguons", text)

    def test_report_lists_texts_left_in_first_person(self):
        r = dict(S.SAMPLE_RECORD, competitors="nous nous démarquons par la qualité")
        out = agent.build_all(agent.Dossier(["market_study"], r), P["damane_express"], S.SAMPLE_IDENTITY, S.SAMPLE_PROFILE)
        self.assertTrue(any("première personne" in t for _, t in out["report"]["findings"]))

    def test_build_with_a_model_uses_rewritten_text(self):
        llm = Scripted()
        llm.extract = lambda prompt, system="": {"need_problem": "Les hôtels et les boutiques du terroir ne trouvent pas de fournisseurs locaux réguliers de cosmétiques naturels."}
        out = agent.build_all(agent.Dossier(["opportunity_note"], S.SAMPLE_RECORD), P["damane_express"], S.SAMPLE_IDENTITY, S.SAMPLE_PROFILE, llm)
        text = agent.read_upload("x.docx", out["files"]["Note_d_opportunite.docx"])
        self.assertIn("ne trouvent pas de fournisseurs locaux réguliers", text)
        self.assertEqual(out["report"]["formal_origin"]["need_problem"], "model")


class TestAllPrograms(unittest.TestCase):
    """Every program of the KB: its buildable documents, its indicative support and its filing steps."""

    def docs_for(self, pid):
        from kb import documents as kd
        return [d["id"] for d in kd.resolve(P[pid], S.SAMPLE_PROFILE) if d["id"] in T.BUILDERS]

    def test_every_program_builds_every_document_it_resolves(self):
        for pid in P:
            ids = self.docs_for(pid)
            out = agent.build_all(agent.Dossier(ids, S.SAMPLE_RECORD), P[pid], S.SAMPLE_IDENTITY, S.SAMPLE_PROFILE)
            self.assertEqual(len([n for n in out["files"] if n.endswith(".docx")]), len(ids) + 1, pid)
            self.assertEqual(out["report"]["ready_count"], len(ids), f"{pid}: {[d for d in out['report']['documents'] if not d['ready']]}")

    def test_every_program_builds_with_an_empty_record(self):
        for pid in P:
            out = agent.build_all(agent.Dossier(self.docs_for(pid), {}), P[pid], {}, {})
            self.assertIn("Rapport_de_preparation.docx", out["files"], pid)

    def test_report_alone_for_a_program_without_templates(self):
        out = agent.build_all(agent.Dossier([], S.SAMPLE_RECORD), P["tahfiz_anapec"], S.SAMPLE_IDENTITY, S.SAMPLE_PROFILE)
        self.assertEqual(list(out["files"]), ["Rapport_de_preparation.docx"])
        text = agent.read_upload("r.docx", out["files"]["Rapport_de_preparation.docx"])
        self.assertIn("Comment déposer ce dossier", text)

    def test_support_figures_still_match_the_kb(self):
        for pid, needles in support.KB_CHECK.items():
            text = json.dumps(P[pid], ensure_ascii=False)
            for n in needles:
                self.assertIn(n, text, f"{pid}: {n} not in the KB any more")

    def test_support_amounts_and_checks(self):
        ctx = lambda pid, rec=S.SAMPLE_RECORD: T.make_context(rec, P[pid], S.SAMPLE_IDENTITY, S.SAMPLE_PROFILE)
        self.assertEqual(support.estimate(P["tech_start"], ctx("tech_start"))["amount"], 200_000)          # min(80% of 350 000, 200 000)
        self.assertEqual(support.estimate(P["tech_boost"], ctx("tech_boost"))["amount"], 280_000)          # 80% of 350 000
        self.assertEqual(support.estimate(P["indh_entrepreneurship"], ctx("indh_entrepreneurship"))["amount"], 100_000)
        self.assertEqual(support.estimate(P["start_tpe"], ctx("start_tpe"))["amount"], 50_000)            # min(20% of 250 000, 50 000)
        mdm = support.estimate(P["mdm_invest"], ctx("mdm_invest"))
        self.assertEqual(mdm["amount"], 35_000)
        self.assertEqual(sum("minimum" in t for _, t in mdm["checks"]), 1)                              # 350 000 MAD < 1 MDH, said once
        self.assertTrue(any("minimum de 3 MDH" in t for _, t in support.estimate(P["capaccess"], ctx("capaccess"))["checks"]))
        self.assertTrue(any("inférieur au minimum" in t for _, t in support.estimate(P["ilayki_invest"], ctx("ilayki_invest"))["checks"]))

    def test_cooperative_gets_the_higher_indh_ceiling(self):
        c = T.make_context(S.SAMPLE_RECORD, P["indh_entrepreneurship"], S.SAMPLE_IDENTITY, dict(S.SAMPLE_PROFILE, legal_status="cooperative"))
        self.assertEqual(support.estimate(P["indh_entrepreneurship"], c)["amount"], 200_000 if 0.9 * 350_000 > 200_000 else 0.9 * 350_000)

    def test_program_specific_documents_have_no_leak_and_flag_official_forms(self):
        rec = {"company_name": "Café Zéro", "project_title": "Torréfaction", "city": "Fès", "investment_items": [{"label": "Torréfacteur", "amount_mad": 90000}],
               "amount_requested_mad": 70000, "own_contribution_mad": 20000, "loan_duration_months": 48, "traction": "prototype testé par 12 cafés"}
        idt = {"data": {"first_name": "SARA", "last_name": "ALAMI", "cin_number": "CD654321", "birth_date": "1990-01-01", "address": "FES"}}
        ctx = T.make_context(rec, P["tech_start"], idt, {"legal_status": "sarl"})
        for k in ("project_sheet", "sworn_declaration", "programme_budget", "tech_start_annex_1", "tech_start_annex_2", "project_presentation_traction", "esg_note",
                  "credit_request_form", "investment_declaration_form"):
            text = agent.read_upload("x.docx", T.build(k, ctx).to_bytes())
            for leak in ("Argan", "BENNANI", "Savonnerie", "AB123456", "Salé"):
                self.assertNotIn(leak, text, f"{k} leaks {leak}")
        self.assertIn("ne reproduit pas le formulaire officiel", agent.read_upload("x.docx", T.build("tech_start_annex_2", ctx).to_bytes()))
        self.assertIn("prototype testé par 12 cafés", agent.read_upload("x.docx", T.build("tech_start_annex_2", ctx).to_bytes()))

    def test_budget_shares_add_up(self):
        ctx = T.make_context(S.SAMPLE_RECORD, P["tech_start"], S.SAMPLE_IDENTITY, S.SAMPLE_PROFILE)
        text = agent.read_upload("x.docx", T.build("programme_budget", ctx).to_bytes())
        self.assertIn("Total : 350\u202f000 : 200\u202f000 : 150\u202f000", text)


if __name__ == "__main__":
    unittest.main()