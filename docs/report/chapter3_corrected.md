# Decision Mirror: Chapter 3 Architecture and Design (Corrected draft 3)

**Date:** 12 Dec 2026 · **Owner of this revision:** Abdelhakam (F5) · **Base:** `Decision Mirror Chapter 3 Architecture and Design (Draft)`, 19 Nov 2026
**Status:** DRAFT for team-lead review. Design facts below were checked against `main` of `z3yad30/Decision-Mirror` at commit `7664fd2` on 12 Dec 2026 (864 tests passed, 2 skipped, 0 failed). Anything not on `main` at that commit is stated as "not wired" or "not yet verified". Latency figures come from one measured run (section 3.8); the Describer was not measured.

> **What changed from draft 1:** the technology stack is now what was built (SQLite, embeddings in SQLite, local embedding model, `gpt-oss-120b`, React decided, no Docker); the API surface lists the 14 real routes (D3 is merged); the data design has 9 tables; Task 4 contracts are frozen; the evaluation plan carries real retrieval and Task 4 evidence. Section 3.10 lists every deviation from draft 1 with its reason.

---

## 3.1 Architecture overview

The web app talks only to the backend API, and the backend is the single caller of every module, the database and the LLM client. This keeps each module replaceable: adding a feature means adding a module behind a new contract.

```
React SPA (Vite, TypeScript, Tailwind, shadcn/ui; API client generated from openapi.json)
        │  HTTP, bearer token
FastAPI backend (app/api.py → app/services.py; user scoping in app/deps.py)
        │
 ┌──────┴────────────────────────────────────────────────────────┐
 │ Modules: Quiz · Sessions/approval · Elicitation · Retrieval · │
 │ Advisor · Extraction · Aggregation + T06 · Describer          │
 └──────┬───────────────────────────────┬────────────────────────┘
   SQLite (one file)             LLM client interface (common/llm.py)
   incl. embedding vectors        ├─ GroqChatClient (openai/gpt-oss-120b)
                                  └─ FakeChatClient (all tests)
   Local embedder: sentence-transformers (no network at query time)
```

> **Figure.** Redraw the architecture figure from the draft PDF (it showed 4 layers and 8 modules) with the stack above. **Not done in this draft.**

Extraction is the Task 4 module and the only one with a frozen contract and measured evidence. The Elicitation, Advisor and Describer roles are implemented on `main`; their quality has not been evaluated yet. The F3 human review will do that and its results will be reported as preliminary. The Describer is called from `GET /profile`; when the model is not configured or its reply is rejected, the endpoint still returns the scores with a neutral fallback sentence.

## 3.2 Modules and responsibilities

The four LLM roles are separate system prompts called through the same LLM client. What each role is allowed to see is a design decision, not a convenience. Role prompts are loaded through a registry that hashes them, marks them draft or frozen, and gives each role only its own prompt (`advisory/prompt_registry.py`).

| Module | Type | Responsibility | What it sees | Requirements | State on `main` (13 Dec 2026) |
|---|---|---|---|---|---|
| Elicitation | LLM role | Asks open, non-leading questions; consolidates the chat into one decision text and options from the user's words | Profile, relevant past decisions, the current chat | FR-04, FR-05, FR-06 | `advisory/elicitation.py` merged |
| Advisor | LLM role | Describes pattern and tension, ranks options with a justification; never decides | Profile, retrieved decisions, consolidated context and options | FR-12, FR-13, FR-14 | `advisory/advisor.py` merged; prompt still draft |
| Extraction | LLM role | Extracts T01–T05 with evidence and situational factor (Task 4) | The user's own words only, through the whitelisted payload | FR-08, FR-09, FR-10 | Frozen, evaluated |
| Describer | LLM role | Restates trait numbers as a short description, without judging | Trait scores and confidences only | FR-21 | `advisory/describer.py` merged; called from `get_profile` through `roles.ChatDescriber`, with the fallback sentence when the model is off or the reply is rejected; prompt still draft |
| Quiz | Code | Serves the 25 scenarios; converts answers to initial trait values by fixed lookup (anchors 0.1, 0.3, 0.5, 0.7, 0.9), no LLM | Quiz content and the user's answers | FR-02, FR-03 | Merged |
| Retrieval | Code | Finds relevant approved past decisions of one user by embedding similarity | Approved decisions and their vectors | FR-11 | Merged (`retrieval/retrieval.py`) |
| Session manager | Code | Stores sessions and chats; runs pending, approved, rejected and the 7-day reminder; on approval runs extraction and the embedding step | Sessions and chat messages | FR-07, FR-10, FR-15, FR-16, FR-17, FR-24 | Merged (`sessions/state.py`, `sessions/approval.py`) |
| Scores and T06 | Code | Computes current trait scores, confidence and T06 from the append-only history | Approved decisions' observations | FR-18, FR-19, FR-20 | Engine merged (`profiling/`). `get_profile` in `src/decision_mirror/app/services.py` returns one T06 state per trait (T01 to T05) from the engine |
| Accounts | Code | Registers users with an accepted privacy notice, hashes passwords (Argon2), issues and checks bearer tokens | Account rows | FR-01, FR-25 | Merged (`app/auth.py`, `app/deps.py`) |

