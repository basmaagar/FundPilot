"""Tests of the document model: funding types, confidence levels, standard fallback, applicant filtering.
    cd kb ; python test_documents.py"""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import documents as D
from eligibility import load_kb

KB = load_kb()
P = {p["id"]: p for p in KB["programs"]}
SARL = {"legal_status": "sarl", "company_age_years": 3}
NEW = {"legal_status": "none_yet", "company_age_years": 0}
AE = {"legal_status": "auto_entrepreneur", "company_age_years": 1}
CAT = D.catalogue()


class TestModel(unittest.TestCase):
    def test_every_program_has_a_known_funding_type_and_family(self):
        for p in KB["programs"]:
            self.assertIn(p["funding_type"], CAT["funding_family"], p["id"])
            self.assertIn(CAT["funding_family"][p["funding_type"]], CAT["families"])

    def test_catalogue_ids_are_unique_and_families_use_known_documents(self):
        ids = [d["id"] for d in CAT["documents"]]
        self.assertEqual(len(ids), len(set(ids)))
        for fam in CAT["families"].values():
            for s in fam["documents"]:
                self.assertIn(s["id"], CAT["by_id"])

    def test_no_duplicate_documents_for_any_program_and_applicant(self):
        for p in KB["programs"]:
            for prof in (SARL, NEW, AE, {}):
                ids = [d["id"] for d in D.resolve(p, prof)]
                self.assertEqual(len(ids), len(set(ids)), (p["id"], prof))

    def test_every_program_gets_a_non_empty_list(self):
        for p in KB["programs"]:
            self.assertTrue(D.resolve(p, SARL), p["id"])


class TestConfidence(unittest.TestCase):
    def test_official_documents_exist_only_where_a_source_is_official(self):
        S = {s["id"]: s for s in KB["sources"]}
        for p in KB["programs"]:
            for d in p["application_requirements"]["documents"]:
                if d["confidence"] == "official":
                    self.assertTrue(S[d["source"]]["reliability"].startswith("official"), (p["id"], d["id"]))
                if d["confidence"] == "typical":
                    self.assertIsNone(d["source"])

    def test_published_program_is_not_padded_with_standard_documents(self):
        docs = D.resolve(P["tahfiz_anapec"], SARL)
        self.assertEqual({d["origin"] for d in docs}, {"program"})
        self.assertEqual(D.summary(docs)["official"], 5)

    def test_unpublished_program_gets_standard_documents_tagged_typical(self):
        docs = D.resolve(P["pact_maroc_pme"], SARL)
        std = [d for d in docs if d["origin"] == "standard"]
        self.assertTrue(std)
        self.assertTrue(all(d["confidence"] == "typical" and d["source"] is None for d in std))
        self.assertEqual(D.summary(docs)["official"], 0)

    def test_nothing_unpublished_is_ever_labelled_official(self):
        for p in KB["programs"]:
            if p["application_requirements"]["documents_status"] == "unpublished":
                self.assertEqual(D.summary(D.resolve(p, SARL))["official"], 0, p["id"])

    def test_program_documents_come_first_then_standard(self):
        docs = D.resolve(P["tech_boost"], SARL)
        origins = [d["origin"] for d in docs]
        self.assertEqual(origins, sorted(origins, key=lambda o: o != "program"))


class TestApplicant(unittest.TestCase):
    def ids(self, pid, prof):
        return {d["id"] for d in D.resolve(P[pid], prof)}

    def test_auto_entrepreneur_gets_the_card_not_the_company_documents(self):
        ids = self.ids("tech_boost", AE)
        self.assertIn("auto_entrepreneur_card", ids)
        self.assertNotIn("statuts", ids)
        self.assertNotIn("rc_extract", ids)

    def test_company_gets_statutes_and_register_extract(self):
        ids = self.ids("tech_boost", SARL)
        self.assertTrue({"statuts", "rc_extract"} <= ids)
        self.assertNotIn("auto_entrepreneur_card", ids)

    def test_existing_activity_documents_are_not_asked_of_a_business_that_does_not_exist_yet(self):
        new, old = self.ids("tech_boost", NEW), self.ids("tech_boost", SARL)
        self.assertNotIn("financial_statements", new)
        self.assertNotIn("tax_compliance_certificate", new)
        self.assertIn("financial_statements", old)
        self.assertIn("tax_compliance_certificate", old)

    def test_unknown_applicant_is_not_filtered(self):
        self.assertTrue(self.ids("tech_boost", {}) >= self.ids("tech_boost", AE))

    def test_cooperative_documents_only_for_cooperatives(self):
        self.assertIn("cooperative_documents", self.ids("indh_entrepreneurship", {"legal_status": "cooperative", "company_age_years": 2}))
        self.assertNotIn("cooperative_documents", self.ids("indh_entrepreneurship", SARL))


class TestFiles(unittest.TestCase):
    def test_research_files_are_present_for_every_program(self):
        for p in KB["programs"]:
            self.assertTrue(os.path.exists(os.path.join(os.path.dirname(__file__), "research", p["id"] + ".json")), p["id"])

    def test_chunks_describe_documents_with_their_confidence(self):
        path = os.path.join(os.path.dirname(__file__), "chunks.jsonl")
        with open(path, encoding="utf-8") as f:
            chunks = [json.loads(l) for l in f]
        doc = next(c for c in chunks if c["chunk_id"] == "intelaka::documents")
        self.assertIn("reported by banks, partners or the press", doc["text"])
        self.assertIn("Standard documents usually asked", doc["text"])
        self.assertIn("Funding type: guaranteed loan", doc["text"])


if __name__ == "__main__":
    unittest.main()