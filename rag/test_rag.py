"""Offline tests: Gemini is replaced by a fake, so no key or network is needed. python -m unittest rag.test_rag"""
import json, os, unittest
from unittest import mock

for _k in ("GEMINI_API_KEYS", "GEMINI_API_KEY", "GOOGLE_API_KEY"):      # avant l'import de rag : une clé du fichier .env ferait partir de vraies requêtes
    os.environ[_k] = ""
import numpy as np
from rag import gemini, answer
from rag.search import Retriever
from kb import eligibility as elig

KB = elig.load_kb()
KEY = "test-key"

def fake_post(handler):
    return mock.patch.object(gemini, "_post", side_effect=lambda path, body, key, **kw: handler(path, body, key))

def gen_reply(text):
    return {"candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "STOP"}]}

class TestClient(unittest.TestCase):
    def test_generate_parses_text_and_sends_header_key_not_url(self):
        seen = {}
        def h(path, body, key):
            seen.update(path=path, body=body, key=key); return gen_reply("hello")
        with fake_post(h):
            self.assertEqual(gemini.generate("hi", system="sys", json_mode=True, key=KEY), "hello")
        self.assertIn(":generateContent", seen["path"]); self.assertNotIn(KEY, seen["path"])
        self.assertEqual(seen["body"]["generationConfig"]["responseMimeType"], "application/json")
        self.assertEqual(seen["body"]["systemInstruction"]["parts"][0]["text"], "sys")
    def test_no_key_raises(self):
        with mock.patch.dict("os.environ", {}, clear=True):
            with self.assertRaises(gemini.GeminiError): gemini.generate("hi")
    def test_blocked_and_empty(self):
        with fake_post(lambda p, b, k: {"promptFeedback": {"blockReason": "SAFETY"}}):
            with self.assertRaises(gemini.GeminiError): gemini.generate("x", key=KEY)
        with fake_post(lambda p, b, k: {"candidates": []}):
            with self.assertRaises(gemini.GeminiError): gemini.generate("x", key=KEY)
    def test_embed_v2_uses_prefix_and_no_task_type_and_normalises(self):
        seen = {}
        def h(path, body, key):
            seen.update(body=body); return {"embedding": {"values": [3.0, 4.0]}}
        with fake_post(h):
            v = gemini.embed("rate?", "query", key=KEY, model="gemini-embedding-2")
        self.assertNotIn("taskType", seen["body"])
        self.assertTrue(seen["body"]["content"]["parts"][0]["text"].startswith("task: search result | query: "))
        self.assertAlmostEqual(sum(x * x for x in v), 1.0, places=5)
        with fake_post(h):
            gemini.embed("doc text", "document", key=KEY, model="gemini-embedding-2", title="T")
        self.assertTrue(seen["body"]["content"]["parts"][0]["text"].startswith("title: T | text: "))
    def test_embed_001_uses_task_type(self):
        seen = {}
        def h(path, body, key):
            seen.update(body=body); return {"embeddings": [{"values": [1.0, 0.0]}]}
        with fake_post(h): gemini.embed("x", "document", key=KEY, model="gemini-embedding-001")
        self.assertEqual(seen["body"]["taskType"], "RETRIEVAL_DOCUMENT")

class TestRewrite(unittest.TestCase):
    hist = [{"question": "What is the Intelaka guarantee rate?", "query": "What is the Intelaka guarantee rate?",
             "program_ids": ["intelaka"], "answer": "80% up to 1.2 MDH [S1]"}]
    def test_rule_based_followup_inherits_program_and_query(self):
        r = answer.rewrite_query("and for women?", self.hist, {}, KB, key=None)
        self.assertEqual(r["program_ids"], ["intelaka"]); self.assertIn("Intelaka", r["search_query"]); self.assertFalse(r["used_llm"])
    def test_new_program_mention_wins_over_history(self):
        r = answer.rewrite_query("What about Damane Express?", self.hist, {}, KB, key=None)
        self.assertEqual(r["program_ids"], ["damane_express"])
    def test_standalone_question_not_polluted(self):
        r = answer.rewrite_query("Which documents does the Charte TPME require for a new company?", self.hist, {}, KB, key=None)
        self.assertEqual(r["search_query"], r["query"]); self.assertEqual(r["program_ids"], ["charte_tpme"])
    def test_llm_rewrite_uses_history_and_profile_and_validates_ids(self):
        prompts = []
        def h(path, body, key):
            prompts.append((path, body["contents"][0]["parts"][0]["text"]))
            return gen_reply(json.dumps({"query": "What is the Intelaka guarantee rate for a woman-led company?", "keywords": "guarantee rate women 85%",
                                         "program_ids": ["intelaka", "not_a_program"], "language": "en"}))
        with fake_post(h):
            r = answer.rewrite_query("and for women?", self.hist, {"sex": "F", "age": 27}, KB, key=KEY)
        self.assertTrue(r["used_llm"]); self.assertEqual(r["program_ids"], ["intelaka"])
        self.assertIn("guarantee rate women", r["search_query"])
        self.assertIn(gemini.FAST_MODEL, prompts[0][0])
        self.assertIn("sex=F", prompts[0][1]); self.assertIn("Intelaka guarantee rate", prompts[0][1])
    def test_llm_failure_falls_back(self):
        with fake_post(lambda p, b, k: (_ for _ in ()).throw(gemini.GeminiError("boom"))):
            r = answer.rewrite_query("and for women?", self.hist, {}, KB, key=KEY)
        self.assertFalse(r["used_llm"]); self.assertEqual(r["program_ids"], ["intelaka"]); self.assertIn("boom", r["note"])
    def test_llm_garbage_json_falls_back(self):
        with fake_post(lambda p, b, k: gen_reply("not json")):
            self.assertFalse(answer.rewrite_query("and for women?", self.hist, {}, KB, key=KEY)["used_llm"])

class TestAnswer(unittest.TestCase):
    R = Retriever(use_dense=False)
    hits = R.search("Intelaka guarantee rate women", k=4)
    rw = {"query": "Intelaka guarantee rate women"}
    def ask(self, text, facts="", key=KEY):
        with fake_post(lambda p, b, k: gen_reply(text)):
            return answer.answer_question("q", self.rw, self.hits, facts, key=key)
    def test_grounded_answer_accepted(self):
        r = self.ask(json.dumps({"answer": "The guarantee is 80% [S1], and 85% for women-led firms [S1].", "used": ["S1"]}))
        self.assertEqual(r["mode"], "gemini"); self.assertTrue(r["used"])
    def test_invented_number_rejected(self):
        r = self.ask(json.dumps({"answer": "The guarantee is 95% [S1].", "used": ["S1"]}))
        self.assertEqual(r["mode"], "extractive"); self.assertTrue(any("95" in w for w in r["warnings"]))
    def test_missing_citation_rejected(self):
        r = self.ask(json.dumps({"answer": "The guarantee is 80%.", "used": []}))
        self.assertEqual(r["mode"], "extractive")
    def test_unknown_tag_removed_but_valid_tag_kept(self):
        r = self.ask(json.dumps({"answer": "80% [S1] and 85% [S9].", "used": ["S1", "S9"]}))
        self.assertEqual(r["mode"], "gemini"); self.assertNotIn("[S9]", r["answer"])
    def test_honest_not_found_is_accepted_without_tags(self):
        r = self.ask(json.dumps({"answer": "The sources do not contain this information.", "used": []}))
        self.assertEqual(r["mode"], "gemini")
    def test_eligibility_tag_allowed_only_with_facts(self):
        self.assertEqual(self.ask(json.dumps({"answer": "You are eligible [E].", "used": ["E"]}), facts="Intelaka: eligible")["mode"], "gemini")
        self.assertEqual(self.ask(json.dumps({"answer": "You are eligible [E].", "used": ["E"]}), facts="")["mode"], "extractive")
    def test_no_key_and_api_error_fall_back_with_warning(self):
        with mock.patch.dict("os.environ", {}, clear=True):
            r = answer.answer_question("q", self.rw, self.hits, "", key=None)
        self.assertEqual(r["mode"], "extractive"); self.assertTrue(r["warnings"])
        with fake_post(lambda p, b, k: (_ for _ in ()).throw(gemini.GeminiError("HTTP 429"))):
            r = answer.answer_question("q", self.rw, self.hits, "", key=KEY)
        self.assertEqual(r["mode"], "extractive"); self.assertIn("429", r["warnings"][0])
    def test_prompt_contains_sources_facts_and_rules_but_no_key(self):
        seen = {}
        def h(p, b, k):
            seen["p"] = p; seen["b"] = b; seen["k"] = k
            return gen_reply(json.dumps({"answer": "ok [S1]", "used": ["S1"]}))
        with fake_post(h): answer.answer_question("q", self.rw, self.hits, "Intelaka: eligible", key=KEY)
        text = seen["b"]["contents"][0]["parts"][0]["text"]
        self.assertIn("[S1] chunk=", text); self.assertIn("Intelaka: eligible", text)
        self.assertIn("ONLY from the SOURCES", seen["b"]["systemInstruction"]["parts"][0]["text"])
        self.assertNotIn(KEY, text)
    def test_number_normalisation(self):
        self.assertEqual(answer.ungrounded_numbers("cap 200,000 MAD [S1]", "capped at 200 000 DH"), [])
        self.assertEqual(answer.ungrounded_numbers("1,2 MDH", "ceiling of 1.2 MDH"), [])

class TestRetrieval(unittest.TestCase):
    def test_filters(self):
        R = Retriever(use_dense=False)
        self.assertTrue(all(h["program_id"] == "tahfiz_anapec" for h in R.search("deadline", k=5, filters={"program_id": ["tahfiz_anapec"]})))
    def test_hybrid_fusion_and_dense_failure_fallback(self):
        R = Retriever(use_dense=False)
        target = next(i for i, c in enumerate(R.chunks) if c["chunk_id"] == "mdm_invest::terms")
        E = np.zeros((len(R.chunks), 4), dtype="float32"); E[:, 1] = 1.0; E[target] = [1, 0, 0, 0]
        R.dense["gemini"] = E
        class Q:
            def __init__(s, key=None): pass
            def queries(s, t): return np.array([[1, 0, 0, 0]], dtype="float32")
        with mock.patch("rag.embed.GeminiEmbedder", Q), mock.patch.dict("os.environ", {"GEMINI_API_KEY": KEY}):
            hits, info = R.search_ex("zzzz unrelated words", k=3)
        self.assertEqual(info["mode"], "hybrid"); self.assertEqual(hits[0]["chunk_id"], "mdm_invest::terms")
        class Bad:
            def __init__(s, key=None): raise gemini.GeminiError("network error")
        with mock.patch("rag.embed.GeminiEmbedder", Bad), mock.patch.dict("os.environ", {"GEMINI_API_KEY": KEY}):
            hits, info = R.search_ex("Intelaka guarantee", k=3)
        self.assertEqual(info["mode"], "bm25"); self.assertIn("network", info["dense_error"]); self.assertTrue(hits)

class TestDotenv(unittest.TestCase):
    def test_env_file_is_read_without_overriding_existing_variables(self):
        import os, tempfile
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            f = os.path.join(d, ".env")
            open(f, "w", encoding="utf-8-sig").write('# comment\nGEMINI_API_KEY="abc123"\nexport FP_TEST_B = two # note\nFP_TEST_C=keep\nbad line\n')
            with mock.patch.dict("os.environ", {"FP_TEST_C": "already"}, clear=False):
                for k in ("GEMINI_API_KEY", "FP_TEST_B"):
                    os.environ.pop(k, None)
                gemini.load_dotenv(f)
                self.assertEqual(os.environ["GEMINI_API_KEY"], "abc123")
                self.assertEqual(os.environ["FP_TEST_B"], "two")
                self.assertEqual(os.environ["FP_TEST_C"], "already")
                self.assertEqual(gemini.api_key(), "abc123")
                for k in ("GEMINI_API_KEY", "FP_TEST_B"):
                    os.environ.pop(k, None)
    def test_missing_env_file_is_fine(self):
        gemini.load_dotenv("/nonexistent/.env")
if __name__ == "__main__": unittest.main()