The dashboard is part of the web app and reads from Scores and T06, the history and the Describer; it holds no logic of its own (FR-22, FR-23).

## 3.3 Data design

The history is the source of truth: trait observations are stored per approved decision (or per quiz answer), and the current scores and T06 are computed from them. If the aggregation rule changes, scores are recomputed without losing data.

**Nine tables in SQLite** (`storage/sqlite_store.py`). The Phase 1 plan said eight; `auth_sessions` was added by the accounts work (D2).

| Table | Content |
|---|---|
| `users` | `user_id`, `created_at`, nullable `password_hash` (Argon2 hash, never the password) |
| `auth_sessions` | Hash of each issued bearer token, owner, expiry |
| `sessions` | One row per decision: name, context paragraph, decision text, options, decision date, approval date, status (pending, approved, rejected), the client time zone and local day it was opened in, when the decision text was consolidated, the chosen option and how it stood against the ranking, `synthetic` flag. The old `advisor_top_choice` flag is retired; `chosen_is_top` carries the same meaning |
| `chat_messages` | The chat inside a session |
| `quiz_responses` | The user's quiz answers, one row per question, with the time each was given |
| `extraction_results` | One row per extracted decision: status, prompt version, prompt SHA-256, model version, validation flags |
| `observations` | Trait scores. Append-only (triggers block UPDATE and DELETE). Each row comes from the quiz or from a decision, never both |
| `decision_embeddings` | One vector per approved decision and model version: 384 float32 numbers as a BLOB, normalised to length 1; SHA-256 of the embedded text |
| `account_deletion_marker` | A flag that an account was deleted; no foreign keys |

All foreign keys use `ON DELETE CASCADE`; dates are ISO UTC text.

- Only approved sessions have an extraction result; a rejected session keeps its chat messages and nothing else.
- Quiz answers produce observations with `source = quiz`, confidence 0.30, and half the weight of a decision observation, so decisions outweigh the quiz as they accumulate.
- The 7-day reminder is derived from session status and decision date, so it needs no table or scheduler. It is computed when the user opens the app.
- The decision date is kept separate from the approval date so late approvals do not distort the trait-over-time plot or the order used for T06.
- **Embeddings are stored in SQLite, in `decision_embeddings`, keyed by decision and model version.** A new model version means new rows, so changing the model never overwrites old vectors. This replaces the "vector index" in draft 1.

> **Figure.** Use the database diagram from `Phase1-Finalize` plus `auth_sessions`.

**Scores, confidence and T06 (as built).** For one trait, each observation has weight `w = confidence × source_weight × situational_weight` (quiz source 0.5; observation with a situational factor 0.5; null scores are dropped). Score is the weighted mean `Σ w·s / W`, and **confidence is `W / (W + k)` with `k = 1.0`**. This is an evidence-quantity weight, not a calibrated probability, and it does not measure whether observations agree; agreement is T06's job. Recency decay is designed but off (`recency_half_life_days` unset). T06 for a trait is `1 − 2 × population standard deviation` of its usable scores (approved, non-null, non-situational), hidden below 4, moderate at 4–7, strong at 8 or more; the shift flag compares the mean of the last 3 usable scores with all earlier ones and fires at a difference of 0.15 or more. Sources: `docs/design/aggregation_policy.md`, `docs/design/t06_policy.md`. Both documents are still marked **PROPOSED**.

