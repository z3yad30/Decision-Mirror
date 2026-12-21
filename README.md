# Decision Mirror

Decision Mirror turns a person's own account of a decision into a structured, evidence-supported
profile of how they decide, then reads one decision back to them in their own terms: what it
noticed, the tension it sees, and how the options they listed compare. It never makes the decision
for them.

Everything the model writes is checked before it reaches the screen: a quote must be the person's
own words, a score must carry evidence, and a reading that breaks a hard rule is never shown.

## Run it from scratch on Windows

Everything below is Windows `cmd`. Python 3.10 or newer and Node 18 or newer must be installed.
This is the only setup path in this file; `docs/PROJECT_GUIDE.md` covers the rest of the project.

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

Open `.env` and fill in at least one model provider from the table below. Then start the API:

```bat
python -m uvicorn decision_mirror.app.api:app --port 8000
```

In a second window, start the frontend:

```bat
cd frontend
npm install
npm run generate:api
npm run dev
```

Open http://localhost:5173 and sign up. That is the whole setup. There is **no separate migrate
step**: the SQLite store creates its schema on first open and upgrades an older file by itself.
The frontend talks to `http://127.0.0.1:8000` unless `VITE_API_BASE_URL` says otherwise, and there
is no mock fallback: if the API is down, the app says so in a banner instead of showing made-up
data. `set VITE_USE_MOCK=true` before `npm run dev` runs the screens on fixtures, and the app says
that too.

Check that the API answers (an unauthenticated `401` is a healthy answer):

```bat
curl http://127.0.0.1:8000/quiz
```

Run the tests, from the repository root with the virtual environment active:

```bat
pytest -q
```

And the frontend type check and production build:

```bat
cd frontend
npm run build
```

### Provider settings

Every model call goes through one gateway, `src/decision_mirror/common/gateway.py`, which tries
**Cloudflare Workers AI** first and falls back to **Groq**, in the order `LLM_PROVIDER_ORDER`
sets (default `cloudflare,groq`). Both serve the same model, `gpt-oss-120b`:
`@cf/openai/gpt-oss-120b` on Cloudflare and `openai/gpt-oss-120b` on Groq.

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

`LLM_PROVIDER_ORDER_<ROLE>` wins over `LLM_PROVIDER_ORDER`, which wins over the built-in order
(extraction tries Groq first; every chat role tries Cloudflare first). Set them in the shell:

```bat
set LLM_PROVIDER_ORDER=groq,cloudflare
set LLM_PROVIDER_ORDER_ADVISOR=groq
set LLM_REASONING_EFFORT_RANKER=high
```

A provider whose keys are empty is skipped with one warning at startup; if neither is configured
the assistant answers with an honest "unavailable" message. **Your text may be sent to either
provider**; the Privacy Notice in the app says so, and so does `.env.example`. Do not commit
`.env`.

When both providers are out of quota (Cloudflare's free tier is 10,000 Neurons per day, Groq's is
its own daily limit) the app does not pretend to work: the endpoint answers **503** with a plain
sentence, a `Retry-After: 5` header, and nothing saved. The reading step degrades instead of
failing: if the ranking cannot be written, the reading is still returned with
`ranking_status: "failed"`. A provider that reports a reset time rests until then, or until the
next UTC midnight when it reports none.

### The database

The app keeps its SQLite file in `data/database/decision_mirror.sqlite3`. The folder is created on
first use and `data/database/.gitignore` keeps the files out of git. Set `DM_DATABASE_PATH` to use
a different file, and delete the file for a clean slate.

The file carries its own schema version in its header (`PRAGMA user_version`); this build writes
version **9**.

- **A newer file is never touched.** Opening a database whose version is higher than this build
  knows stops with "this database was written by a newer version of Decision Mirror" and changes
  nothing. Use the newer build, or point `DM_DATABASE_PATH` at another file.
- **A backup is taken before the first upgrade.** The first time this build opens an older file it
  copies it once to `<name>.bak-v<old version>` next to it (for example
  `decision_mirror.sqlite3.bak-v0`) and then upgrades the file. An existing backup is never
  overwritten, so the oldest copy stays the safest one.
- **One transaction per upgrade.** The schema changes and the version bump are saved together, so a
  migration that fails leaves the file exactly as it was.
