# Decision Mirror

Decision Mirror is a research project that turns a person's own account of a decision into a
structured, evidence-supported profile of how they decide, and then reads one decision back to
them in their own terms: what it noticed, the tension it sees, and how the options they listed
compare. It never makes the decision for them.

A person signs up, answers a short reflection, and opens a decision: a context paragraph and the
options they are weighing. The assistant asks questions one at a time, writes a reading when it
has enough, ranks the options against the evidence it was given, and the person approves or
rejects. Approval runs the extraction that feeds the profile; the dashboard and the history screen
show the traits, the evidence behind them, and the decisions that produced them.

Everything the model writes is checked before it reaches the screen: quotes must be the person's
own words, scores must carry evidence, and a reading that breaks a hard rule is never shown.

## Architecture in a few lines

- **One API** (`src/decision_mirror/app/`) — FastAPI, one router file, a service layer, and
  Pydantic schemas. Each request gets its own SQLite connection and its own `ServiceContext`
  (`app/context.py`), so two requests work at the same time.
- **One gateway for every model call** (`common/gateway.py`) — Cloudflare Workers AI first, Groq
  as the fallback, a per-role provider order, cooldowns on quota, and a one-retry fallback when a
  provider refuses JSON mode.
- **Four roles, four prompts** (`advisory/`) — Elicitation asks, the Advisor writes the reading,
  the Ranker ranks the options, the Describer writes the profile paragraph. Prompts are versioned
  files with a registry and a recorded SHA-256.
- **Extraction** (`extraction/`, `sessions/approval.py`) — approval runs the extraction prompt,
  validates it, drops any quote that is not verbatim, and stores one observation per trait.
- **The profile** (`profiling/`) — trait scores from weighted observations, T06 self-consistency,
  and a written paragraph stored at approval.
- **The frontend** (`frontend/`) — React and Vite, one screen per step of the journey, with
  `openapi-typescript` types generated from the API's own schema.