## 3.4 Interface contracts

Each module exposes one function behind a documented input and output. The Extraction contract (v1.0) is frozen: `extraction/llm_client.py`, `extraction/pipeline.py`, `schemas/` and `prompts/extraction/` are protected by hashes in `TASK4_MANIFEST.json`. Other contracts are enforced in code through Pydantic models with extra fields rejected.

| Module | Input | Output | Status |
|---|---|---|---|
| Extraction | `decision_id`, `source_type`, `decision_text`, `ontology_version`, `language`; no history | `decision_id`, `extraction_status`, exactly six trait objects (score or null, confidence, evidence quotes, situational factor, context notes); the pipeline adds prompt and model versions | Frozen (Task 4) |
| Elicitation | Profile summary, retrieved past decisions, chat so far | Next question, or a ready signal; on consolidation one decision text and the options from the user's own words, with every quote checked verbatim against the chat | Implemented |
| Retrieval | `user_id`, current context, `k` | Relevant approved decisions with date, text, traits observed and similarity; empty list if none reaches the minimum | Implemented |
| Advisor | Trait scores with confidences, T06, retrieved decisions, context, options | Strict JSON: pattern, tension, ranking of every option exactly once with justification citing only supplied trait or decision ids; validator rejects skipped options, unknown citations and judgment words | Implemented |
| Session manager | Events: create, close, approve, reject, remind | Status and the dates | Implemented, tested |
| Scores and T06 | `user_id` | Score and confidence per trait; T06 per trait with usable count, tier and shift flag | Implemented |
| Describer | Trait scores and confidences only | Short description; validator rejects any number or trait not supplied, judgment words and long text, and forces low-confidence traits to be described as tentative | Module implemented; called from `GET /profile` |
| Quiz | The user's answers | Initial observations with `source = quiz`, confidence 0.30 | Implemented |

**API surface (14 routes in `app/api.py`, contract in `docs/design/openapi.json`).** Every route except register and login requires a bearer token and is scoped to that user by one shared dependency.

> D3 is merged: each endpoint has a success and a failure test in `tests/test_api_endpoints.py`, and `tests/test_day0_contracts.py` checks the exported OpenAPI against a fresh export (it needs the pinned FastAPI version). The frontend has no automated tests, so the screen side of each row is not verified.

| Endpoint | Purpose | Requirements |
|---|---|---|
| `POST /auth/register`, `POST /auth/login` | Create account (with `accepted_privacy_notice`), sign in | FR-01, FR-25 |
| `GET /quiz` | Serve quiz scenarios without the answer key | FR-02 |
| `POST /quiz/answers` | Submit quiz answers, store initial values | FR-02, FR-03 |
| `POST /sessions` | Open a session with a context and options | FR-04 |
| `GET /sessions` | List sessions with name, context, decision and status | FR-07, FR-24 |
| `GET /sessions/{session_id}` | Session details and saved chat | FR-07, FR-24 |
| `POST /sessions/{session_id}/messages` | Send a chat message, receive the next question | FR-05, FR-06 |
| `POST /sessions/{session_id}/advice` | Get the ranked options and the pattern | FR-11 to FR-14 |
| `POST /sessions/{session_id}/approve`, `/reject` | Respond to the decision | FR-15, FR-16 |
| `GET /profile` | Scores with confidence, T06, description | FR-20, FR-21 |
| `GET /profile/history` | Trait values over time, by period | FR-22, FR-23 |
| `DELETE /me` | Delete the user's data, including vectors | NFR-04 |

## 3.5 Technology stack (as built)