- **Look before you upgrade.** `scripts\db_info.py` reads a database without writing to it and
  prints the version in the file, every table's columns, the row counts, and which timestamp shapes
  each timestamp column contains. It prints no text the person wrote.

```bat
python scripts\db_info.py data\database\decision_mirror.sqlite3
```

Copy the file first if you want your own copy as well:

```bat
copy data\database\decision_mirror.sqlite3 data\database\decision_mirror.copy.sqlite3
```

Failed sign-ins are counted per email address and per client address in a sliding window kept in
the database, so the limit holds with several workers. Over the limit the API answers `429` with a
`Retry-After` header, and an unknown address is counted exactly like a known one. A sign-in ends
after `AUTH_TOKEN_HOURS` hours without a request and never lasts longer than `AUTH_TOKEN_MAX_HOURS`
after the login; both are set in `.env`. One worker is the supported default; the guarantees above
also hold with several, because the approval transition is a compare-and-set and a database that
stays locked past its busy timeout answers `503` with `Retry-After` instead of failing.

## What it does

One person, one journey:

1. **Sign up** with an email and a password, having read the privacy notice.
2. **Answer the reflection**: 25 questions, one per screen, scored on the server. They give the
   profile a starting point before any decision exists.
3. **Open a decision**: a paragraph about the situation and the options being weighed. The app
   records the person's own time zone and the local day, so a decision taken after midnight
   belongs to the day they lived.
4. **Talk it through**: the assistant asks one question at a time, then writes a reading, ranks the
   options against the evidence it was given, and names the condition it cannot resolve.
5. **Approve or reject**. Approval runs the extraction that turns the decision into per-trait
   observations with verbatim quotes; rejection stores nothing but the outcome.
6. **Read the profile**: trait scores with confidence, self-consistency per trait, a written
   paragraph, a timeline over the days the decisions happened, and the quotes behind every number.
   The history screen keeps every session with its saved conversation.

Four model roles, four versioned prompts: **Elicitation** asks the questions, **Advisor** writes
the reading, **Ranker** orders the options, **Describer** writes the profile paragraph.
**Extraction** is a fifth, separate prompt that runs at approval and never writes anything the
person sees.

The stack: Python 3.10+ with FastAPI, Pydantic and SQLite on the server; React 18 with Vite and
TypeScript in `frontend/`, with its API types generated from the API's own OpenAPI schema. No
external service is needed to run it, and no model is called by the test suite.

## The map