The full walkthrough, with a diagram and the file for each flow, is section 18 of
[docs/PROJECT_GUIDE.md](./docs/PROJECT_GUIDE.md#18-the-running-application-architecture-and-flows).

## Setup

From the repository root, create and activate a virtual environment, then install the pinned dependencies:

```bat
python -m venv .venv
.venv\Scripts\activate.bat
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m pip install -e .
if not exist .env copy .env.example .env
```

Set the model provider keys in `.env` before running any code that calls a
model. Every model call goes through one gateway,
`src/decision_mirror/common/gateway.py`, which tries **Cloudflare Workers AI**
first and falls back to **Groq**, in the order set by `LLM_PROVIDER_ORDER`
(default `cloudflare,groq`). Both serve the same model, `gpt-oss-120b`:
`@cf/openai/gpt-oss-120b` on Cloudflare and `openai/gpt-oss-120b` on Groq. Fill
`CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_API_TOKEN`, or `GROQ_API_KEY`, or both.
A provider whose keys are empty is skipped with one warning at startup; if
neither is configured the assistant answers with an honest "unavailable"
message. **Your text may be sent to either provider**; the Privacy Notice in
the app says so, and so does `.env.example`. Do not commit `.env`.

## Run it from scratch on Windows

Everything below is Windows `cmd` from the repository root. Python 3.10 or newer and Node 18 or
newer are assumed to be installed.

```bat
git clone https://github.com/z3yad30/Decision-Mirror.git
cd Decision-Mirror
python -m venv .venv
.venv\Scripts\activate.bat
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m pip install -e .
if not exist .env copy .env.example .env
```

Open `.env` and fill at least one provider (see the table below). Then start the API:

```bat
.venv\Scripts\activate.bat
python -m uvicorn decision_mirror.app.api:app --port 8000
```

There is **no separate migrate step**. The SQLite store creates the schema on first open and
applies its own migrations to an existing database (`src/decision_mirror/storage/sqlite_store.py`).
The database lives in `data/database/decision_mirror.sqlite3`; set `DM_DATABASE_PATH` to put it
elsewhere. Deleting that file gives a clean slate. The next section explains the schema versions
and the backup the app takes before it upgrades a file.

Then the frontend, in a second window:

```bat
cd frontend
npm install
npm run generate:api
npm run dev
```

Open http://localhost:5173. The frontend talks to the API at `http://127.0.0.1:8000` unless
`VITE_API_BASE_URL` says otherwise; there is no mock fallback, so if the API is down the app says
so instead of inventing data. `set VITE_USE_MOCK=true` before `npm run dev` runs the screens on
made-up data, and the app says that too.

Check it is alive:

```bat
curl http://127.0.0.1:8000/quiz
```

An unauthenticated `401` is a healthy answer: it means the API is up.

### Provider settings

| variable | what it does |
| --- | --- |
| `CLOUDFLARE_ACCOUNT_ID` | Cloudflare account id, needed for Workers AI |
| `CLOUDFLARE_API_TOKEN` | token with the Workers AI permission |
| `CLOUDFLARE_MODEL` | Workers AI model id (default `@cf/openai/gpt-oss-120b`) |
| `GROQ_API_KEY` | Groq key, the fallback provider |
| `GROQ_MODEL` | Groq model id (default `openai/gpt-oss-120b`) |
| `LLM_PROVIDER_ORDER` | the order providers are tried in (default `cloudflare,groq`) |
| `LLM_PROVIDER_ORDER_<ROLE>` | the order for one role: `EXTRACTION`, `ELICITATION`, `ADVISOR`, `RANKER`, `DESCRIBER` |
| `LLM_REASONING_EFFORT_<ROLE>` | `low`, `medium` or `high` for one role, when the provider takes it |

`LLM_PROVIDER_ORDER_<ROLE>` wins over `LLM_PROVIDER_ORDER`, which wins over the
built-in order (extraction tries Groq first; every chat role tries Cloudflare
first). Set them in the shell on Windows:

```bat
set LLM_PROVIDER_ORDER=groq,cloudflare
set LLM_PROVIDER_ORDER_ADVISOR=groq
set LLM_REASONING_EFFORT_RANKER=high
```

In PowerShell: `$env:LLM_PROVIDER_ORDER="groq,cloudflare"`. On macOS or Linux:
`export LLM_PROVIDER_ORDER=groq,cloudflare`.

### When both providers are out of quota

The Cloudflare Workers AI free tier gives **10,000 Neurons per day**, and Groq's
free tier has its own daily limit. When both are out, the app does not pretend
to work: the endpoint answers **503** with a plain sentence ("The assistant is
unavailable; retry"), a `Retry-After: 5` header, and nothing saved. The reading
step degrades instead of failing: if the ranking cannot be written, the reading
is still returned with `ranking_status: "failed"`. Quota is not retried
immediately: the provider rests until the reset time it reports, or until the
next UTC midnight when it reports none.

The app keeps its SQLite database in `data/database/decision_mirror.sqlite3`.
The folder is created on first use and `data/database/.gitignore` keeps the
database files out of git, so a local database never shows up as an untracked
file. Point `DM_DATABASE_PATH` somewhere else to use a different file.

### Sign-in limits and sessions

Failed sign-ins are counted per email address and per client address in a sliding window kept in
the database, so the limit holds with several workers. Over the limit the API answers `429` with a
`Retry-After` header, and an unknown address is counted exactly like a known one. A sign-in ends
after `AUTH_TOKEN_HOURS` hours without a request and never lasts longer than
`AUTH_TOKEN_MAX_HOURS` after the login; both are set in `.env` (see `.env.example`). A request that
meets an ended session gets `401`, and the app asks the person to sign in again.

One worker is the supported default. The guarantees above also hold with several: the approval
transition is a compare-and-set, and a database that stays locked past its busy timeout answers
`503` with `Retry-After` instead of failing.

### Database versions, backups and `db_info.py`

The database carries its own schema version in its header (`PRAGMA user_version`), so a file can
say which build wrote it. This build writes version **1**.

- **A newer file is never touched.** Opening a database whose version is higher than this build
  knows stops with "this database was written by a newer version of Decision Mirror" and changes
  nothing. Use the newer build, or point `DM_DATABASE_PATH` at another file.
- **A backup is taken before the first upgrade.** The first time this build opens an older file it
  copies it once to `<name>.bak-v<old version>` next to the database (for example
  `decision_mirror.sqlite3.bak-v0`) and then upgrades the file. An existing backup is never
  overwritten, so the oldest copy stays the safest one.
- **One transaction per upgrade.** The schema changes and the version bump are saved together, so a
  migration that fails leaves the file exactly as it was.
- **Look before you upgrade.** `scripts\db_info.py` reads a database without writing to it and
  prints the version in the file, every table's columns, how many rows each table holds, and which
  timestamp shapes each timestamp column contains. It prints no text the person wrote.

Inspect your own database before and after an upgrade (Windows `cmd`):

```bat
.venv\Scripts\activate.bat
python scripts\db_info.py data\database\decision_mirror.sqlite3
```

Copy the file first if you want your own copy as well:

```bat
copy data\database\decision_mirror.sqlite3 data\database\decision_mirror.copy.sqlite3
```

## Repository layout

See [file_structure.txt](./file_structure.txt) for the generated repository tree.
For a complete onboarding and handoff, see the [project guide](./docs/PROJECT_GUIDE.md).

## Available commands

Regenerate the tree:

```bat
python scripts/update_file_structure.py
```

Run the test suite:

```bat
pytest -q
```

## Day 0 application contracts

The API is in `src/decision_mirror/app/api.py`. Request and response models
are in `src/decision_mirror/app/schemas.py`, and the exported contract is
`docs/design/openapi.json`. Every route needs a bearer token except register
and login; the chat, advice and description routes answer 503 when no model
client is configured.

| Method | Route |
|---|---|
| POST | `/auth/register` |
| POST | `/auth/login` |
| POST | `/quiz/answers` |
| POST | `/sessions` |
| POST | `/sessions/{session_id}/opening` |
| POST | `/sessions/{session_id}/messages` |
| POST | `/sessions/{session_id}/advice` |
| POST | `/sessions/{session_id}/approve` |
| POST | `/sessions/{session_id}/reject` |
| GET | `/sessions` |
| GET | `/sessions/{session_id}` |
| GET | `/profile` |
| GET | `/profile/history` |
| DELETE | `/me` |

The service interface in `src/decision_mirror/app/services.py` is:

```text
register(request: RegisterRequest) -> AuthResponse
login(email: str, password: str) -> AuthResponse
submit_quiz(user_id: str, request: QuizSubmissionRequest) -> QuizSubmissionResponse
open_session(user_id: str, request: OpenSessionRequest) -> SessionDetailResponse
open_conversation(user_id: str, session_id: str) -> SessionDetailResponse
send_message(user_id: str, session_id: str, request: SendMessageRequest) -> ChatResponse
get_advice(user_id: str, session_id: str) -> AdviceResponse
approve(user_id: str, session_id: str, request: ApproveRequest) -> SessionActionResponse
reject(user_id: str, session_id: str, request: RejectRequest) -> SessionActionResponse
list_sessions(user_id: str) -> SessionListResponse
get_session(user_id: str, session_id: str) -> SessionDetailResponse
get_profile(user_id: str) -> ProfileResponse
get_history(user_id: str, period: HistoryPeriod) -> HistoryResponse
delete_account(user_id: str, request: DeleteAccountRequest) -> DeleteAccountResponse
```

Task 6 status: B5 approval pipeline and B6 `get_profile` are implemented on
the `ahmedosamaahmed2005-hash/b5-b6-approval-profile` branch.

T01–T05 profile scores and confidence are computed from stored observations
using the configured aggregation policy. For traits with no decision
observations, the score is retained and the API returns null confidence so the
UI can show “Not enough decisions yet”. T06 is returned as one state per trait,
for T01 to T05, computed from the stored history as `docs/design/t06_policy.md`
defines it.

Export or check the OpenAPI contract from the repository root:

```bat
python scripts/export_openapi.py
python scripts/export_openapi.py --check
```

Regenerate the frontend API client:

```bat
cd frontend
npm run generate:api
```

Run the frontend:

```bat
cd frontend
npm run dev
```

The dev server talks to the real API. Start the API first; the frontend looks
for it at `http://127.0.0.1:8000` unless `VITE_API_BASE_URL` says otherwise.
There is no mock fallback: if the API is not answering, the app says so in a
banner at the bottom of the screen instead of showing made-up data.

```bat
# terminal 1, from the repository root
.venv\Scripts\activate.bat
python -m uvicorn decision_mirror.app.api:app --port 8000
```

```bat
# terminal 2, from the frontend folder
cd frontend
npm run dev
```

Set `VITE_API_BASE_URL` in the same shell if the API lives somewhere else:

```bat
set VITE_API_BASE_URL=http://127.0.0.1:8000
```

Fixtures are opt-in for frontend work without a backend. Everything is made up
in that mode, and the app says so:

```bat
set VITE_USE_MOCK=true
npm run dev
```

The API allows the Vite dev origin (`http://localhost:5173`) by default; set
`DM_CORS_ORIGINS` to a comma-separated list if the frontend runs elsewhere.

## Walk through the app

With both processes running, open http://localhost:5173 and follow the journey:

1. **Sign up** (`/signup`): email, a password of 8-128 characters, read the
   privacy notice, tick the agreement box and choose *Create Account*. The
   access token is kept in the browser and every later request carries it.
   A first visit opens here; after that the app opens on sign-in.
2. **Reflection** (`/quiz`): 25 questions, one per screen, with progress saved
   locally. *Complete reflection* stores every answer on the server and shows
   one observation per answered question, with the count stated above them.
3. **Two ways on**: *See my profile* opens `/dashboard`; *Start a decision
   session* opens `/sessions/new`. The profile is never behind the chat.
4. **Start a session** (`/sessions/new`): describe the situation, add at least
   two options and submit. The assistant writes the first message from that
   context, so the conversation opens with its question, not with yours.
5. **Conversation** (`/sessions/<session id>`): reply to the interviewer;
   *Get Advice* returns the advice card with the ranked options. Every message
   is stored on the server, so closing the tab and coming back keeps it.
6. **Approve or reject**: the decision changes status, and an approved decision
   feeds the profile.
7. **Dashboard** (`/dashboard`) and **History** (`/history`): traits,
   confidence, the trait timeline and evidence quotes; every session with its
   saved conversation, and a link back into any session that is not finished.
   Both are in the header on every signed-in screen.

A returning user signs in at `/login`; *Sign out* clears the token and returns
to sign-in, not to sign-up. A visitor without a token is sent to sign-in, and a
signed-in user who has not finished the reflection is sent to the quiz.

## Run the tests

Backend, from the repository root with the virtual environment active:

```bat
pytest -q
```

Frontend type check plus production build, from the `frontend` folder:

```bat
npm run build
```

Build the frontend:

```bat
cd frontend
npm run build
```

Run the test suite from the repository root:

```bat
pytest -q
```

The planned model-client retry/backoff module name is
`src/decision_mirror/common/llm_retry.py`; it is not implemented yet.

## Running extraction

Activate `.venv`, configure `GROQ_API_KEY` in `.env`, and repeat each command
until it prints `RUN COMPLETE`. The runner handles at most 10 items per
invocation and resumes from saved progress:

```bat
python scripts/run_extraction.py --prompt v2.0 --model openai/gpt-oss-120b --set all --split dev
```

`v2.0` is the frozen prompt selected for evaluation. `v2.1` remains a rejected
draft: its dev organic situational-factor recall was 66.7%, below the proposed
80.0% threshold. Do not use v2.1 as the final prompt. The stored v2.0 held-out
run is reproduced offline in the final Task 4 report.
The runner rejects draft prompts for `--split heldout` and `--split all`,
including `--dry-run` and `--new-run`; `--status` remains available for
existing runs.

To run a new held-out extraction (API call; do not use to reproduce the stored
evaluation):

```bat
python scripts/run_extraction.py --prompt v2.0 --model openai/gpt-oss-120b --set all --split heldout --batch-size 10
```

The held-out split contains 56 items, so repeat the command until `RUN COMPLETE`
(six invocations: five batches of 10 and one batch of 6).

Check progress without an API call or preview the next batch with
`--status` or `--dry-run`:

```bat
python scripts/run_extraction.py --prompt v2.0 --model openai/gpt-oss-120b --set all --split dev --status
python scripts/run_extraction.py --prompt v2.0 --model openai/gpt-oss-120b --set all --split dev --dry-run
```

Quota stops exit with code 3; rerun the same command later to resume. Full setup,
per-set invocation counts, retry behavior, and output locations are in
[`how_to_run.md`](./docs/tasks/task-4-llm-extraction/how_to_run.md).

## Evaluating a run

Evaluate saved responses offline (no API calls), then compare two runs on their
common items:

```bat
python scripts/evaluate_run.py --run-id <run_id>
python scripts/compare_runs.py <run_a> <run_b>
```

Reports are written under `evaluation/results/<run_id>/` and paired comparisons
under `evaluation/comparisons/`. Evaluation methodology, metric formulas,
error taxonomy, and proposed readiness thresholds are documented in
[`04_evaluation_method.md`](./docs/tasks/task-4-llm-extraction/04_evaluation_method.md).
New extraction runs also write schema-shaped pipeline envelopes to
`evaluation/runs/<run_id>/result_envelopes.jsonl`; the verbatim
`raw_responses.jsonl` evidence format is unchanged. For post-hoc analyses of
the three saved runs, without API calls or changes to headline metrics, run:

```bat
python scripts/evaluate_supplementary.py
```

The supplementary outputs are labeled post-hoc and include non-target quiz
scoring diagnostics, factor category agreement, quote-normalizer comparison,
and question-cluster bootstrap results. Human review is completed by two
reviewers (Mohamed Ali, Shams) on 20 items with 90% agreement; independence
limits are documented in
[`wp5_human_review_summary.md`](./docs/tasks/task-5-profile-engine/notes/wp5_human_review_summary.md).
The frozen `cross_review.csv` remains untouched with its original `PENDING`
status and is under
[`human_review/`](./docs/tasks/task-4-llm-extraction/human_review/README.md).
Quiz gold labels only the target trait, so non-target scoring is descriptive
(not an error rate), and quiz non-target traits plus T06 are unassessed against
gold. Factor precision, recall, and category agreement remain separate; the
cluster intervals use only 15 dev / 10 held-out question clusters and are not
stable estimates.

## Final Task 4 evaluation and reproduction

Task 4 implements frozen v1.0 extraction contracts, a versioned prompt, a
resumable API runner, offline validation and metrics, and the evaluation
handoff. **v2.0 is the frozen final prompt**; cite model
`gpt-oss-120b` (Cloudflare Workers AI primary, Groq fallback) and prompt SHA-256
`6f93b33da4bf2193641bb47156b1ca090a84f86f718e69085513aae4e6d280d7`.
Quiz target exact-band accuracy was 67.1% dev / 65.2% held-out; MAE was
0.073 / 0.069. Organic situational-factor recall was 100% in each split, but
the held-out result comes from only six organic records and is not statistically
meaningful. Edge-case pass rate was 83.0% on dev only; there are no held-out
edge cases. The readiness decision is **Ready with conditions**, not
unconditional validation.

See the reproducible tables, limitations, criteria, examples, and approval line
in the [Task 4 evaluation report](./docs/tasks/task-4-llm-extraction/06_evaluation_report.md)
and the [profile-aggregation handoff](./docs/tasks/task-4-llm-extraction/07_handoff_to_profile_aggregation.md).
The report's reproduction section gives the exact fresh-clone commands; the
core offline evaluation commands are:

```bat
python scripts/evaluate_run.py --run-id v2.0__openai-gpt-oss-120b__all-dev__5825600d
python scripts/evaluate_run.py --run-id v2.0__openai-gpt-oss-120b__all-heldout__5825600d
python scripts/build_task4_report.py
```

The manifest [`TASK4_MANIFEST.json`](./docs/tasks/task-4-llm-extraction/TASK4_MANIFEST.json)
freezes SHA-256 hashes for the contracts, prompt, datasets, saved runs,
metrics, and post-hoc analysis sources/outputs. The final report preserves its
original headline numbers and adds a separately labeled post-freeze
supplementary addendum. No API key is needed for this reproduction.

## Task 5 progress

- [x] WP4a Omar reference scenario (Zeyad)
- [x] WP4b T06 policy (Zeyad)
- [x] WP4c T06 engine and tests (Zeyad)
- [x] WP3 Aggregation: policy, oracle fixtures, engine, and tests (Mohamed Abdelhakam)
- [x] WP1 Shared models and configuration (Habiba)
- [x] WP2 Storage layer: design and SQLite implementation (Ahmed Osama)
- [x] WP6 Quiz module: client-safe content, server-side key, and fixed-anchor scoring (Shams)
- [x] WP7 Security and privacy: Wave 1 baseline, notice, secret scanner, and Wave 2 isolation tests (Mohamed Esawy)
- [x] WP5 Session state machine (Mohamed Ali); pending/approved/rejected transitions and reminder boundary implemented
- [x] WP8 Synthetic data generator and labelling guard (Roney)
- [x] WP5 Human evidence review (Mohamed Ali and Shams); completed by two reviewers on 20 items, 90% agreement, with independence limits documented in the WP5 summary

### Task 5 commands

```bat
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\python.exe scripts\make_synthetic_users.py --seed 42
.venv\Scripts\python.exe scripts\build_quiz_content.py
.venv\Scripts\python.exe scripts\check_secrets.py
.venv\Scripts\python.exe -m pytest -q tests/test_gate1_profile_engine.py
```

### Task 5 repository layout

- `src/decision_mirror/common/`: strict domain models, settings, and synthetic data.
- `src/decision_mirror/storage/`: repository interfaces and SQLite persistence.
- `src/decision_mirror/profiling/`: T01-T05 aggregation and T06 self-consistency.
- `src/decision_mirror/sessions/`: pending/approved/rejected lifecycle and reminders.
- `src/decision_mirror/quiz/`: client-safe quiz content and server-side answer scoring.

Task 5 settings are proposed overrides from environment variables:
`DM_T06_MIN_USABLE`, `DM_T06_STRONG_AT`, `DM_REMINDER_DAYS`,
`DM_SITUATIONAL_WEIGHT`, `DM_QUIZ_WEIGHT`, `DM_QUIZ_CONFIDENCE`,
`DM_CONFIDENCE_K`, `DM_RECENCY_HALF_LIFE_DAYS`, `DM_SHIFT_WINDOW`,
and `DM_SHIFT_THRESHOLD`. `.env.example` lists these names without secrets.

## Role samples (F3)

F3 is the human evaluation of the Elicitation, Advisor and Describer roles:
15 to 20 outputs per role, generated with the real model from synthetic and
real sessions, in batches that resume where the provider's limit stopped them.

```bat
python scripts/generate_role_samples.py --status
python scripts/generate_role_samples.py --role all --source synthetic --dry-run
python scripts/generate_role_samples.py --role all --source synthetic --batch-size 5
```

Repeat the last command until each run prints `RUN COMPLETE`; a quota stop
exits with code 3 and the same command continues. Real sessions are read from a
database the app wrote (`--source real --db <path>`), and `--fake` runs the
whole pipeline offline with no key. What a sample is, the review sheet, and the
known limits are in [`evaluation/roles/README.md`](./evaluation/roles/README.md).

## Data

- `data/gold/` contains the supplied 125-record quiz gold file (unchanged), the
  20-record organic transcription from Ontology §9, and self-authored
  behavior-only edge cases. Dataset provenance, limitations, and ambiguity
  notes are documented in
  [`gold_data.md`](./docs/tasks/task-4-llm-extraction/gold_data.md).
- `data/processed/` contains the fixed seed-42 split, the unified evaluation
  set, and its SHA-256 manifest. Rebuild the evaluation set and manifest with:

  ```bat
  python scripts/build_eval_set.py
  ```

  The split must not be changed after an API run begins.

## Contracts

Task 4's frozen contracts are in [`schemas/`](./schemas/):
[`extraction_input.schema.json`](./schemas/extraction_input.schema.json),
[`extraction_output.schema.json`](./schemas/extraction_output.schema.json), and
[`extraction_result.schema.json`](./schemas/extraction_result.schema.json).
The field tables, semantic rules, and malformed-output policy are documented in
[`01_input_spec.md`](./docs/tasks/task-4-llm-extraction/01_input_spec.md) and
[`02_output_spec.md`](./docs/tasks/task-4-llm-extraction/02_output_spec.md).
Validate a JSON instance against a schema with:

```bat
python -c "import json, jsonschema; jsonschema.validate(json.load(open(r'payload.json', encoding='utf-8')), json.load(open(r'schemas/extraction_input.schema.json', encoding='utf-8')))"
```

The example fixture sets are validated together with the schemas and semantic
rules by `pytest -q`.

## Prompts

Extraction prompt versions and their SHA-256 hashes are listed in
[`prompts/extraction/registry.json`](./prompts/extraction/registry.json).
`load_prompt(version)` returns the prompt text and its calculated hash; frozen
versions are hash-verified, and legacy versions require an explicit
`allow_legacy=True`. `v2.0` is frozen and selected; `v2.1` is an unselected
draft after its dev comparison failed the proposed situational-factor recall
threshold.

Never edit a frozen prompt in place. Create a new version, register its
parentage and hash, and explain the change in
[`CHANGELOG.md`](./prompts/extraction/CHANGELOG.md). Legacy prompts are
archived for provenance and are not used for official evaluation.

## Task 4 status

- [x] Prompt 1: environment, scaffold, source archive, and team review.
- [x] Prompt 2: frozen input/output contracts, validators, examples, and tests.
- [x] Prompt 3: gold datasets, edge cases, fixed split, and unified evaluation set.
- [x] Prompt 4: versioned extraction prompt, registry, leakage tests, and review checklist.
- [x] Prompt 5: resumable, rate-limit-safe extraction runner and run documentation.
- [x] Prompt 6: offline evaluation metrics, error taxonomy, paired comparison, and readiness criteria.
- [x] Prompt 7: dev-split error analysis, evidence-based v2.1 draft revision, and paired v2.0/v2.1 dev comparison.
- [x] Prompt 8: final evaluation report, conditional readiness decision, reproducibility freeze, and profile-aggregation handoff.

**Task 4 status:** Complete for a guarded downstream pilot, with conditions.
Completed by two reviewers (Mohamed Ali and Shams) on 20 items with 90%
agreement (18/20); independence limits are documented in the WP5 summary.
Team-lead approval is recorded in the report on 2026-12-09.