| Layer | Choice | Why | Draft 1 said |
|---|---|---|---|
| Backend | Python, FastAPI, Uvicorn | Task 4 pipeline, validators and tests are Python | Same |
| Database | **SQLite**, one file | Small per-user data; no extra service; fits the deadline | PostgreSQL |
| Vector search | **Vectors stored in SQLite as float32 BLOBs; cosine similarity (dot product of normalised vectors) in Python** | One user has dozens of decisions, so comparing a few hundred vectors takes milliseconds. The `find_relevant` contract lets a later move to PostgreSQL with pgvector replace the internals | pgvector in PostgreSQL |
| Embeddings | `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`, local, 384 dimensions; minimum similarity **0.45** | Beat `all-MiniLM-L6-v2` on every ranking metric on the 18-decision test set, and handles Arabic; threshold tuned on the same set (section 3.8) | To be chosen |
| LLM access | LLM client interface; **Groq `openai/gpt-oss-120b`**; temperature 0 for extraction; a fake client for every test | Task 4 evidence exists only for this model and prompt v2.0 | Groq `gpt-oss-20b` (wrong: Task 4 used 120b) |
| Frontend | **React** SPA: Vite, TypeScript, Tailwind, shadcn/ui, generated API client, MSW mock | Evidence highlighting and the session views; the mock let frontend and backend work in parallel | React proposed, Streamlit alternative |
| Authentication | Argon2 password hashes; random bearer tokens, stored hashed, 365-day expiry | Standard; supports per-user isolation (NFR-03) | Password hashing and tokens |
| Reminders | Computed when the user opens the app | Needs no scheduler | Same |
| Testing | pytest; every test uses the fake client; no test calls a real API | Same approach as Task 4 | Same |
| Deployment | **Run locally; no Docker, no PostgreSQL**; HTTP | Time. Cloud hosting is not required for Grad 1 | Docker Compose |

## 3.6 Security and interface design

| Threat | Control (as built) | Requirement | Evidence |
|---|---|---|---|
| Prompt injection inside a decision text | Decision text is treated as data in a JSON payload, never as instructions; injection cases replayed against extraction and chat with fake clients | NFR-05 | `tests/test_injection_replay.py` (3 tests) |
| Hidden fields reaching the LLM | Whitelisted payloads; request bodies reject unknown fields | NFR-05 | `tests/test_contract.py` |
| Malformed LLM output corrupting the profile | Strict schema and semantic validation; failed output is never used; approval leaves the decision flagged for retry | NFR-06 | `tests/test_approval_pipeline.py` |
| One user seeing another's data | Every route uses one shared `get_current_user` dependency; cross-owner access returns 404 | NFR-03 | `tests/test_api_isolation.py`, `tests/test_user_isolation.py` |
| Credentials and keys leaking | Passwords stored as Argon2 hashes; API key in `.env`, never committed; a scan checks tracked files | NFR-05 | `scripts/check_secrets.py`, `tests/test_security_baseline.py` |
| SQL injection | Static test rejects interpolated SQL under `storage/` | NFR-05 | `tests/test_sql_construction_static.py` |
| Data in transit | **Not delivered in Phase 1:** local HTTP. TLS is needed before any non-local deployment | NFR-03 | Deviation, section 3.10 |
| Data at rest | **Not encrypted.** The SQLite file is readable by whoever holds it | NFR-03 | Privacy notice says so |
| Retention of sensitive text | Account deletion removes all the user's rows (sessions, chats, quiz, observations, extractions, vectors, auth sessions) in one transaction | NFR-04 | `tests/test_account_deletion.py` |
| Personal text leaving the system | Decision text goes to Groq; the sign-up notice names the provider, lists what is sent and who can read data, and must be accepted to register | NFR-03, FR-25 | `docs/design/privacy_notice_draft.md`, `tests/test_auth.py` |

Two weaknesses a reviewer should expect to see stated: bearer tokens live for 365 days with no refresh or rotation (`app/auth.py`), which is long for a system holding personal decision text; and the privacy notice is still a *draft*. The D4 security review recorded that an earlier version's "visible only to you" claim conflicted with project-staff and provider access, and asked for the disclosure to be resolved before real participant data is collected.

**Interface design.** Screens as built in `frontend/src/pages`:

