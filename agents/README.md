# agents/ - the funding assistant as a LangGraph graph

```
identity_gate -> plan <-> wait_user -> absorb          interview (what the user says -> validated profile values)
                   |
                present -> wait_user -> advisor        ranking, explanation, questions answered with RAG, confirmation
                                           |
              wait_user <- prep_next <-> prep_docs      one application pack per confirmed program (needs verified identity)
                               |
                             finish
```

| role | agent or tool | LLM? |
|---|---|---|
| identity gate (verified? prefill age, sex) | deterministic node | no |
| plan: which fields to ask next (basics, then what the open programs need most) | deterministic | no |
| intake: read the reply, several fields at once | LLM extraction, validated by `schema.coerce` (fallback: parse the one asked field) | optional |
| matching + ranking (eligibility, coverage of the amount, verification, benefits, deadline) | rules engine + `ranking.py` | no |
| advisor: short explanation of the ranking | LLM, dropped if it contains a number not in the data | optional |
| advisor: questions | `rag.answer` (hybrid search, citations, grounding checks) | optional |
| prep: missing fields, documents checklist, pack | deterministic; never invents a document list | no |

Rules: the LLM never decides eligibility, never writes an unvalidated value, never sees ID images; all user input goes
through one `wait_user` interrupt, so sessions are checkpointed (SQLite) and resumable. Packs need `identity.verified`.

Graph engine: `lg.py` imports the real LangGraph when it works and falls back to `engine.py` (a small built-in engine with the same
API) otherwise. On Windows with application control, `uuid_utils` (a LangGraph dependency) can be blocked: `lg.py` first replaces it by a
pure-Python stand-in, and if LangGraph still cannot be imported the built-in engine runs the same graph. `FUNDPILOT_GRAPH_BACKEND` =
`auto` (default) | `langgraph` | `builtin`. Sessions stay in memory (they hold identity data); `FUNDPILOT_PERSIST_SESSIONS=1` keeps them on disk.

Files: `schema.py` (fields, validation, parsing), `tools.py`, `ranking.py`, `pack.py`, `llm.py`, `graph.py`, `runner.py` (the
`Assistant` class), `lg.py`, `engine.py`, `test_agents.py` (39 offline tests, including both backends). UI: `pages/2_Assistant.py`.
Run the tests: `python -m unittest agents.test_agents -v`.