The whole application in one picture. §2 of the
[project guide](./docs/PROJECT_GUIDE.md#2-the-architecture-at-a-glance) is the same map, and the
eight flows beside it, one diagram each.

```mermaid
flowchart TB
  subgraph Browser["Browser - frontend/ (React + Vite)"]
    Intro[Intro] --> SignUp[SignUp] --> Quiz[Quiz] --> NewSession[NewSession]
    NewSession --> Chat["Chat: questions, reading, approve"]
    Chat --> Dashboard["Dashboard: profile, traits, evidence"]
    Chat --> History["History: sessions, readings, choices"]
  end

  subgraph API["API - src/decision_mirror/app"]
    Router["api.py: routes and error mapping"]
    Deps["deps.py: bearer token"]
    Ctx["context.py: ServiceContext per request"]
    Svc["services.py: the flows"]
    Roles["roles.py: ChatElicitation, ChatAdvisor, ChatRanker, ChatDescriber"]
  end

  subgraph Core["Core - src/decision_mirror"]
    Elicit["advisory/elicitation.py"]
    Advice["advisory/advisor.py"]
    Rank["advisory/ranker.py"]
    Desc["advisory/describer.py"]
    Pipe["sessions/approval.py: ApprovalPipeline"]
    Extract["extraction/: prompt, validation, verbatim"]
    Prof["profiling/: aggregation, T06, description"]
  end

  subgraph Infra["Shared"]
    GW["common/gateway.py: providers, failover, cooldown"]
    JSON["common/json_reply.py: one tolerant reader"]
    Store["storage/sqlite_store.py: SQLite, one connection per request"]
    Embed["retrieval/embedder.py: one model per process"]
  end

  Browser -- "HTTP + bearer token" --> Router
  Router --> Deps --> Ctx --> Svc
  Svc --> Roles
  Roles --> Elicit
  Roles --> Advice
  Roles --> Rank
  Roles --> Desc
  Roles --> GW
  Roles --> JSON
  Svc --> Pipe
  Pipe --> Extract
  Extract --> Store
  Svc --> Prof
  Prof --> Store
  Svc --> Embed
  Pipe --> Embed
  Store --> DB[("SQLite: data/database/decision_mirror.sqlite3")]
```

## Where the details are

[`docs/PROJECT_GUIDE.md`](./docs/PROJECT_GUIDE.md) is the reference for everything below: the data
flow end to end, every flow drawn as a diagram (§18), the file-by-file inventory, the contracts,
the prompts, the evaluation method, the invariants, and the troubleshooting list.
[`file_structure.txt`](./file_structure.txt) is the generated repository tree.

## Available commands

Every command runs from the repository root with `.venv` active unless it says otherwise.

| Command | What it does |
| --- | --- |
| `pytest -q` | The offline test suite. Every model is a fake; nothing reaches a network. |
| `python scripts\export_openapi.py` | Writes `docs/design/openapi.json`; `--check` fails if it is stale. |
| `cd frontend` then `npm run generate:api` | Regenerates the frontend's API types from that schema. |
| `python scripts\update_file_structure.py` | Regenerates `file_structure.txt`. |
| `python scripts\db_info.py <path>` | Reads a database without writing to it: version, columns, counts, timestamp shapes. |
| `python scripts\check_secrets.py` | Fails if a tracked file looks like it holds a credential. |
| `python scripts\build_eval_set.py` | Rebuilds the evaluation set and its SHA-256 manifest from gold. |
| `python scripts\run_extraction.py ...` | Runs the extraction prompt against the model, resumably. |
| `python scripts\evaluate_run.py --run-id <id>` | Scores a saved run offline. |
| `python scripts\compare_runs.py <a> <b>` | Paired comparison of two runs on their common items. |
| `python scripts\evaluate_supplementary.py` | Post-hoc analyses of the saved runs, labelled as post-hoc. |
| `python scripts\build_task4_report.py` | Rebuilds the Task 4 report tables from the saved results. |
| `python scripts\generate_role_samples.py ...` | Generates the F3 role samples for human review. |
| `python scripts\make_synthetic_users.py --seed 42` | Regenerates the synthetic user set. |
| `python scripts\build_quiz_content.py` | Rebuilds the client-safe quiz content. |

## Data

- `data/gold/` holds the supplied 125-record quiz gold file (unchanged), the 20-record organic
  transcription from Ontology §9, and self-authored behaviour-only edge cases. Provenance and
  ambiguity notes are in [`gold_data.md`](./docs/tasks/task-4-llm-extraction/gold_data.md).
- `data/processed/` holds the fixed seed-42 split, the unified evaluation set, and its SHA-256
  manifest. The split must not change after an API run begins.

## Contracts and prompts

The extraction contracts are frozen JSON Schemas in [`schemas/`](./schemas/):
`extraction_input`, `extraction_output` and `extraction_result`. The field tables, semantic rules
and malformed-output policy are in
[`01_input_spec.md`](./docs/tasks/task-4-llm-extraction/01_input_spec.md) and
[`02_output_spec.md`](./docs/tasks/task-4-llm-extraction/02_output_spec.md). The HTTP contract is
in `docs/design/openapi.json`, generated from the code, and the routes and service signatures are
listed in §17 of the project guide.

Prompt versions and their SHA-256 hashes are in
[`prompts/extraction/registry.json`](./prompts/extraction/registry.json). `load_prompt(version)`
returns the text and its calculated hash; frozen versions are hash-verified and legacy versions
need `allow_legacy=True`. **`v2.0` is the prompt every published evaluation number was measured
on**; `v2.1` is an unselected draft after its dev comparison missed the proposed
situational-factor recall threshold. **`v2.2` is an experimental version, not the application
default**: it is v2.0 with only the T04 (decisiveness speed) minimum-evidence rule widened, added
after that evaluation, and its two recorded runs did not improve on v2.0 (dev unchanged, held-out
exact-band 65.2% → 59.2%), so the application keeps using v2.0. Never edit a frozen prompt in
place: create a new version, register its parentage and hash, and explain the change in
[`CHANGELOG.md`](./prompts/extraction/CHANGELOG.md).

## Extraction and evaluation

Running an extraction needs `GROQ_API_KEY` in `.env` and repeats each command until it prints
`RUN COMPLETE`; the runner handles at most 10 items per invocation and resumes from saved progress.

```bat
python scripts\run_extraction.py --prompt v2.0 --model openai/gpt-oss-120b --set all --split dev
```

The runner refuses draft prompts for `--split heldout` and `--split all`, including `--dry-run`
and `--new-run`. `--status` and `--dry-run` check progress without an API call, and a quota stop
exits with code 3, so rerunning the same command continues. Per-set invocation counts and output
locations are in [`how_to_run.md`](./docs/tasks/task-4-llm-extraction/how_to_run.md).

Evaluation is offline and needs no key:

```bat
python scripts\evaluate_run.py --run-id v2.0__openai-gpt-oss-120b__all-dev__5825600d
python scripts\evaluate_run.py --run-id v2.0__openai-gpt-oss-120b__all-heldout__5825600d
python scripts\build_task4_report.py
```

Reports land under `evaluation/results/<run_id>/` and comparisons under
`evaluation/comparisons/`. New runs also write schema-shaped envelopes to
`evaluation/runs/<run_id>/result_envelopes.jsonl`; the verbatim `raw_responses.jsonl` evidence
format is unchanged. Methodology, metric formulas, the error taxonomy and the readiness thresholds
are in [`04_evaluation_method.md`](./docs/tasks/task-4-llm-extraction/04_evaluation_method.md).

## Status

**Task 4 is complete for a guarded downstream pilot, with conditions.** v2.0 is the frozen prompt;
cite model `gpt-oss-120b` (Cloudflare Workers AI primary, Groq fallback) and prompt SHA-256
`6f93b33da4bf2193641bb47156b1ca090a84f86f718e69085513aae4e6d280d7`. Quiz target exact-band
accuracy was 67.1% dev / 65.2% held-out, MAE 0.073 / 0.069. Organic situational-factor recall was
100% in each split, but the held-out figure comes from six records and is not statistically
meaningful. Edge-case pass rate was 83.0% on dev only; there are no held-out edge cases. The
decision is **ready with conditions**, not unconditional validation.

**Post-evaluation experiment:** `v2.2` widens the T04 minimum-evidence rule so a described pace,
hesitation or haste can be scored. It was run on the frozen evaluation set and **not adopted**: dev
exact-band stayed at 67.1%, held-out fell from 65.2% to 59.2%, and T04 itself barely moved. The
application keeps extracting with v2.0, and the figures above still describe v2.0. The table is in
[`08_prompt_v2_2_experiment.md`](./docs/tasks/task-4-llm-extraction/08_prompt_v2_2_experiment.md).

The tables, limitations and approval line are in the
[Task 4 evaluation report](./docs/tasks/task-4-llm-extraction/06_evaluation_report.md) and the
[profile-aggregation handoff](./docs/tasks/task-4-llm-extraction/07_handoff_to_profile_aggregation.md).
[`TASK4_MANIFEST.json`](./docs/tasks/task-4-llm-extraction/TASK4_MANIFEST.json) freezes the hashes
of the contracts, prompt, datasets, saved runs and report sources. The supplementary analyses are
labelled post-hoc: quiz non-target scoring is descriptive because the gold labels only the target
trait, and the cluster intervals rest on 15 dev and 10 held-out question clusters.

**Task 5 is complete**: shared models and settings, the SQLite storage layer, the quiz module, the
session state machine, the aggregation engine, the T06 engine, the security baseline with
isolation tests, the synthetic data generator, and the human evidence review (two reviewers, 20
items, 90% agreement, independence limits documented). The data layer was then audited and fixed
on top of it: numbered migrations with a schema version and a backup, one timestamp shape, a
decision that belongs to the person's local day, constraints the database itself enforces,
compare-and-set approval, and sign-in limits. The findings and the test that proves each one are in
[`docs/review/data_layer_closeout.md`](./docs/review/data_layer_closeout.md).

**F3 role samples** (the human evaluation of Elicitation, Advisor and Describer) are generated with
the real model from synthetic and real sessions, in resumable batches:

```bat
python scripts\generate_role_samples.py --status
python scripts\generate_role_samples.py --role all --source synthetic --batch-size 5
```

A quota stop exits with code 3 and the same command continues; `--fake` runs the whole pipeline
offline with no key. What a sample is, the review sheet and the known limits are in
[`evaluation/roles/README.md`](./evaluation/roles/README.md).