| Screen | Content | Requirements |
|---|---|---|
| Sign-up and quiz | Account form with privacy notice, then the 25 quiz scenarios one at a time with progress saved after each answer; initial values at the end | FR-01, FR-02, FR-25 |
| New session and chat | Context and options, the Elicitation conversation, the advice card, approve and reject; closing the page leaves the session pending | FR-04 to FR-06, FR-12 to FR-15 |
| Dashboard | Trait scores with confidence, T06 tier, Describer text, "Not enough decisions yet" state; trait-over-time chart with monthly or yearly toggle; evidence highlighted by trait colour | FR-21 to FR-23 |
| History and reminder | Scrollable list of named sessions; details with saved chat; approve button on pending ones; reminder card after 7 days | FR-16, FR-17, FR-24 |

## 3.7 Requirement traceability

The full table is in `traceability_table.md`. Rule for Gate 4: **every requirement row links to a passing test, or says "not yet verified".** A row never says "verified" for something that has not been run. Test names are taken from the repository; pass status is recorded from the run on a fresh clone at commit `7664fd2` on 12 Dec (864 passed, 2 skipped). Re-run after the last merge.

## 3.8 Evaluation plan and evidence so far

The system uses an LLM and does not train a model, so classical train, validation and test accuracy does not apply to it as a whole. Evaluation combines offline metrics for extraction with human evaluation for the conversational parts. The 13 Task 4 thresholds were written down before the runs and approved by the team lead on 2026-12-09, after the runs; nothing below is a claim of validity.

| Component | What is evaluated | Method | Evidence so far |
|---|---|---|---|
| Extraction | Format validity, scoring accuracy, grounding, situational-factor detection, null handling, edge cases | Offline evaluation on 156 items (quiz gold 125, organic 20, self-authored edge 11): 100 dev and 56 held-out; strict validation, no output corrected; 95% bootstrap intervals | Measured (`results_tables.md`). Narrow evidence: held-out organic has 6 records |
| Retrieval | Whether the relevant past decisions are returned and wrong ones are not | 18 hand-labelled decisions (3 Arabic) and 10 contexts, one labeller; two models compared; threshold sweep 0.20–0.70 | Multilingual model: recall@3 1.0, MRR 0.9375. At 0.45: 8 of 9 relevant returned, 1 wrong returned. Small set; result can move with one or two pairs |
| Elicitation | Whether questions are open and non-leading | Checklist (`question_style_checklist.md`) applied to sampled chats by two reviewers who did not build the role | F3, not done yet |
| Advisor | Explanation quality, consistency with the profile, absence of verdict language | Rubric rating by two reviewers who did not build the role; automatic validator tests | F3, not done yet |
| Describer | Number accuracy, no judgment | Same, plus validator tests | F3, not done yet |
| T06 | Correct tiers, situational exclusion, shift flag | Unit tests on synthetic histories with known answers; shift parameters calibrated on 14 synthetic histories (14/14 agreement at window 3, threshold 0.15) | Tests exist. **The 14/14 is an in-sample fit:** the parameters were chosen on the same 14 histories that score them |
| Latency (NFR-08) | Time for one full role call, including any retry | `scripts/measure_latency.py`, 5 runs per role, `openai/gpt-oss-120b`, 12 Dec 2026, one machine and network | p50 / p95 in ms: next_turn 5,803 / 6,960; consolidate 4,713 / 7,186; advise 18,737 / 26,159; extraction 29,270 / 33,719. 0 retries, 0 failures. **Extraction p95 is over the proposed 30 s**; with 5 runs p95 equals the maximum. **Describer not measured** |
| Whole system | Usefulness and clarity as judged by users | Team trial of 2 to 3 real decisions per person with a short rating form (F4) | Not done yet; results will be reported as preliminary |

The extraction results come from one model on one provider and from quiz answers that are easier than real narratives, so they overstate real-world accuracy; the report says so. Synthetic histories used for tests and demos are labelled as synthetic everywhere.

**Human review of Task 4 evidence.** Two reviewers (Mohamed Ali and Shams) completed a review of 20 flagged trait-level items and agreed on 18 (90.0%), as recorded in `wp5_human_review_summary.md`. That summary documents two limits. In Shams's file, `reviewer_decision` equals `ai_suggested_decision` on 20 of 20 rows, so it shows limited independence from AI-generated suggestions. Mohamed Ali completed his review after inspecting the existing review files, so it was not blind. The summary therefore concludes that the 90.0% agreement cannot be treated as independent human inter-rater reliability. The 90.0% must not be quoted without these limits.

## 3.9 Open decisions

- Whether approved Advisor suggestions carry less weight than decisions the user reached alone (currently no down-weighting; the flag is recorded).
- What the UI does with non-English input.
- Final privacy notice text and whether Phase 1 trials need ethics or supervisor sign-off.
- Whether the Elicitation role may keep seeing the profile (current design) or is limited to the chat, depending on the F3 review of questions.
- Moving the Advisor, Describer and Elicitation prompts from draft to frozen after F3.
- The Grad 2 work plan with an owner per task and the final risk list (required sections, still to be written by the team lead, F6).

## 3.10 Deviations from the original Chapter 3 draft

| # | Draft 1 said | What was built | Reason | Consequence to state in the report |
|---|---|---|---|---|
| 1 | PostgreSQL | SQLite | Deadline; one local file; no service to run | No concurrent multi-user scaling; API uses one thread-bound store behind a lock |
| 2 | pgvector index | float32 vectors in SQLite, search in Python | A user has dozens of decisions; avoids a second service | Search cost grows linearly per user; fine for Phase 1. Moving to pgvector later is behind the same `find_relevant` |
| 3 | Embedding model "to be chosen" | `paraphrase-multilingual-MiniLM-L12-v2`, local, 384 dims, minimum similarity 0.45 | Compared with `all-MiniLM-L6-v2`; best on every metric on 18 decisions and 10 contexts | Threshold is tied to this model and this small set; repeat the sweep if the model changes |
| 4 | Groq `gpt-oss-20b` | Groq `gpt-oss-120b` | All Task 4 evidence was produced with 120b | The 20b figure in draft 1 was wrong; one script still defaults to 20b |
| 5 | Docker Compose | No Docker; run locally | Time | Reproducibility rests on pinned `requirements.txt` and a README; first install downloads PyTorch and the embedding weights |
| 6 | HTTPS between app, API and provider (NFR-03) | Local HTTP between browser and API; HTTPS only to Groq | No deployment in Phase 1 | NFR-03's "encrypted in transit" is **not met** for the app-to-API hop; TLS required before any shared deployment |
| 7 | "Stored with access control" | SQLite file, unencrypted at rest | Time | Anyone with the file can read it; disclosed in the privacy notice |
| 8 | React or Streamlit (open) | React | Better evidence highlighting; accepted a longer schedule | Frontend load rests on two people plus E7 |
| 9 | 7 entities / later 8 tables | 9 tables (adds `decision_embeddings`, `auth_sessions`; `password_hash` column) | Embeddings and login | Update the ER diagram |
| 10 | Quiz "scored against 25-scenario gold set" with an LLM implied | Quiz graded by fixed-anchor lookup, no LLM; test that all 125 answer records match gold | Cheaper, deterministic | Quiz scoring is a lookup, not an AI result |
| 11 | Recency weighting in aggregation | Recency off in v1 | Not needed for Phase 1 | Chapter 1 FR-19 corrected |
| 12 | 24 requirements | 25 (FR-25 privacy notice) | Required by the privacy design | Implemented and traced (`traceability_table.md`) |
| 13 | Auth "token-based sessions" | 365-day bearer tokens, hashed in the database | Simplicity | Long lifetime; no rotation |
| 14 | Extraction contract "to be frozen" | Frozen, hash-checked | Task 4 closed with conditions | Task 4 readiness is "ready with conditions"; the thresholds were written before the runs; the team lead approved them and signed the approval line on 2026-12-09, after the runs (F2) |

---

## Appendix A: source files for this revision

`docs/tasks/task-4-llm-extraction/06_evaluation_report.md` · `docs/design/aggregation_policy.md` · `docs/design/t06_policy.md` · `docs/design/privacy_notice_draft.md` · `docs/design/security_pass_report.md` · `docs/design/latency_table.md` · `docs/design/openapi.json` · `docs/tasks/task-6-roles/retrieval_threshold.md` · `docs/tasks/task-6-roles/retrieval_model_choice.md` · `src/decision_mirror/storage/sqlite_store.py` · `src/decision_mirror/app/api.py` · `src/decision_mirror/app/auth.py` · `requirements.txt`
