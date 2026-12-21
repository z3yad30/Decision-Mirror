# Decision Mirror Project Guide

This is the reference for the whole project, written to be read from the top down. The first part
is the picture: what the thing is, what it looks like, and how to run it. The second part follows
one person through one decision, from signing up to reading their profile, and shows at each step
which screen calls which route, which code does the work, and which row is written. The third part
is the reference you come back to: files, libraries, settings, contracts, prompts, data, evaluation,
rules, recipes, troubleshooting, and the history of the tasks that built it.

Everything here is Windows `cmd`. No command in this guide needs PowerShell.

## Table of contents

**Part 1 — The picture**

1. [What this project is](#1-what-this-project-is)
2. [The architecture at a glance](#2-the-architecture-at-a-glance)
   - [2.1 The map](#21-the-map)
   - [2.2 The data pipeline](#22-the-data-pipeline)
   - [2.3 How one request travels](#23-how-one-request-travels)
   - [2.4 The database, table by table](#24-the-database-table-by-table)
3. [The vocabulary](#3-the-vocabulary)
4. [Quick start on Windows](#4-quick-start-on-windows)

**Part 2 — One decision, end to end**

5. [Signing up and signing in](#5-signing-up-and-signing-in)
6. [The reflection](#6-the-reflection)
7. [Opening a decision](#7-opening-a-decision)
8. [The conversation: questions, reading, ranking](#8-the-conversation-questions-reading-ranking)
9. [Approval and extraction](#9-approval-and-extraction)
10. [The profile](#10-the-profile)
11. [Trait history over time](#11-trait-history-over-time)
12. [Deleting an account](#12-deleting-an-account)
13. [The model gateway and failover](#13-the-model-gateway-and-failover)
14. [What the storage layer guarantees](#14-what-the-storage-layer-guarantees)

**Part 3 — Reference**

15. [Files, one line each](#15-files-one-line-each)
16. [Libraries and tools](#16-libraries-and-tools)
17. [Settings and environment variables](#17-settings-and-environment-variables)
18. [Contracts](#18-contracts)
19. [Prompts and their hashes](#19-prompts-and-their-hashes)
20. [The data in detail](#20-the-data-in-detail)
21. [Evaluation explained, and the results](#21-evaluation-explained-and-the-results)
22. [Invariants and do not do this](#22-invariants-and-do-not-do-this)
23. [How-to recipes](#23-how-to-recipes)
24. [FAQ and troubleshooting](#24-faq-and-troubleshooting)
25. [Open items and limitations](#25-open-items-and-limitations)
26. [History: how the tasks built this](#26-history-how-the-tasks-built-this)

---

# Part 1 — The picture

## 1. What this project is

Decision Mirror in five lines:

1. A research project about describing how people make decisions.
2. Its Task 4 stage extracts six defined traits from short onboarding answers and decision narratives.
3. The extractor returns structured scores, evidence quotations, confidence, and situational factors.
4. Versioned prompts, frozen JSON contracts, curated gold data, and offline metrics make the experiment traceable.
5. The current handoff is a guarded research pilot, not a validated or production decision system.

**Task 4 covers:** input/output contracts v1.0; quiz, organic, and qualitative edge-case evaluation data; a versioned extraction prompt; a resumable Groq API runner; strict offline validation and metrics; and a profile-aggregation handoff.

**Task 4 covers as history:** Task 4 remains the frozen extraction implementation and evaluation history; it does not itself implement downstream profile storage or aggregation.

After Task 5, `common` holds strict Pydantic models and settings, `storage` implements isolated SQLite repositories, `profiling` implements T01-T05 aggregation and T06 self-consistency, `sessions` implements lifecycle/reminders, and `quiz` provides client-safe content plus server-side scoring. `retrieval` holds the embedding search and `advisory` holds the four LLM roles (elicitation, advisor, describer) and the prompt registry.

## 2. The architecture at a glance

One screen at a time, one route at a time, and one row at a time: this is the whole application in
one picture, then the pipeline that produced the research data, then the path a single request
takes through both.

### 2.1 The map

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

  Browser -- "HTTPS + bearer token" --> Router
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

### 2.2 The data pipeline

The application is one half of the repository. The other half is the extraction research: gold data
in, a versioned prompt, a saved run, and offline evaluation out. This is that path, and it is the
one every command in Part 3 walks.

```text
data/gold/quiz_gold_v1.0.json
data/gold/organic_gold_v1.0.json
data/gold/edge_cases_v1.0.json
data/processed/split_v1.json
          |
          v
scripts/build_eval_set.py  [NO API]
          |
          v
data/processed/eval_set_v1.json + data/processed/MANIFEST.json
          |
          +------------------------+
          |                        |
          v                        v
prompts/extraction/registry.json   .env settings/key
prompts/extraction/extraction_v2.0.md
          \                        /
           \                      /
            v                    v
           scripts/run_extraction.py  [API CALL]
                      |
                      v
evaluation/runs/<run_id>/raw_responses.jsonl
evaluation/runs/<run_id>/result_envelopes.jsonl  [new runs]
                      |
                      v
       scripts/evaluate_run.py  [NO API]
                      |
                      v
evaluation/results/v2.0__openai-gpt-oss-120b__all-dev__5825600d/
                      |
                      v
       scripts/build_task4_report.py  [NO API]
                      |
                      v
docs/tasks/task-4-llm-extraction/06_evaluation_report.md
```

The only API-calling step in this flow is `run_extraction.py`. `compare_runs.py` also evaluates saved responses and writes a paired comparison, without an API call. The report builder reads stored metrics and supplementary outputs and writes the report plus `TASK4_MANIFEST.json`.

### 2.3 How one request travels

Every route in the map above follows the same shape, so it is worth reading once: the browser sends
the bearer token, the route validates the body, the service does the work, and the store writes one
row. Nothing in the API layer holds SQL, and nothing in the core layer knows about HTTP.

1. `src/decision_mirror/app/api.py` — one FastAPI app. Each route is a thin function: it takes the
   user id from `app/deps.py` (`get_current_user`, a bearer token checked against the
   `auth_sessions` table) and hands the call to `app/services.py` through `_call_service`.
2. `app/api.py`, middleware `_request_scope` — opens a fresh `SQLiteStore` for the request
   (`app/auth.py`, `open_store`), makes it the request's `ServiceContext` (`app/context.py`), and
   closes it when the response is done. Two requests in flight therefore share nothing.
3. `app/services.py` — the flows. It reads its collaborators through the context accessors
   (`_pipeline()`, `_elicitation_role()`, `_advisor_role()`, `_ranker_role()`, `_describer_role()`,
   `_finder()`, `_now()`, `_current_settings()`, `_configured_store()`), which fall back to the
   process defaults outside a request, so scripts and tests work unchanged.
4. `app/runtime.py` — `Runtime.service_context(store)` builds one request's collaborators;
   `runtime_from_env()` builds the process runtime from environment variables.
5. `app/api.py`, `_run_service` — maps the service layer's typed errors onto HTTP: `NotFoundError`
   404, `ConflictError` and `InvalidTransition` 409, `ChoiceNotAllowedError` 422, other `ValueError`
   400, `RoleUnavailableError` 503 with `Retry-After`, `NotConfiguredError` 503.

### 2.4 The database, table by table

Twelve tables, all in one SQLite file, and every relationship below is a real foreign key with
`PRAGMA foreign_keys` on. Two of them are written once and never updated: `observations` is
append-only by trigger, and `extraction_results` is the frozen record of what one extraction wrote.
`sessions` is the spine: a decision lives there, and its chat, its reading, its embedding and its
extraction all point back at it.

```mermaid
erDiagram
  users ||--o{ sessions : "owns"
  users ||--o{ chat_messages : "writes"
  users ||--o{ quiz_responses : "answers"
  users ||--o{ observations : "owns"
  users ||--o{ auth_sessions : "signs in with"
  users ||--o| profile_descriptions : "has one"
  users ||--o| account_deletion_marker : "leaves when deleted"
  sessions ||--o{ chat_messages : "holds"
  sessions ||--o| extraction_results : "is extracted into"
  sessions ||--o{ advice_readings : "is read in"
  sessions ||--o{ decision_embeddings : "is embedded as"
  quiz_responses ||--o{ observations : "becomes"
  extraction_results ||--o{ observations : "becomes"
  chat_messages ||--o| advice_readings : "is answered by"

  users {
    TEXT user_id PK
    TEXT email
    TEXT password_hash
    TEXT created_at
  }
  sessions {
    TEXT decision_id PK
    TEXT session_id UK
    TEXT user_id FK
    TEXT context_paragraph "what the person typed, never rewritten"
    TEXT decision_text "what the pipeline reads"
    TEXT text_consolidated_at "set only when the two differ"
    TEXT options_json
    TEXT decision_date "UTC, one shape"
    TEXT local_date "the person's own day"
    TEXT client_tz
    TEXT approval_date
    TEXT status "pending or approved or rejected"
    TEXT chosen_option
    INTEGER chosen_rank
    INTEGER chosen_is_top
    INTEGER retry_flag
    INTEGER synthetic
  }
  chat_messages {
    TEXT message_id PK
    TEXT session_id FK
    TEXT user_id FK
    TEXT role
    TEXT text
    TEXT created_at
  }
  advice_readings {
    TEXT reading_id PK
    TEXT user_id FK
    TEXT session_id FK
    TEXT chat_message_id FK
    TEXT ranking_json
    TEXT ranking_status
    TEXT created_at
  }
  quiz_responses {
    TEXT quiz_response_id PK
    TEXT user_id FK
    TEXT question_id
    TEXT selected_answer
    TEXT created_at
  }
  extraction_results {
    TEXT decision_id PK
    TEXT session_id FK
    TEXT user_id FK
    TEXT extraction_status
    TEXT prompt_version
    TEXT prompt_sha256
    INTEGER schema_valid
    INTEGER semantic_valid
    TEXT created_at
  }
  observations {
    INTEGER observation_id PK
    TEXT user_id FK
    TEXT extraction_result_id FK
    TEXT quiz_response_id FK
    TEXT trait_id
    REAL score
    REAL confidence
    TEXT evidence_json
    TEXT situational_factor_json
    TEXT context_notes "null when there was nothing to note"
    TEXT evidence_origin "model or partial or fallback or none"
    TEXT model_evidence_json "the quotes as the model wrote them"
    TEXT source "decision or quiz"
    TEXT created_at
  }
  decision_embeddings {
    TEXT decision_id PK
    TEXT model_version PK
    TEXT user_id FK
    INTEGER dim
    BLOB vector
    TEXT source_text_sha256
  }
  profile_descriptions {
    TEXT user_id PK
    TEXT description
    TEXT prompt_version
    TEXT created_at
  }
  auth_sessions {
    TEXT token_hash PK
    TEXT user_id FK
    TEXT issued_at "migration 9"
    TEXT expires_at
  }
  login_attempts {
    INTEGER id PK
    TEXT key "email or client address"
    TEXT attempted_at
  }
  account_deletion_marker {
    TEXT user_id PK
  }
```

What the schema itself guarantees, so no caller has to remember it: every timestamp column holds
`YYYY-MM-DDTHH:MM:SS.ffffffZ`; one person answers each quiz question once (unique index); a
decision's `local_date` is written once when the session opens; `evidence_origin` says where the
stored evidence came from; and the file records its own schema version in `PRAGMA user_version`,
with a numbered migration per change and a `.bak-v<old>` copy taken before the first upgrade.

## 3. The vocabulary

| Term | Meaning |
|---|---|
| Gold | Human- or author-supplied reference labels and expected behavior used to evaluate a model; gold is not sent to the model. |
| Payload | The validated input object prepared for extraction; the evaluator stores it separately from each item's gold labels. |
| Eval set | The unified collection of payloads, gold, set names, and split assignments in `data/processed/eval_set_v1.json`. |
| Split | The fixed assignment of items to `dev` (development/prompt iteration) or `heldout` (reserved evaluation); edge cases are dev-only. |
| Prompt version | A named revision of the system instruction, such as `v2.0` or `v2.1`. |
| Registry | `prompts/extraction/registry.json`, mapping prompt versions to files, SHA-256 values, status, parent, date, and summary. |
| Frozen | A version intended not to change in place; the loader verifies a frozen prompt's file hash against the registry. |
| Raw response | The verbatim model response plus per-call metadata saved to `evaluation/runs/v2.0__openai-gpt-oss-120b__all-dev__5825600d/raw_responses.jsonl`; this evidence format is unchanged and is not the scored results table. |
| Result envelope | A schema-shaped pipeline record in `result_envelopes.jsonl`, with injected model/prompt metadata, validation summary, and pipeline-only error status; the last row per decision ID is current when retries/resumes append multiple rows. |
| Run | One extraction configuration over a selected set and split, with its run manifest, raw responses, and attempt log. |
| Run ID | `<prompt>__<model-slug>__<set>-<split>__<first-8-eval-set-SHA-256>`; `--new-run` adds a UTC timestamp suffix to the directory name. |
| Manifest | A JSON record of the inputs/configuration and hashes that identify a dataset or run. |
| SHA-256 fingerprint | A 64-hex-character digest of file bytes used to detect changes; the eval-set hash prefix also contributes to run identity. |
| Band | One of five score intervals: `[0,.2)`, `[.2,.4)`, `[.4,.6)`, `[.6,.8)`, and `[.8,1]`. |
| MAE | Mean absolute error: the average of `abs(gold score - predicted score)` over paired numeric scores. |
| Confidence | The model's evidence-quality indicator, not a calibrated probability or confidence that a person's choice is correct. |
| Situational factor | A decision-specific circumstance/constraint represented separately from a stable trait. |
| Ambiguous gold | An organic annotation explicitly flagged as ambiguous; it is excluded from headline organic metrics and shown separately. |

## 4. Quick start on Windows

From the repository root:

```bat
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m pip install -e .
python -m pytest -q
```

Activation can fail on a machine whose PowerShell execution policy blocks scripts. Do not change the machine policy just to run this project; use the venv interpreter directly instead:

```bat
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\python.exe -m pytest -q
```

Evaluate the committed v2.0 development run offline (no API key or API call):

```bat
.\.venv\Scripts\python.exe scripts\evaluate_run.py --run-id v2.0__openai-gpt-oss-120b__all-dev__5825600d
```

Run a new extraction only when you intend to use the API and spend quota. Copy the example environment file, add your own `GROQ_API_KEY` to the local `.env`, then invoke the runner. Do not share or commit `.env`; its contents are intentionally not documented here. The example variable names and defaults are in [`.env.example`](../.env.example).

```bat
Copy-Item .env.example .env
# Add GROQ_API_KEY to .env using your editor; never print its contents.
.\.venv\Scripts\python.exe scripts\run_extraction.py --prompt v2.0 --model openai/gpt-oss-120b --set all --split dev --batch-size 10
```

---

# Part 2 — One decision, end to end

The eight sections that follow are one continuous story. Each one says what the person does, what
the browser sends, which code answers, and what is written down. The two sections after the story
cut across all of it: the model gateway every role shares, and the guarantees the storage layer
makes no matter which flow is running.

## 5. Signing up and signing in

The first visit opens the sign-up screen: an email, a password of 8 to 128 characters, the privacy
notice, and one tick box. The password is hashed with argon2 and never stored any other way; the
response carries a bearer token that the browser keeps and sends with every later request.

Signing in is the same route with a different body, and it is the one place where a wrong password
costs something: every failure is counted per email address and per client address in a sliding
window kept in the database, so the limit holds with more than one worker. An address that does not
exist is verified against a dummy hash and counted exactly like a real one, so the answer never says
which emails are registered. Over the limit the route answers `429` with `Retry-After`, not a 500.

A token is not a session that lives forever: it ends after `AUTH_TOKEN_HOURS` hours without a
request, it can never outlive `AUTH_TOKEN_MAX_HOURS` from the login, and it is renewed only when
that moves the expiry by more than five minutes. Expired rows are purged on the next login. A
request that meets an ended token gets `401`; the browser clears the token, remembers the page, and
sends the person to sign in with one plain sentence.

```mermaid
flowchart LR
  subgraph UI["Browser"]
    S1["SignUp screen"]
    S2["Login screen"]
  end
  subgraph API["API"]
    R1["POST /auth/register"]
    R2["POST /auth/login"]
  end
  subgraph CORE["Core"]
    A1["auth.register_user: argon2 hash, first token"]
    A2["auth.authenticate: failure window, dummy hash"]
    A3["auth._new_session: idle 3h, cap 9h"]
  end
  subgraph STORE["Storage"]
    T1[("users")]
    T2[("login_attempts")]
    T3[("auth_sessions")]
  end
  S1 --> R1 --> A1 --> T1
  S2 --> R2 --> A2
  A2 --> T2
  A1 --> A3 --> T3
  A2 --> A3
```

## 6. The reflection

Twenty-five questions, one per screen, with progress kept in the browser until the last one. The
answers are not scored in the browser: `POST /quiz/answers` sends them all at once, the server checks
that every question is answered exactly once, and `quiz/scoring.py` maps each answer to a fixed
anchor value for its target trait. That is why the quiz can give a profile before any decision
exists.

Each answer becomes two rows: a `quiz_responses` row carrying the time it was given, and an
observation with `source = quiz` and the quiz weight, which is what the aggregation engine reads.
A quiz observation carries no context note, because there was nothing to note.

```mermaid
flowchart LR
  subgraph UI["Browser"]
    Q1["Quiz screen, 25 questions"]
    Q2["Answers kept in localStorage until the end"]
  end
  subgraph API["API"]
    E1["POST /quiz/answers"]
  end
  subgraph CORE["Core"]
    C1["services.submit_quiz: every question answered once"]
    C2["quiz.scoring.score_answers: fixed anchors"]
  end
  subgraph STORE["Storage"]
    D1[("quiz_responses")]
    D2[("observations, source quiz")]
  end
  Q1 --> Q2 --> E1 --> C1 --> C2
  C2 --> D1
  C2 --> D2
```

## 7. Opening a decision

The person writes the situation and the options they are weighing. The browser also sends the
person's own time zone, and the session stores two dates: `decision_date`, the instant in UTC, and
`local_date`, the day it was in the person's own calendar. A decision taken at 00:30 in Cairo
belongs to that Cairo day, not to the UTC day before it, and every screen that groups or labels
days uses the local one.

A time zone that cannot be used, because the browser sent nothing or the name is not known on this
machine, is not an error: a warning is logged, the zone is stored as empty, and the day falls back
to the UTC date, exactly as rows written before the zone was kept do. A session is never refused
over it.

In order, the code behind this screen:

- Screen: `frontend/src/pages/NewSession.tsx` posts the context paragraph, the options, and the
  browser's own zone.
- `POST /sessions` → `services.open_session` — validates the context and the options (non-empty,
  unique) and stores a `pending` session (`storage/sqlite_store.py`, `create_session`).
- `POST /sessions/{id}/opening` → `services.open_conversation` — if the chat is empty, asks the
  Elicitation role for the first question and stores it as a `system` message. A reload or a retry
  returns the stored turn instead of asking again.

```mermaid
flowchart LR
  subgraph UI["Browser"]
    N1["NewSession screen"]
    N2["Browser sends its own IANA time zone"]
  end
  subgraph API["API"]
    P1["POST /sessions"]
  end
  subgraph CORE["Core"]
    O1["services.open_session"]
    O2["timeutil.resolve_time_zone: unusable zone becomes no zone"]
    O3["timeutil.local_date_in: the person's own day"]
  end
  subgraph STORE["Storage"]
    W1[("sessions: client_tz, local_date, decision_text")]
  end
  N1 --> N2 --> P1 --> O1
  O1 --> O2 --> O3 --> W1
```

## 8. The conversation: questions, reading, ranking

Three routes, one conversation. `/opening` asks the first question from the context the person
wrote, so the conversation starts with the assistant, not with them. `/messages` carries one reply
at a time; the interviewer asks one question per turn and stops when it has enough, and every
message is stored, so closing the tab and coming back changes nothing.

`/advice` is the reading: the Advisor writes what it noticed, the Ranker puts the options in an
order and says why, and the reading is checked before it is stored. A quote that is not the
person's own words is dropped, a reading that breaks a hard rule is not shown at all, and if the
ranking cannot be written the reading still arrives with `ranking_status: "failed"` rather than
failing whole. Similar past decisions are pulled in by `retrieval/retrieval.py` and can be cited as
what happened before.

```mermaid
flowchart LR
  subgraph UI["Browser"]
    C1["Chat screen"]
    C2["Advice card"]
  end
  subgraph API["API"]
    M1["POST /sessions/id/opening"]
    M2["POST /sessions/id/messages"]
    M3["POST /sessions/id/advice"]
  end
  subgraph CORE["Core"]
    L1["roles.ChatElicitation: one question at a time"]
    L2["roles.ChatAdvisor: the reading, quotes checked"]
    L3["roles.ChatRanker: the order and the reason"]
    L4["retrieval.RetrievalFinder: similar past decisions"]
  end
  subgraph STORE["Storage"]
    B1[("chat_messages")]
    B2[("advice_readings")]
  end
  C1 --> M1 --> L1
  C1 --> M2 --> L1
  L1 --> L4
  L1 --> B1
  C1 --> M3 --> L2 --> L3 --> B2
  C2 --> M3
```


### 8.1 The questions

- Screen: `frontend/src/pages/Chat.tsx` posts each answer.
- `POST /sessions/{id}/messages` → `services.send_message` — refuses a blank or non-English message
  (`common/language.py`), appends the person's message, then calls `ChatElicitation.next_turn`
  (`app/roles.py`).
- `advisory/elicitation.py` builds the prompt from `prompts/elicitation/v0.5.md` and validates the
  reply: one question mark, no yes/no question, no leading phrasing, every listed option asked
  about before the closing line. A reply that breaks a rule is retried once and then refused; the
  endpoint answers 503 and stores nothing.
- The assistant turn is stored with the prompt version, hash and provider that produced it
  (`chat_messages`).


### 8.2 The reading

- Screen: the chat screen, `POST /sessions/{id}/advice`.
- `services.get_advice` — one reading per turn: if the last message is already a reading, the stored
  one is returned; if that reading has no ranking, only the ranking is asked for again.
- `_advise` gathers the session, the profile (`profiling/aggregation.py`), the similar past
  decisions (`RetrievalFinder` in `app/roles.py`, embeddings from `retrieval/embedder.py`) and the
  computed reading inputs, then calls `ChatAdvisor` → `advisory/advisor.py`.
- `advisory/advisor.py` — two attempts, each validated in two tiers. **Hard** (judgment words,
  invented quotes, numbers, trait ids, third person, extra keys) means the reading is never shown;
  **Soft** (sentence length, restatement, paragraph shape) may degrade. A reading that fails a Hard
  rule after both attempts raises, and the endpoint answers 503 with nothing stored.
- The reading and its payload are stored together in one transaction (`advice_readings` and
  `chat_messages`) by `services._save_reading`.


### 8.3 The ranking

- Same endpoint. `advisory/ranker.py` ranks every option once, each justification citing ids it was
  sent, with one fit and one strain, from `prompts/ranker/v0.2.md`.
- Validation: every option once, ranks `1..n`, only ids that were sent, no trait labels, no numbers.
- A ranking that fails is not fatal: the reading comes back with `ranking_status: "failed"` and no
  ranked options (`services._rank_for`), and the screen shows the reading without a ranking.

## 9. Approval and extraction

Approval is the only step that changes the profile, and it is the one step where two requests can
arrive at the same moment. The transition `pending → approved` is a compare-and-set: whoever writes
it first wins, and the loser carries on as an idempotent approve instead of failing with a 500.

The work behind it is `sessions/approval.py`: it consolidates the conversation into one decision
text (and records when, in `text_consolidated_at`, so a row always says which state it is in), runs
the extraction prompt, validates the output against the frozen schema, drops any quote that is not
verbatim, and stores one observation per trait with an `evidence_origin` that says whether the
evidence is the model's own quotes, some of them, a fallback sentence, or nothing because the trait
had no score. The Describer then writes the profile paragraph that the dashboard shows.

If another process stored that extraction first, the second write rolls back and is treated as
"already stored" rather than as an error.

In order, the code behind this screen:

- Screen: `frontend/src/pages/Chat.tsx`, the approve card, with the option the person picked or
  "I have not decided yet".
- `POST /sessions/{id}/approve` → `services.approve`:
  1. validate the chosen option against the session's stored options (`_validated_choice`);
  2. take the per-session approval claim, so a second approval of the same decision waits instead of
     extracting twice;
  3. consolidate the decision text from the person's own words (Elicitation), when there is a chat;
  4. run `sessions/approval.py`, `ApprovalPipeline.approve` — sets the status to `approved`, saves
     the embedding, and runs the extraction (`_extract`).
- `extraction/pipeline.py`, `run_item` calls the model through `GatewayExtractionClient`
  (`extraction/llm_client.py`); `extraction/validation.py`, `classify_response` validates the reply;
  `extraction/verbatim.py`, `enforce_verbatim` drops any quote the decision text does not contain;
  the result is stored with one observation per trait (`storage/sqlite_store.py`,
  `save_extraction_result`).
- If the extraction fails, the pipeline sets `retry_flag`, stores nothing, and `approve` returns
  `extraction_ok: false` with `needs_retry: true`. The screen says the decision is saved and the
  profile has not changed yet, and offers **Try again**, which calls the same endpoint; with no
  stored result the pipeline runs the extraction again.
- The ranking agreement is stored with the choice: `chosen_rank` and `chosen_is_top`, both null when
  the reading was not ranked.

```mermaid
flowchart LR
  subgraph UI["Browser"]
    A1["Approve button, chosen option"]
  end
  subgraph API["API"]
    P1["POST /sessions/id/approve"]
  end
  subgraph CORE["Core"]
    S1["services.approve: compare-and-set on pending"]
    S2["sessions.ApprovalPipeline: consolidate, extract, validate"]
    S3["extraction.verbatim: drop a quote that is not the person's"]
    S4["profiling.describer: the profile paragraph"]
  end
  subgraph STORE["Storage"]
    T1[("sessions: approved, chosen option, text_consolidated_at")]
    T2[("extraction_results")]
    T3[("observations: one per trait, with evidence_origin")]
  end
  A1 --> P1 --> S1 --> S2 --> S3
  S1 --> T1
  S2 --> T2
  S3 --> T3
  S2 --> S4 --> T1
```

## 10. The profile

`GET /profile` returns six entries: T01 to T05 with a score and a confidence, and T06 as one state
per trait. The score is a weighted mean of the observations behind the trait, the confidence is
`W / (W + k)` with `k = 1.0` (an evidence-quantity weight, not a calibrated probability), and both
are null when nothing stands behind the trait, so the screen can say "not enough decisions yet"
instead of showing a zero.

T06 is not one number: it is `1 − 2 × population standard deviation` of a trait's usable scores,
hidden below four usable decisions, moderate at four to seven, strong at eight or more, with a shift
flag when the last three differ from everything before them by 0.15 or more. The dashboard shows all
five states, each with its value, and the row says how many of the five have one.

In order, the code behind this screen:

- Screen: `frontend/src/pages/Dashboard.tsx`, `GET /profile`.
- `services.get_profile` — computes each trait from the stored observations
  (`profiling/aggregation.py`, weighted by source and confidence), computes T06
  (`profiling/self_consistency.py`), and returns the stored paragraph. The paragraph is written at
  approval and stored; an account that has none gets one written once on its first load, and a
  failure is remembered for 30 seconds so a page load cannot turn into a model call every time.
- Evidence sources are built in the same function: one per approved decision that has an observation
  with a quote, plus one for the reflection. The screen labels them "From the reflection" and
  "Decision · <name>".
- The per-trait line counts approved decisions that carry a quote for that trait, which is why it
  says "no decision evidence yet" rather than "no decisions".

```mermaid
flowchart LR
  subgraph UI["Browser"]
    D1["Dashboard screen"]
  end
  subgraph API["API"]
    G1["GET /profile"]
  end
  subgraph CORE["Core"]
    P1["services.get_profile"]
    P2["profiling.aggregation: weighted mean and confidence"]
    P3["profiling.self_consistency: one T06 state per trait"]
  end
  subgraph STORE["Storage"]
    O1[("observations")]
    O2[("sessions: the stored paragraph")]
  end
  D1 --> G1 --> P1
  P1 --> P2
  P1 --> P3
  P2 --> O1
  P3 --> O1
  P1 --> O2
```

## 11. Trait history over time

`GET /profile/history` is the chart: one point per decision day, per trait, built from the stored
observations. `GET /sessions` is the list behind it, with every session, its status, and a link back
into any that is not finished.

Both use the local day the session recorded, so a decision taken after midnight is plotted on the
day the person lived. The chart needs at least three distinct decision days before it draws a
trend; below that it says so, with the count of days it has.

In order, the code behind these screens:

- Screen: `frontend/src/pages/History.tsx`, `GET /sessions` and `GET /sessions/{id}`.
- The list is `services.list_sessions`; the detail is `services.get_session`, which returns the
  session, its chat and its stored readings (`readings[]`: pattern, tension, ranked options, ranking
  status, basis, history level).
- `GET /profile/history` → `services.get_history` returns one entry per observation of every
  approved session in the period; the timeline chart (`frontend/src/components/TraitTimeline.tsx`)
  draws those points and lists the decisions behind them.

```mermaid
flowchart LR
  subgraph UI["Browser"]
    H1["Trait timeline and history screen"]
  end
  subgraph API["API"]
    G1["GET /profile/history"]
    G2["GET /sessions"]
  end
  subgraph CORE["Core"]
    P1["services.get_history: the day each decision belongs to"]
    P2["profiling.timeline: one point per decision day"]
  end
  subgraph STORE["Storage"]
    T1[("sessions: local_date, decision_date")]
    T2[("observations")]
  end
  H1 --> G1 --> P1 --> P2
  P2 --> T1
  P2 --> T2
  H1 --> G2 --> T1
```

## 12. Deleting an account

`DELETE /me` needs the confirmation in the body, not just the bearer token. It removes every row
that belongs to that person in one transaction and leaves one marker row behind, so a deleted
account cannot be resurrected by a stale token.

```mermaid
flowchart LR
  subgraph UI["Browser"]
    X1["Delete account, confirmed"]
  end
  subgraph API["API"]
    D1["DELETE /me"]
  end
  subgraph CORE["Core"]
    S1["services.delete_account: the confirmation is required"]
    S2["storage: one transaction, every row of that person"]
  end
  subgraph STORE["Storage"]
    T1[("every table with a user_id")]
    T2[("account_deletion_marker")]
  end
  X1 --> D1 --> S1 --> S2
  S2 --> T1
  S2 --> T2
```

## 13. The model gateway and failover

- `common/gateway.py` — one `Gateway` for every model call. `provider_configs()` builds the
  providers from the environment (`CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN`, `GROQ_API_KEY`,
  the model ids), `provider_order(role)` decides the order (`LLM_PROVIDER_ORDER`, then
  `LLM_PROVIDER_ORDER_<ROLE>`), and `Gateway.chat` tries them in turn.
- Failover: a timeout, a network error, a 429 or a 5xx moves on to the next provider and puts the
  failed one on cooldown (`_handle`), using the reset time the provider states, the `Retry-After`
  header, or the next UTC midnight for a daily quota.
- JSON mode: every chat call asks for a JSON object; a provider that refuses `response_format` (a
  400, or a message about it) is retried once without it, and the reply goes through
  `common/json_reply.py`, `loads_object`, which accepts a fenced or wrapped object and refuses a
  duplicate key.
- When every provider fails, `AllProvidersFailed` carries each provider's error; the service layer
  turns it into a typed 503 with `Retry-After`, and the response never contains the model's text.

## 14. What the storage layer guarantees

- `storage/sqlite_store.py` — one connection per request, WAL and a five-second busy timeout for
  file databases, `check_same_thread=False` because the request owns its connection. Tables:
  `users`, `auth_sessions`, `login_attempts`, `quiz_responses`, `sessions`, `chat_messages`, `advice_readings`,
  `extraction_results`, `observations`, `embeddings`.
- The database carries its own schema version in `PRAGMA user_version` (`SCHEMA_VERSION` in the
  store). `_create_schema` creates the tables and the numbered list in `_MIGRATIONS` upgrades an
  older file, both inside one transaction with the version bump, so a failed migration leaves the
  file exactly as it was. A file written by a newer build is refused untouched, and an older file
  is copied once to `<name>.bak-v<old version>` before its first migration. `scripts/db_info.py`
  reads a database without writing to it and prints the version, the columns, the row counts and
  the timestamp shapes it finds.
- Every timestamp column holds one shape: `YYYY-MM-DDTHH:MM:SS.ffffffZ`, UTC (`storage/timeutil.py`).
  A value without a UTC offset is refused rather than assumed.
- A decision belongs to the person's own calendar day: `sessions.client_tz` and `sessions.local_date`
  are computed once when the session opens, the history response carries `observed_local_date`, and
  the screens group and label days with it. Rows stored before the zone was kept have no local date
  and fall back to the UTC day.
- `sessions.context_paragraph` is what the person typed and never changes; `sessions.decision_text`
  is what the pipeline reads, equal to it until `text_consolidated_at` is set.
- `observations.evidence_origin` says whether the stored evidence is the model's own quotes
  (`model`), some of them (`partial`), a sentence of the decision substituted for them (`fallback`),
  or nothing because the trait had no score (`none`); `model_evidence_json` keeps the quotes as the
  model wrote them.

---

# Part 3 — Reference

Everything below is looked up, not read start to finish.

## 15. Files, one line each

`file_structure.txt` at the repository root is the generated tree of every file in the repository.
This section is that tree cut down to the files worth knowing: first the ones that change behaviour,
then the per-folder inventories with their stewardship rules.

`file_structure.txt` at the repository root is the generated tree of every file; the table below is
the same tree cut down to the files that change behaviour. One line each, no generated outputs and
no fixtures.

### Application (`src/decision_mirror/app/`)

| File | What it does |
| --- | --- |
| `api.py` | Every route, the CORS list, and the error mapping: a typed 503 with `Retry-After`, 409 on a lost race, 429 on the sign-in limit. |
| `services.py` | The flows: register, quiz, open a session, chat, advice, approve, profile, history, delete. Holds no SQL. |
| `schemas.py` | The request and response models, including the `T06Profile` that carries one state per trait. |
| `auth.py` | Password hashing, the sign-in throttle, token issue and renewal, and the store factory. |
| `deps.py` | The bearer token dependency; passes the idle and cap windows the store needs. |
| `context.py` | One `ServiceContext` per request: store, roles, clock, settings. |
| `roles.py` | The four chat roles wired to the gateway, plus their fakes. |
| `runtime.py` | Builds that context from the environment, and the fake clients the tests use. |

### Core (`src/decision_mirror/`)

| File | What it does |
| --- | --- |
| `common/models.py` | The strict domain models: traits, observations, sessions, extraction results. |
| `common/config.py` | Every setting and its default, including the T06 and reminder thresholds. |
| `common/gateway.py` | The one path to a model: provider order, cooldowns, JSON-mode fallback, typed failures. |
| `common/json_reply.py` | Reads a JSON object out of a reply that may be fenced or wrapped. |
| `common/language.py` | The English-only rule for text the person writes. |
| `storage/sqlite_store.py` | The schema, the numbered migrations, every query, and the backup before an upgrade. |
| `storage/timeutil.py` | The one timestamp shape, the local day, and the zone resolver that never refuses a session. |
| `storage/interfaces.py` | The store interface the services are written against. |
| `sessions/approval.py` | The approval pipeline: consolidate, extract, validate, store, describe. |
| `sessions/state.py` | Pending, approved, rejected, and the reminder boundary. |
| `profiling/aggregation.py` | T01–T05 scores and confidence from weighted observations. |
| `profiling/self_consistency.py` | T06: one state per trait, with the tiers and the shift flag. |
| `quiz/content.py` | The client-safe quiz content. |
| `quiz/scoring.py` | The fixed-anchor scoring that turns answers into observations. |
| `advisory/elicitation.py` | The interviewer: one question at a time, and when to stop. |
| `advisory/advisor.py` | The reading, with the quote and length rules enforced. |
| `advisory/ranker.py` | The order of the options and the reason for it. |
| `advisory/describer.py` | The written profile paragraph. |
| `advisory/prompt_registry.py` | Loads a prompt version and verifies its recorded SHA-256. |
| `extraction/pipeline.py` | Runs the extraction prompt and builds the result envelope. |
| `extraction/validation.py` | The schema and semantic checks on extraction output. |
| `extraction/verbatim.py` | Drops any quote that is not the person's own words. |
| `retrieval/retrieval.py` | Finds similar past decisions for the interviewer. |
| `retrieval/embedder.py` | The embedder behind it, with a deterministic fake. |

### Frontend (`frontend/src/`)

| File | What it does |
| --- | --- |
| `App.tsx` | Routes and the journey guard: no token goes to sign-in, no reflection goes to the quiz. |
| `api/client.ts` | The generated client, the bearer token, the plain sentence per status, and the 401 that ends a session. |
| `api/schema.d.ts` | Generated from `docs/design/openapi.json`; never edited by hand. |
| `lib/journey.ts` | Remembers the step the person reached. |
| `lib/decisionDay.ts` | Groups and labels days with the API's own local date. |
| `lib/traits.ts`, `lib/normalize.ts`, `lib/evidenceSegments.ts` | Trait names and colours, text normalisation, and the quote highlighting. |
| `pages/` | One screen per step: `Intro`, `SignUp`, `Login`, `Quiz`, `NewSession`, `Chat`, `History`, `Dashboard`. |
| `components/TraitTimeline.tsx` | The chart over decision days; T06 is deliberately not plotted. |
| `components/TraitCard.tsx` | The per-trait T06 card: value, tier, usable count, shift flag. |
| `components/AdviceCard.tsx` | The reading and the ranked options. |
| `components/ReminderCard.tsx` | The reminder, driven by the server's own `reminder_days`. |
| `mocks/handlers.ts` | Fixtures for `VITE_USE_MOCK=true`. |

### Scripts, contracts and tests

| File | What it does |
| --- | --- |
| `scripts/db_info.py` | Reads a database without writing to it: version, columns, counts, timestamp shapes. |
| `scripts/export_openapi.py` | Writes `docs/design/openapi.json`, or fails with `--check` when it is stale. |
| `scripts/check_secrets.py` | Fails when a tracked file looks like it holds a credential. |
| `scripts/run_extraction.py` | Resumable extraction runner with the quota stop and the draft-prompt refusal. |
| `scripts/evaluate_run.py`, `scripts/compare_runs.py`, `scripts/evaluate_supplementary.py` | Offline scoring, paired comparison, and the labelled post-hoc analyses. |
| `scripts/generate_role_samples.py` | The F3 samples, resumable per provider limit. |
| `scripts/build_eval_set.py`, `scripts/make_synthetic_users.py`, `scripts/build_quiz_content.py` | Rebuild the derived datasets. |
| `scripts/update_file_structure.py` | Regenerates `file_structure.txt`. |
| `schemas/*.json` | The frozen extraction contracts. |
| `prompts/extraction/registry.json` | Prompt versions and their hashes. |
| `tests/test_api_endpoints.py`, `tests/test_error_paths.py` | Every endpoint, and every failure mode per endpoint. |
| `tests/test_storage_migration.py`, `tests/test_time_canonical.py`, `tests/test_data_integrity.py` | The data layer: schema shapes, one timestamp shape, the constraints. |
| `tests/test_stage4_concurrency_and_login.py`, `tests/test_e2e_data_layer.py` | Two approvals at once and the sign-in limit; the whole journey on a fresh and an upgraded database. |
| `tests/test_prompt_files_match_registries.py` | Fails when a prompt file changes without its registry entry. |

The “editable?” column below describes intended stewardship, not filesystem permissions. Generated outputs should be regenerated rather than hand-edited; frozen inputs should not be changed in place.

### `data/`

| Path | What it is | What is inside | Produced by | Used by | Editable? |
|---|---|---|---|---|---|
| `data/gold/quiz_gold_v1.0.json` | Supplied onboarding quiz gold | 25 questions and 125 answer records; each answer has one target trait/value, evidence, confidence, and situation fields | Task 3 source | Eval-set builder and evaluator | Frozen source gold |
| `data/gold/organic_gold_v1.0.json` | Organic narrative gold | 20 records with decision text, T01–T06 annotations, gold evidence/factor, ambiguity flags/notes | Transcribed from ontology §9 | Builder and evaluator | Frozen transcription |
| `data/gold/edge_cases_v1.0.json` | Qualitative edge checks | 11 self-authored narratives with expected behavior assertions, not numeric score labels | Hand-written test data | Builder and evaluator | Frozen for this set/version |
| `data/gold/CHECKSUMS.txt` | Gold checksum list | SHA-256 entry for the quiz gold file | Hand-maintained | Human integrity checks | Hand-written; update only by approved data versioning |
| `data/processed/split_v1.json` | Fixed split assignments | Seed/method/freeze marker plus exact IDs per set and split | Initially authored and frozen | Builder, runner, report | Frozen after first API run |
| `data/processed/eval_set_v1.json` | Unified 156-item evaluation input | `item_id`, `gold_set`, `split`, `payload`, and `gold` | `build_eval_set.py` | Runner, evaluator, report | Generated; do not edit by hand |
| `data/processed/MANIFEST.json` | Dataset fingerprints | SHA-256 of three gold files, split, and generated eval set | `build_eval_set.py` | Tests and human integrity checks | Generated |
| `data/processed/quiz_content_v1.json` | Client-safe quiz | 25 questions and 125 option objects with no gold answer key fields | `scripts/build_quiz_content.py` | Quiz client module | Generated |
| `data/processed/quiz_key_v1.json` | Server-only answer key | 125 question-option records with trait IDs and gold values | `scripts/build_quiz_content.py` | `quiz/scoring.py` | Server-only generated data |
| `data/processed/quiz_MANIFEST.json` | Quiz asset hashes | SHA-256 of gold, client content, and server key | `scripts/build_quiz_content.py` | Quiz integrity tests | Generated |
| `data/processed/synthetic_users_v1.json` | Synthetic lab profiles | Seeded synthetic users, decisions, and quiz observations labelled `SYNTHETIC_TEST_DATA_NOT_MEASURED` | `scripts/make_synthetic_users.py --seed 42` | Synthetic tests/demo | Generated; no measured people |
| `data/processed/synthetic_users_v1.json.sha256` | Synthetic payload hash | SHA-256 of the synthetic JSON | `scripts/make_synthetic_users.py --seed 42` | Integrity tests | Generated |
| `data/processed/.gitkeep` | Empty directory placeholder | Keeps processed directory present | Repository scaffold | Git | Placeholder |
| `data/raw/.gitkeep` | Empty directory placeholder | Keeps raw-data directory present | Repository scaffold | Git | Placeholder |

### `docs/`

| Path | What it is | What is inside | Produced by | Used by | Editable? |
|---|---|---|---|---|---|
| `docs/PROJECT_GUIDE.md` | This repository guide | Onboarding, script trace, inventories, data, contracts, evaluation, and handoff | This documentation task | New teammates/TAs | Hand-written documentation |
| `docs/ontology/Decision_Mirror_Trait_Ontology.pdf` | Ontology archive | Trait ontology source document | Project source archive | Task docs and human reference | Source archive |
| `docs/ontology/Decision_Mirror_Trait_Ontology_Complete.pdf` | Complete ontology archive | Full ontology, including annotated decision cases | Project source archive | Organic gold provenance | Source archive |
| `docs/proposal/Decision_Mirror_Proposal.pdf` | Proposal archive | Project proposal | Project source archive | Project context | Source archive |
| `docs/proposal/Decision_Mirror_Proposal_main.pdf` | Proposal archive | Main proposal version | Project source archive | Project context | Source archive |
| `docs/proposal/Use_Case.pdf` | Use-case archive | Use-case source document | Project source archive | Project context | Source archive |
| `docs/tasks/task-1-project-analysis/.gitkeep` | Empty task placeholder | Keeps task directory | Repository scaffold | Git | Placeholder |
| `docs/tasks/task-2-trait-ontology/Decision Mirror Trait Ontology.docx` | Task 2 source document | Ontology authoring document | Project source archive | Ontology work | Source archive |
| `docs/tasks/task-2-trait-ontology/Decision_Mirror_Trait_Ontology.pdf` | Task 2 source document | Ontology PDF | Project source archive | Ontology work | Source archive |
| `docs/tasks/task-3-onboarding-quiz/Decision_Mirror_Task_3_Onboarding_Quiz_and_Labeled_Dataset.docx` | Task 3 source document | Quiz and labeling assignment/source | Project source archive | Quiz gold provenance | Source archive |
| `docs/tasks/task-4-llm-extraction/00_team_review.md` | Initial review/planning note | Earlier findings, decisions, open questions, and missing-deliverable status at that time | Hand-written | Historical context | Hand-written; status is historical |
| `docs/tasks/task-4-llm-extraction/01_input_spec.md` | Frozen input contract notes | Fields, model whitelist, quiz mapping, versioning | Hand-written | Implementers and contract tests | Frozen documentation |
| `docs/tasks/task-4-llm-extraction/02_output_spec.md` | Frozen output contract notes | Response semantics, validation rules, envelope, malformed-output policy | Hand-written | Implementers and evaluators | Frozen documentation |
| `docs/tasks/task-4-llm-extraction/03_extraction_prompts.md` | Prompt review notes | Prompt-to-ontology mapping, design decisions, review checklist | Hand-written | Prompt maintainers | Hand-written |
| `docs/tasks/task-4-llm-extraction/04_evaluation_method.md` | Metric/evaluation specification | Metric definitions, denominators, taxonomy, 13 proposed criteria | Hand-written | Evaluator users/reviewers | Hand-written; thresholds pending |
| `docs/tasks/task-4-llm-extraction/05_error_analysis.md` | Dev error analysis | Per-error diagnoses and v2.1 rationale | Hand-written from saved results | Prompt review | Hand-written |
| `docs/tasks/task-4-llm-extraction/06_evaluation_report.md` | Final Task 4 report | Setup, headline metrics, cases, criteria, conditions, approval line, and post-freeze addendum | `build_task4_report.py` | Team and downstream stage | Generated report |
| `docs/tasks/task-4-llm-extraction/07_handoff_to_profile_aggregation.md` | Next-stage handoff | How to interpret scores/confidence/factors and T06 limitations | Hand-written | Profile-aggregation team | Hand-written |
| `docs/tasks/task-4-llm-extraction/TASK4_MANIFEST.json` | Task 4 reproducibility manifest | SHA-256 values for contracts, prompt, datasets, saved runs, metrics, and post-hoc sources/outputs | `build_task4_report.py` | Reproduction checks | Generated |
| `docs/tasks/task-4-llm-extraction/gold_data.md` | Gold provenance notes | Dataset origins, split design, ambiguity and known issues | Hand-written | Dataset users | Hand-written |
| `docs/tasks/task-4-llm-extraction/how_to_run.md` | Runner instructions | Setup, settings, batch counts, resume/rate-limit and outputs | Hand-written | Operators | Hand-written |
| `docs/tasks/task-4-llm-extraction/human_review/README.md`, `cross_review.csv` | Human evidence cross-review pack | Frozen instructions and 20-row pending-only CSV plus completed external human summaries | Created from v2.0 error logs | Human reviewers | CSV rows remain frozen `PENDING`; verdicts are in completed reviewer files |
| `docs/tasks/task-4-llm-extraction/source/Decision_Mirror_Task4_Habiba_Final.pdf` | Task 4 source archive | Original Task 4 assignment material | Project source archive | Contract provenance | Source archive |
| `docs/tasks/task-4-llm-extraction/source/Decision_Mirror_Task4_Shams_Amr.docx` | Task 4 source archive | Prompt-related assignment material | Project source archive | Prompt provenance | Source archive |
| `docs/tasks/task-4-llm-extraction/source/Decision_Mirror_Task_4_Team_Assignments.docx` | Task 4 source archive | Team assignment source | Project source archive | Task context | Source archive |

Detailed field rules and evaluation methodology remain in the linked Task 4 documents; this guide summarizes their operation rather than duplicating their full tables.

### Task 5 additions

Task 5 adds `.gitattributes`; `src/decision_mirror/common/` (`config.py`,
`models.py`, `synthetic.py`), `storage/` (`interfaces.py`, `sqlite_store.py`),
`profiling/` (`aggregation.py`, `self_consistency.py`), `sessions/state.py`,
and `quiz/` (`content.py`, `scoring.py`). Scripts added or maintained for
Task 5 are `scripts/build_quiz_content.py`, `scripts/check_secrets.py`,
`scripts/make_synthetic_users.py`, and `scripts/update_file_structure.py`.
Test coverage is in `test_config.py`, `test_models.py`, `test_storage_contract.py`,
`test_user_isolation.py`, `test_sql_construction_static.py`,
`test_security_baseline.py`, `test_synthetic.py`, `test_session_state.py`,
`test_aggregation.py`, `test_self_consistency.py`, `test_gate1_profile_engine.py`,
`test_quiz_content.py`, and `test_quiz_scoring.py`. Task 5 policy and handoff
documents live under `docs/design/` and
`docs/tasks/task-5-profile-engine/`. The completed and agent review CSVs for
Task 4 now live under `docs/tasks/task-4-llm-extraction/human_review/`.

### `evaluation/`

| Path | What it is | What is inside | Produced by | Used by | Editable? |
|---|---|---|---|---|---|
| `evaluation/__init__.py` | Python package marker | Evaluation package initialization | Hand-written | Script imports | Hand-written |
| `evaluation/metrics.py` | Metric and error-analysis implementation | `score_band`, `score_metrics`, `spearman_rho`, `quadratic_weighted_kappa`, `normalize_quote`, `is_grounded`, `analyze_items` and helpers | Hand-written | `evaluation/runner.py`, compare/report scripts, tests | Code |
| `evaluation/supplementary.py` | Post-hoc analysis implementation | Non-target scoring, factor agreement, normalizer comparison, and question-cluster bootstrap | Hand-written | Supplementary CLI/report, tests | Post-hoc code |
| `evaluation/runner.py` | Offline result writer | `evaluate_run`, run/hash loading, CSV/JSONL output, table and difficult-case renderers | Hand-written | Evaluate/compare/report scripts | Code |
| `evaluation/.gitkeep` | Directory placeholder | Keeps evaluation directory present | Repository scaffold | Git | Placeholder |
| `evaluation/comparisons/v2.0__openai-gpt-oss-120b__all-dev__5825600d__vs__v2.1__openai-gpt-oss-120b__all-dev__5825600d.json` | Paired comparison | Common-item v2.0 vs v2.1 dev deltas, per-trait metrics and paired items | `compare_runs.py` | Prompt decision record | Generated |
| `evaluation/runs/v2.0__openai-gpt-oss-120b__all-dev__5825600d/manifest.json`, `evaluation/runs/v2.0__openai-gpt-oss-120b__all-heldout__5825600d/manifest.json`, `evaluation/runs/v2.1__openai-gpt-oss-120b__all-dev__5825600d/manifest.json` | Run manifests | Prompt/model/eval-set hashes, split, settings, and run metadata | `run_extraction.py` | Resume, evaluation, and report | Generated; preserve |
| `evaluation/runs/v2.0__openai-gpt-oss-120b__all-dev__5825600d/raw_responses.jsonl`, `evaluation/runs/v2.0__openai-gpt-oss-120b__all-heldout__5825600d/raw_responses.jsonl`, `evaluation/runs/v2.1__openai-gpt-oss-120b__all-dev__5825600d/raw_responses.jsonl` | Raw responses | Verbatim model records, one per completed item | `run_extraction.py` | Offline evaluator/report | Frozen evidence; never edit |
| `evaluation/runs/<run_id>/result_envelopes.jsonl` | Pipeline result envelopes | Schema-shaped result plus injected versions/hash and validation summary; API/format errors use pipeline-only error status; last row per `decision_id` is current | `run_extraction.py` on new runs | Contract/review tooling | Separate output; not used by resume checks |
| `evaluation/runs/v2.0__openai-gpt-oss-120b__all-dev__5825600d/attempts.log.jsonl`, `evaluation/runs/v2.0__openai-gpt-oss-120b__all-heldout__5825600d/attempts.log.jsonl`, `evaluation/runs/v2.1__openai-gpt-oss-120b__all-dev__5825600d/attempts.log.jsonl` | Attempt logs | Transient API failures, typed status and retry metadata | `run_extraction.py` | Status/resume/audit | Generated; preserve |
| `evaluation/results/v2.0__openai-gpt-oss-120b__all-dev__5825600d/metrics.json`, `evaluation/results/v2.0__openai-gpt-oss-120b__all-heldout__5825600d/metrics.json`, `evaluation/results/v2.1__openai-gpt-oss-120b__all-dev__5825600d/metrics.json` | Metric summaries | Aggregate scores, diagnostics and readiness criteria | `evaluate_run.py` | Report/research | Generated |
| `evaluation/results/v2.0__openai-gpt-oss-120b__all-dev__5825600d/per_item.csv`, `evaluation/results/v2.0__openai-gpt-oss-120b__all-heldout__5825600d/per_item.csv`, `evaluation/results/v2.1__openai-gpt-oss-120b__all-dev__5825600d/per_item.csv` | Per-item tables | Gold/model scores and validation/error status per item | `evaluate_run.py` | Review/analysis | Generated |
| `evaluation/results/v2.0__openai-gpt-oss-120b__all-dev__5825600d/error_log.jsonl`, `evaluation/results/v2.0__openai-gpt-oss-120b__all-heldout__5825600d/error_log.jsonl`, `evaluation/results/v2.1__openai-gpt-oss-120b__all-dev__5825600d/error_log.jsonl` | Error logs | Typed expected/actual findings; an item can have multiple rows | `evaluate_run.py` | Error analysis/report | Generated |
| `evaluation/results/v2.0__openai-gpt-oss-120b__all-dev__5825600d/schema_compliance.json`, `evaluation/results/v2.0__openai-gpt-oss-120b__all-heldout__5825600d/schema_compliance.json`, `evaluation/results/v2.1__openai-gpt-oss-120b__all-dev__5825600d/schema_compliance.json` | Schema-compliance summaries | Overall and per-item strict/schema/semantic/recovery status | `evaluate_run.py` | Compliance review | Generated |
| `evaluation/results/v2.0__openai-gpt-oss-120b__all-dev__5825600d/tables.md`, `evaluation/results/v2.0__openai-gpt-oss-120b__all-heldout__5825600d/tables.md`, `evaluation/results/v2.1__openai-gpt-oss-120b__all-dev__5825600d/tables.md` | Readable metric tables | Formatted metric and readiness tables | `evaluate_run.py` | Human review | Generated |
| `evaluation/results/v2.0__openai-gpt-oss-120b__all-dev__5825600d/difficult_cases.md`, `evaluation/results/v2.0__openai-gpt-oss-120b__all-heldout__5825600d/difficult_cases.md`, `evaluation/results/v2.1__openai-gpt-oss-120b__all-dev__5825600d/difficult_cases.md` | Difficult-case reports | Failures, manual cross-review sample, ambiguous-gold items | `evaluate_run.py` | Human review | Generated |
| Each saved run's `supplementary_metrics.json` and `supplementary.md` | Post-hoc supplementary results | Item-level quiz off-target diagnostics, factor metrics, quote comparison and cluster-bootstrap results | `evaluate_supplementary.py` | Supplementary report/review | Post-hoc; existing metrics/tables unchanged |
| `evaluation/runs/` and `evaluation/results/` | Stored run and result collections | The three run IDs are `v2.0__openai-gpt-oss-120b__all-dev__5825600d`, `v2.0__openai-gpt-oss-120b__all-heldout__5825600d`, and `v2.1__openai-gpt-oss-120b__all-dev__5825600d`; file types are detailed above | Runner/evaluator | Reproduction/reporting | Preserve; generated evidence |

### `experiments/`

| Path | What it is | What is inside | Produced by | Used by | Editable? |
|---|---|---|---|---|---|
| `experiments/legacy/README.md` | Archive note | Says the old experiment is superseded and links review findings | Hand-written | Historical reference | Hand-written |
| `experiments/legacy/ahmed_main_v0.py` | Legacy runner | Earlier, non-resumable Groq runner reading local prompt/data and writing responses | Archived experiment | Historical review only; not official evaluation | Legacy; do not use |

### `prompts/`

| Path | What it is | What is inside | Produced by | Used by | Editable? |
|---|---|---|---|---|---|
| `prompts/extraction/registry.json` | Prompt registry | v1.x legacy, v2.0 frozen (evaluated, application default), v2.1 draft, v2.2 experimental (post-evaluation T04 revision, not used by the application); file hashes/status/parentage/metadata | Hand-maintained | `load_prompt()` and leakage tests | Update only for a new prompt version |
| `prompts/extraction/extraction_v2.0.md` | Selected frozen prompt | Nine sections: role/boundaries; ontology/scoring and T01–T06; trait/preference/situation/constraint; evidence/confidence; nulls; source handling; status/output; illustrative examples; final self-check | Hand-written; registered | Extraction runner | Frozen; never edit in place |
| `prompts/extraction/extraction_v2.1.md` | Rejected candidate prompt | Draft revision clarifying evidence for situational-factor causality; first heading still says “System Prompt v2.0” | Hand-written; registered as v2.1 | Dev comparison only | Draft; do not edit in place; title discrepancy documented in changelog |
| `prompts/extraction/CHANGELOG.md` | Version history | Why v1.x were archived, v2.0 frozen, v2.1 not selected, and v2.2 created after the evaluation | Hand-written | Prompt maintainers/reviewers | Hand-written |
| `prompts/extraction/extraction_v2.2.md` | Experimental prompt | v2.0 with one change: the T04 minimum-evidence rule also accepts a described pace, hesitation or immediacy; bands, guards and the other traits unchanged | Hand-written; registered as v2.2 | Recorded experiment only; the application default is still v2.0 | Frozen; never edit in place; not adopted |
| `prompts/extraction/legacy/README.md` | Legacy archive note | States v1.x are provenance only and not official-evaluation prompts | Hand-written | Historical reference | Hand-written |
| `prompts/extraction/legacy/v1.0.md`, `prompts/extraction/legacy/v1.1.md`, `prompts/extraction/legacy/v1.2.md`, `prompts/extraction/legacy/v1.3.md` | Archived prompts | Four earlier prompt versions, preserved with registry hashes | Archived source versions | Prompt history only; loader requires explicit legacy opt-in | Legacy; do not edit |

### `schemas/`

| Path | What it is | What is inside | Produced by | Used by | Editable? |
|---|---|---|---|---|---|
| `schemas/extraction_input.schema.json` | Input JSON Schema | Required IDs/source/text/ontology; optional timestamp/language/context; rejects unknown fields | Hand-written contract | `payloads.py`, tests | Frozen contract |
| `schemas/extraction_output.schema.json` | Model response JSON Schema | Exact response fields, six ordered trait slots, score/factor constraints | Hand-written contract | `validation.py`, tests | Frozen contract |
| `schemas/extraction_result.schema.json` | Pipeline envelope JSON Schema | Result metadata, pipeline-only error status, validation summary and trait envelope | Hand-written contract | Contract tests; runner writes a separate envelope file for new runs | Frozen contract |
| `schemas/examples/valid/fully_scored_narrative.json`, `schemas/examples/valid/insufficient_evidence_short_text.json`, `schemas/examples/valid/multi_trait_narrative.json`, `schemas/examples/valid/quiz_success_off_target_null.json`, `schemas/examples/valid/situational_constraint.json`, `schemas/examples/valid/t06_null_without_history.json` | Valid contract fixtures | Six examples covering scored, null, quiz, context, and T06 cases | Hand-written | `test_contract.py` | Hand-written fixtures |
| `schemas/examples/invalid/duplicate_trait.json`, `schemas/examples/invalid/evidence_is_string.json`, `schemas/examples/invalid/extra_top_level_field.json`, `schemas/examples/invalid/five_traits.json`, `schemas/examples/invalid/markdown_fenced_json.json`, `schemas/examples/invalid/model_emits_error_status.json`, `schemas/examples/invalid/null_score_nonzero_confidence.json`, `schemas/examples/invalid/null_score_with_evidence.json`, `schemas/examples/invalid/plain_text_response.json`, `schemas/examples/invalid/score_above_one.json`, `schemas/examples/invalid/score_string_null.json`, `schemas/examples/invalid/success_all_null_scores.json`, `schemas/examples/invalid/t06_scored_without_history.json`, `schemas/examples/invalid/wrong_trait_name_for_id.json`, `schemas/examples/invalid/wrong_trait_order.json` | Invalid contract fixtures | Fifteen malformed/schema/semantic counterexamples | Hand-written | `test_contract.py` | Hand-written fixtures |

### `scripts/`

| Path | What it is | What is inside | Produced by | Used by | Editable? |
|---|---|---|---|---|---|
| `scripts/build_eval_set.py` | Dataset builder | Reads gold/split, maps payloads, writes eval set and manifest | Hand-written | Dataset maintenance | Code |
| `scripts/run_extraction.py` | Resumable API runner | Flags, manifest checks, batch/retry/resume, raw response writes | Hand-written | Extraction operation | Code |
| `scripts/evaluate_run.py` | Offline CLI | Loads one run and writes its result files | Hand-written | Evaluation | Code |
| `scripts/evaluate_supplementary.py` | Offline post-hoc CLI | Writes supplementary JSON/Markdown for saved runs; accepts repeated `--run-id` | Hand-written | Supplementary evaluation | Code |
| `scripts/compare_runs.py` | Offline paired comparison | Evaluates two runs and writes common-item comparison JSON | Hand-written | Prompt comparisons | Code |
| `scripts/build_task4_report.py` | Report generator | Verifies frozen artifacts and renders report + artifact manifest | Hand-written | Final report reproduction | Code |
| `scripts/update_file_structure.py` | Tree generator | Recursively renders repository entries into `file_structure.txt` | Hand-written | Repository housekeeping | Code |

### `src/`

| Path | What it is | Main functions/classes and purpose | Produced by | Used by | Editable? |
|---|---|---|---|---|---|
| `src/decision_mirror/__init__.py` | Package marker | Initializes top-level package | Hand-written | Python imports | Code |
| `src/decision_mirror/extraction/__init__.py` | Extraction package marker | Initializes extraction package | Hand-written | Python imports | Code |
| `src/decision_mirror/extraction/payloads.py` | Request payload helpers | `build_quiz_payload()` maps scenario/selected answer; `build_model_request()` validates and strips application-only fields | Hand-written | Builder, pipeline, tests | Code |
| `src/decision_mirror/extraction/prompt_loader.py` | Prompt registry loader | `load_prompt()` resolves registry entry, enforces legacy opt-in, checks frozen hash | Hand-written | Runner, tests | Code |
| `src/decision_mirror/extraction/validation.py` | Output validation | `ValidationOutcome`; strict JSON duplicate/nonfinite checks; `classify_response()`, semantic checks, recovery diagnostic; `classify_api_error()` | Hand-written | Runner, evaluator, tests | Code |
| `src/decision_mirror/extraction/pipeline.py` | Single-item call flow | `run_item()` returns raw completion metadata; `build_result_envelope()` creates the schema-shaped envelope | Hand-written | Extraction runner | Code |
| `src/decision_mirror/extraction/llm_client.py` | LLM client abstraction | `Completion`, `LLMClient`, `GroqClient`, and test `MockClient`; reads API key and calls Groq | Hand-written | Runner/tests | Code |
| `src/decision_mirror/common/`, `storage/`, `profiling/`, `sessions/`, `quiz/` | Task 5 implementation packages | Models/settings/synthetic data, SQLite repositories, aggregation/T06, lifecycle/reminders, and quiz content/scoring | Implemented | Profile engine | Tested |
| `src/decision_mirror/retrieval/`, `src/decision_mirror/advisory/` | Retrieval and LLM role packages | `find_relevant` over stored embeddings; elicitation, advisor, describer and the prompt registry | Implemented | C3 to C6 | Tested with fake clients |

### `tests/`

| Path | What it is | What it protects |
|---|---|---|
| `tests/.gitkeep` | Directory placeholder | Keeps test directory present |
| `tests/test_contract.py` | Contract and fixture tests | Draft-07 schemas, valid/invalid examples, semantic rules, payload allowlist, malformed output classification |
| `tests/test_eval_set.py` | Eval-set tests | Full gold-set coverage, schema-valid payloads, quiz leakage exclusion, deterministic eval set and manifest hashes |
| `tests/test_evaluation.py` | Metrics/evaluation tests | Metric correctness, T06 violations, recovered JSON policy, band boundaries, evidence normalization, ambiguity handling, raw-response immutability, paired comparisons |
| `tests/test_supplementary.py` | Post-hoc analysis tests | Non-target coverage, factor metrics, normalizer status differences, and cluster-bootstrap outputs |
| `tests/test_evaluate_run_cli.py` | Evaluation CLI warning tests | Loud warning for held-out/all runs with non-frozen prompts |
| `tests/test_prompt_leakage.py` | Prompt safety/regression tests | No gold text/IDs in draft/frozen prompts; required traits/statuses/bands remain represented |
| `tests/test_prompt_loader.py` | Prompt-loader tests | Registry loading/hash return, frozen hash mismatch, legacy opt-in, unknown versions |
| `tests/test_prompt_v22.py` | v2.2 regression tests | v2.2 registered and hash-verified as experimental, application default stays v2.0, v2.0/v2.1 unchanged, only the T04 section differs, T04 bands and guards kept |
| `tests/test_runner.py` | Runner/client tests | Batch/held-out resume, interruption, frozen-prompt guard and status bypass, rate limits, malformed final outputs, manifest mismatch, API-key non-persistence, verbatim response/reasoning, SDK parameter checks |
| `tests/test_split.py` | Split tests | Seed-42 reproducibility, whole quiz-question grouping and stratification, organic holdout selection, edge dev-only rule |

### Root files

| Path | What it is | What is inside | Produced by | Used by | Editable? |
|---|---|---|---|---|---|
| `.vscode/settings.json` | Workspace editor setting | Enables VS Code terminal environment-file use | Hand-written | VS Code workspace | Hand-written |
| `README.md` | Repository landing page | Setup, commands, Task 4 status, links to major docs and data | Hand-written | New contributors | Hand-written |
| `.env.example` | Safe environment template | Variable names and defaults for Groq/model settings; placeholder API-key line only | Hand-written | Local setup; copied to `.env` | Hand-written template; no real secret |
| `.gitignore` | Git ignore rules | Ignores venv, `.env`, caches, bytecode, and egg-info | Hand-written | Git | Hand-written |
| `pyproject.toml` | Python project config | Package metadata, src layout, pytest import paths | Hand-written | pip/build/pytest | Hand-written |
| `requirements.txt` | Pinned dependencies | Groq, HTTPX, jsonschema, python-dotenv, pytest | Hand-written | Environment setup | Hand-written |
| `file_structure.txt` | Generated repository tree | Current filesystem tree excluding configured cache/venv paths | `update_file_structure.py` | Repository orientation | Generated |


### The frontend, screen by screen

- `frontend/src/App.tsx` — routes and the journey guard; `frontend/src/lib/journey.ts` remembers the
  step the person reached.
- `frontend/src/api/client.ts` — the generated client, the bearer token, `errorMessage` (a plain
  sentence per status) and the API probe.
- Screens: `Intro`, `SignUp`, `Login`, `Quiz`, `NewSession`, `Chat`, `History`, `Dashboard`.
  Components: `AdviceCard`, `TraitCard`, `TraitTimeline`, `DecisionScenes`, `ReminderCard`.
- `frontend/src/mocks/handlers.ts` — MSW handlers for `VITE_USE_MOCK=true`, kept in step with the
  real API's shapes.
- Types come from the API: `python scripts/export_openapi.py`, then `npm run generate:api`.

## 16. Libraries and tools

**Server** (`requirements.txt`, pinned; `pyproject.toml` carries the same runtime set)

| Library | What it does here |
| --- | --- |
| `fastapi` | The HTTP layer: routes, dependency injection for the bearer token, and the error mapping in `app/api.py`. |
| `uvicorn` | Runs the ASGI app: `python -m uvicorn decision_mirror.app.api:app --port 8000`. |
| `pydantic` | Every request, response and domain model, with the strict validators in `common/models.py`. |
| `httpx` | The one client every model call goes through, in `common/gateway.py`. |
| `groq` | The Groq SDK the gateway uses for the fallback provider. |
| `jsonschema` | Validates extraction output against the frozen schemas in `schemas/`. |
| `argon2-cffi` | Password hashing in `app/auth.py`. |
| `numpy` | The aggregation and self-consistency arithmetic in `profiling/`. |
| `sentence-transformers` | The embedder behind similar-decision retrieval; a fake stands in during tests. |
| `python-dotenv` | Reads `.env` into the settings in `common/config.py`. |
| `tzdata` | The time zone database `zoneinfo` needs; Windows has no system one. |
| `pytest` | The offline test suite (`requirements.txt` only, not a runtime dependency). |

**Frontend** (`frontend/package.json`)

| Package | What it does here |
| --- | --- |
| `react`, `react-dom` | The screens. |
| `react-router-dom` | Routes and the journey guard in `App.tsx`. |
| `openapi-fetch` | A typed client built from the generated schema; the bearer token and the 401 handling sit in `api/client.ts`. |
| `openapi-typescript` | Generates `api/schema.d.ts` from `docs/design/openapi.json` (`npm run generate:api`). |
| `vite`, `@vitejs/plugin-react` | Dev server and production build. |
| `typescript` | The type check (`npx tsc --noEmit`) and the build. |
| `tailwindcss`, `postcss`, `autoprefixer` | The styling; the design tokens are CSS variables in `index.css`. |
| `tailwind-merge`, `clsx`, `class-variance-authority` | Class composition for the shared UI pieces. |
| `@radix-ui/react-slot` | The `Button` primitive used across the screens. |
| `lucide-react` | The icons. |
| `msw` | Fixtures for `VITE_USE_MOCK=true`, in `mocks/handlers.ts`. |
| `shadcn` | The CLI that generated the UI primitives under `components/ui/`. |

**Standard library pieces worth naming**: `sqlite3` for the store (one connection per request, WAL,
a busy timeout), `zoneinfo` for the local day, `hashlib`/`hmac` for token hashing and the prompt
hashes, `argparse` for every script, `unittest.mock` and `pytest` fixtures for the fakes.

## 17. Settings and environment variables

The settings live in one place, `src/decision_mirror/common/config.py`, and every one of them can be
overridden from the environment or from `.env`. `.env.example` lists the names with no secrets in
it; copy it and fill in the providers.

| Setting | Default | What it controls |
| --- | --- | --- |
| `DM_DATABASE_PATH` | `data/database/decision_mirror.sqlite3` | Which SQLite file the app opens. |
| `DM_CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Which browser origins may call the API. |
| `DM_T06_MIN_USABLE` | `4` | Usable decisions below which T06 is hidden. |
| `DM_T06_STRONG_AT` | `8` | Usable decisions at which T06 is strong. |
| `DM_REMINDER_DAYS` | `7` | When the reminder appears on a pending decision. |
| `DM_SITUATIONAL_WEIGHT` | `0.5` | The weight of an observation that carries a situational factor. |
| `DM_QUIZ_WEIGHT` | `0.5` | The weight of a quiz observation. |
| `DM_QUIZ_CONFIDENCE` | `0.4` | The confidence a quiz answer starts with. |
| `DM_CONFIDENCE_K` | `1.0` | The `k` in `W / (W + k)`. |
| `DM_RECENCY_HALF_LIFE_DAYS` | unset | Recency decay; off until it is set. |
| `DM_SHIFT_WINDOW` | `3` | How many recent usable decisions the shift flag compares. |
| `DM_SHIFT_THRESHOLD` | `0.15` | How far apart the two means must be for the shift flag. |
| `AUTH_TOKEN_HOURS` | `3` | Hours of inactivity before a token ends. |
| `AUTH_TOKEN_MAX_HOURS` | `9` | The longest a token may live after the login. |
| `LOGIN_MAX_FAILURES_PER_EMAIL` | `5` | Failed sign-ins per address inside the window. |
| `LOGIN_MAX_FAILURES_PER_IP` | `20` | Failed sign-ins per client address inside the window. |
| `LOGIN_WINDOW_MINUTES` | `15` | The length of the sign-in failure window. |
| `CLOUDFLARE_*`, `GROQ_*`, `LLM_PROVIDER_ORDER*`, `LLM_REASONING_EFFORT_*` | see `.env.example` | Which model provider answers, in which order, for which role. |
| `VITE_API_BASE_URL` | `http://127.0.0.1:8000` | Where the frontend looks for the API. |
| `VITE_USE_MOCK` | unset | Runs the screens on fixtures, and the app says so. |

## 18. Contracts

The authoritative input/output field details are in [the input spec](tasks/task-4-llm-extraction/01_input_spec.md), [the output spec](tasks/task-4-llm-extraction/02_output_spec.md), and the three schemas in `schemas/`.

- **Input:** a strict object with `decision_id`, `user_id`, `source_type`, `decision_text`, and `ontology_version`; optional timestamp, language, and context. Only `decision_log` / `onboarding_quiz` and ontology `v1.0` are accepted. Unknown properties are rejected. Decision text is nonblank and at most 4000 characters.
- **Model input whitelist:** `payloads.build_model_request()` validates the full input then keeps `decision_id`, `source_type`, `decision_text`, `ontology_version`, and `language`; it only forwards `context.history` if present. In ordinary Task 4 payloads history is absent.
- **Model output:** JSON with the matching `decision_id`, status `success` or `insufficient_evidence`, and exactly six trait objects in T01–T06 order. Trait names are fixed; each object includes a score/null, confidence, evidence array, situational factor/null, and context notes.
- **Status:** `success` iff at least one score is non-null; `insufficient_evidence` iff all are null. Enforced by semantic checks in `_validate_semantics()` in `src/decision_mirror/extraction/validation.py`.
- **Null/confidence/evidence:** a null score requires confidence exactly `0.0` and empty evidence; scored traits require evidence; null T01–T05 require explanatory notes. These semantic checks are in `validation.py`, and related constraints also appear in `schemas/extraction_output.schema.json`. T06 must be null when history is absent/empty.
- **Evidence grounding:** evidence is intended to be an exact quote. The validator warns (does not reject) when whitespace/quote-normalized evidence is missing from input; the evaluation grounding metric uses `evaluation.metrics.is_grounded()`.
- **Situational factor:** null or an object with `category` and `description`; categories are `financial_dependency`, `family_pressure`, `external_deadline`, `external_constraint`, `limited_alternatives`, `social_influence`, `low_stakes`, or `other`. It belongs to each trait output rather than a top-level response field.
- **Pipeline versions and result envelope:** `schemas/extraction_result.schema.json` defines a pipeline-owned envelope; `build_result_envelope()` constructs it from a stored completion and `classify_response()` outcome. New runs write these records to `evaluation/runs/<run_id>/result_envelopes.jsonl`, separate from the unchanged, verbatim `raw_responses.jsonl`. The envelope includes injected model/prompt version and hash, validation summary, and pipeline-only `error` status for API/format failures. The additional file is not part of resume-manifest validation; existing runs are not backfilled.
- **Malformed output:** `classify_response()` distinguishes `empty_response`, `not_json`, `schema_violation`, and `semantic_violation`; API errors are classified separately. Duplicate JSON keys and non-finite numeric values are rejected. A lenient recovery pass only marks whether fenced/prose-wrapped JSON could be recovered; it never substitutes recovered text. Evaluation records the invalid first response. The runner persists malformed completions as final raw responses and does not retry them.


### The HTTP contract, route by route

The API is in `src/decision_mirror/app/api.py`. Request and response models are
in `src/decision_mirror/app/schemas.py`, and the exported contract is
`docs/design/openapi.json`, generated from the code and checked by
`python scripts/export_openapi.py --check`. Every route needs a bearer token
except `POST /auth/register` and `POST /auth/login`; the routes that call a model
answer `503` with `Retry-After` when no client is configured.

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

The profile confidence field is nullable, and it is an evidence-quantity weight,
not a calibrated probability: `W / (W + k)` over the weights of the observations
behind the trait, with `k = 1.0`. It is null when no observation stands behind
the trait (for example, a quiz-only user), and the UI then says “Not enough
decisions yet”. T06 is not one score: it is one state per trait, computed from
the stored history as `docs/design/t06_policy.md` defines.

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

## 19. Prompts and their hashes

`prompts/extraction/registry.json` is the source of version, file, hash, status, parent and summary. `load_prompt()` refuses unknown versions and legacy prompts unless explicitly opted in. It calculates a SHA-256 digest for every loaded file and enforces the registered digest only when status is `frozen`. Never edit a frozen prompt in place; add a new version and changelog entry.

- **v2.0:** frozen, parent v1.3, selected for final evaluation. Registered SHA-256: `6f93b33da4bf2193641bb47156b1ca090a84f86f718e69085513aae4e6d280d7`.
- **v2.1:** draft, parent v2.0. It clarified causal evidence for factor categories and constraints; the dev organic factor-recall result was 66.7%, below the proposed 80% threshold, so it was not selected. Missed eligible factor ORG11; ORG05 was also missed but ambiguous and excluded from headline recall.
- The v2.1 prompt file's first heading still says “System Prompt v2.0”. The file is intentionally unchanged because its hash is recorded in the registry and its dev run manifest; the discrepancy is documented in the [prompt changelog](../prompts/extraction/CHANGELOG.md).
- **v2.2 (experimental):** frozen, parent v2.0, created 2026-12-20. It is v2.0 with the T04 minimum-evidence rule widened: the person's own description of the time taken, their hesitation or their immediacy can support a score, not only an explicit duration or a comparison with their usual pace. The external-deadline, analysis-volume and no-evidence guards and every band are unchanged, and v2.1's factor-causality paragraph is not carried over. **It is not the application default**; `DEFAULT_EXTRACTION_PROMPT` stays v2.0. Two local runs on the frozen evaluation set (100 dev, 56 held-out) did not improve on v2.0: dev exact-band unchanged at 67.1%, held-out 65.2% → 59.2% (readiness criterion pass → fail), T04 band hits 7/17 → 8/17 dev and 3/10 → 3/10 held-out. The results and the side effects outside T04 are in [the v2.2 experiment note](tasks/task-4-llm-extraction/08_prompt_v2_2_experiment.md).
- **v1.0–v1.3:** legacy prompt files in `prompts/extraction/legacy/`; retained for provenance, not official evaluation. The loader requires `allow_legacy=True`.

The v2.0 file sections are: (1) role and boundaries; (2) ontology and score direction for T01–T06; (3) trait vs preference vs situation vs constraint; (4) evidence tiers and confidence; (5) null scores; (6) source handling; (7) status/output shape; (8) self-authored examples; (9) final self-check. Design rationale and mapping to ontology are documented in [the prompt review](tasks/task-4-llm-extraction/03_extraction_prompts.md).

- `prompts/<role>/vX.Y.md` with `registry.json` (version, file, SHA-256, status, parent, summary) and
  `CHANGELOG.md`. `advisory/prompt_registry.py` loads a prompt and checks its hash.
- `scripts/freeze_role_prompts.py` freezes a version after a human review, recording the hash and
  adding the CHANGELOG line; `tests/test_prompt_files_match_registries.py` fails when a prompt file
  changes without its registry entry.
- `.gitattributes` pins the role folders to LF and the extraction prompts to CRLF, the form their
  recorded hashes were taken from.

## 20. The data in detail

### Gold sources and record shape

- **Quiz:** `data/gold/quiz_gold_v1.0.json` is the supplied Task 3 set: 25 questions × five answer options = 125 records. A record includes `record_id`, source/question/trait identifiers, scenario, selected answer text, `gold_value`, evidence, confidence, situational-factor and context fields. The gold target is one trait per record. Confidence is uniformly 0.70; the source materials record a 0.70/0.90 discrepancy.
- **Organic:** `data/gold/organic_gold_v1.0.json` has 20 transcribed narratives from §9 of `docs/ontology/Decision_Mirror_Trait_Ontology_Complete.pdf`. Each record includes `record_id`, `decision_text`, `gold_traits` (T01–T06 values/confidence), `gold_evidence`, gold factor, an edge-case reference, and ambiguity flag/note. Dashes/null source values remain null; some retain nonzero confidence.
- **Edge cases:** `data/gold/edge_cases_v1.0.json` has 11 self-authored behavior tests: insufficient evidence, constraints, conflicting motivations, emotional/analytical cues, contradictions, multi-trait signals, unsupported history claims, long narratives, and embedded instruction attempts. Its `expected` object describes behaviors (for example expected status, null/non-null traits, factor presence, confidence ceiling), not numeric gold scores.

### Split and eval-set construction

`data/processed/split_v1.json` stores exact IDs and seed 42. For quiz records, two of each trait's five question IDs are held out; all five answer records for each question stay together, giving 75 dev and 50 held-out. Organic assignment holds out two records linked to ontology §10 edge cases plus four without such references, giving 14 dev and 6 held-out. All 11 self-authored edge cases are dev-only. The exact assignments, not a fresh sample, are used by the runner.

`data/processed/eval_set_v1.json` has 156 items (125 quiz, 20 organic, 11 edge). Each item has `item_id`, `gold_set`, `split`, `payload`, and `gold`. Quiz gold has a `target_trait`, six `traits` slots, optional factor, and ambiguity marker; organic gold has trait map/factor/ambiguity; edge gold has null trait slots plus `expected`.

The builder creates quiz model-facing text as `Scenario: ...` plus `Selected answer: ...`; organic and edge model-facing text comes from the narrative. It retains gold in the eval record for local scoring, but `build_model_request()` only sends allowed input fields. Thus the model sees the decision ID, source type, decision text, ontology version, language, and only explicitly supplied history. It does **not** receive gold values, evidence annotations, target trait, answer-choice list, `user_id`, timestamp, or quiz `question_id`. Other quiz options are not copied into the selected-answer narrative.

`data/processed/MANIFEST.json` fingerprints each gold file, the frozen split, and the generated eval set using SHA-256. `data/gold/CHECKSUMS.txt` separately records the quiz gold digest. `docs/tasks/task-4-llm-extraction/TASK4_MANIFEST.json` records SHA-256 values for the Task 4 contracts, prompt, data, runs, and metrics.


### The scripts that build and read it, one by one

All commands below use the repository root as the working directory. `run_extraction.py`, `evaluate_run.py`, `compare_runs.py`, and `evaluate_supplementary.py` define command-line parsers. `build_eval_set.py`, `build_task4_report.py`, and `update_file_structure.py` have no `--help` implementation: passing `--help` to them runs their normal operation.

### `scripts/build_eval_set.py`

- **Purpose and CLI:** rebuild the unified evaluation set and its manifest. No flags or arguments.
- **When run:** (1) reads the three gold files and frozen split; (2) maps quiz records through `build_quiz_payload()` in `src/decision_mirror/extraction/payloads.py`, while organic/edge payloads are assembled locally; (3) assigns split and gold fields in `build_eval_set()`; (4) writes `data/processed/eval_set_v1.json`, computes SHA-256 for the gold files, split, and eval set, then writes `data/processed/MANIFEST.json`.
- **Inputs:** `data/gold/quiz_gold_v1.0.json`, `data/gold/organic_gold_v1.0.json`, `data/gold/edge_cases_v1.0.json`, `data/processed/split_v1.json`.
- **Outputs:** `data/processed/eval_set_v1.json` and `data/processed/MANIFEST.json`.
- **Validation, refusal, and exit:** the script does not invoke JSON Schema validation; the eval-set tests check the generated payloads and determinism. A missing/malformed source fails with an uncaught Python error (non-zero process exit); success exits 0. No API, retry, or resume logic.

### `scripts/run_extraction.py`

- **Purpose:** send one batch of evaluation items to Groq and resume a persistent run.
- **Flags and defaults:** `--prompt` (required; no default); `--set {quiz,organic,edge,all}` (required); `--split {dev,heldout,all}` (required); `--batch-size` (10, permitted 1–10); `--model` (unset means `GROQ_MODEL`, then `openai/gpt-oss-20b`); `--status` (false); `--dry-run` (false); `--retry-api-failures` (false); `--new-run` (false). `-h/--help` is provided by `argparse`.
- **Environment defaults:** `GROQ_TEMPERATURE=0`, `GROQ_MAX_TOKENS=4096`, `GROQ_REASONING_EFFORT=medium`, `REQUEST_DELAY_SECONDS=3`; see [`.env.example`](../.env.example). The call itself goes through `src/decision_mirror/common/gateway.py`, which needs the keys for Cloudflare Workers AI (primary) or Groq (fallback); a provider with no keys is skipped with one startup warning.
- **When you run it:** (1) `--status` reports existing run folders and exits before prompt checks; (2) for run/dry-run requests, checks registry status and requires a `frozen` prompt for `heldout` or `all`, then loads the prompt; (3) reads and hashes the eval set, filters by set/split, and derives the run ID; (4) builds/compares the manifest and reads saved response/attempt JSONL; (5) selects pending items (or prints them for `--dry-run`); (6) calls `run_item()` in `pipeline.py` for each item; (7) appends the verbatim completion and a separate schema-shaped envelope, or logs API failures and writes an explicit error envelope; (8) reports strict-valid counts.
- **Inputs:** eval set, registered prompt, environment, and—on resume—existing run manifest and JSONL files.
- **Outputs:** a folder under `evaluation/runs/` containing `manifest.json`, `raw_responses.jsonl`, `attempts.log.jsonl`, and—on new runs—`result_envelopes.jsonl`. The raw-response JSONL format is unchanged and the envelope file does not participate in resume-manifest checks. Existing runs are not backfilled. Each raw record includes item ID, verbatim response, reasoning when separately returned, finish reason, usage, latency, timestamp, request hash, model/prompt data, and attempt count.
- A completed raw response is synced before classification or envelope construction. Envelope failures are recorded with their type and `item_id` in `attempts.log.jsonl`, while the raw record remains saved. API-error envelopes can be followed by a success envelope after resume; multiple rows per `decision_id` are valid, and the last row is the current envelope.
- **Resume and mismatches:** already completed item IDs are skipped; duplicate final IDs and invalid JSONL fail. Partial final JSONL tails are repaired on normal resume. An existing run without a manifest is refused. A manifest mismatch in prompt/version hash, model/settings, response format, eval-set hash, split, or batch size is refused with guidance to change nothing or use `--new-run`; new runs preserve old folders.
- **Rate limits and malformed responses:** typed 429s are attempted up to three times, honoring `Retry-After` when supplied and sleeping between attempts; after the third, completed work is retained, the item remains pending, and the script returns **3**. Other transient API failures get in-invocation retries only with `--retry-api-failures` (up to three attempts). Completed malformed model text is still saved as a final response and is not called again; evaluation reports it as invalid.
- **What it refuses / does not enforce:** refuses legacy or unknown prompts, non-frozen prompts for `heldout`/`all`, frozen prompts whose registered hash differs, invalid batch sizes, missing/invalid existing run state, and mismatched resume configuration. The guard applies to `--dry-run` and `--new-run`; `--status` remains available for existing runs. Normal success/incomplete batch returns 0; quota exhaustion returns 3; caught `ValueError`/`RuntimeError` returns 2.

### `scripts/evaluate_run.py`

- **Purpose and CLI:** evaluate one saved run offline. `--run-id` is required; no default; `-h/--help` is supported.
- **When you run it:** (1) parses the run ID; (2) `evaluate_run()` in `evaluation/runner.py` reads the run manifest and raw JSONL; (3) verifies the manifest eval-set SHA-256 against the current eval-set file and joins saved responses to selected items; (4) attaches organic gold evidence from `data/gold/organic_gold_v1.0.json`; (5) calls `analyze_items()` in `evaluation/metrics.py`, which uses the strict contract validator; (6) writes metrics, per-item CSV, error log, schema-compliance JSON, tables, and difficult cases.
- **Inputs:** run manifest/raw responses, `data/processed/eval_set_v1.json`, organic gold.
- **Outputs:** six files under `evaluation/results/`: `metrics.json`, `per_item.csv`, `error_log.jsonl`, `schema_compliance.json`, `tables.md`, and `difficult_cases.md`.
- **Refusal and exit:** a missing run/input, invalid JSONL, duplicate/unknown response IDs, or eval-set hash mismatch fails; the hash error explicitly requires the original matching eval set. No API calls, resume, or response repair. Success returns 0; caught `OSError`, `ValueError`, or `KeyError` returns 2.
- For a recorded `heldout` or `all` run, the CLI emits a loud warning if its recorded prompt version is not currently registered as `frozen`; this does not block offline analysis of historical runs.

### `scripts/evaluate_supplementary.py`

- **Purpose and CLI:** write post-hoc supplementary analyses for saved runs. `--run-id` may be repeated; if omitted, the three Task 4 saved runs are analyzed.
- **Outputs:** `supplementary_metrics.json` and `supplementary.md` under each selected run's existing results directory. This is offline and does not rewrite `metrics.json` or `tables.md`.
- The outputs are explicitly labeled **post-hoc: added after dev and held-out results were seen**. The analyses cover quiz non-target scoring diagnostics, situational-factor category agreement, original/corrected quote normalizers, and question-cluster bootstrap intervals.
- The quiz off-target scoring denominator counts four possible non-target T01–T05 traits per item (the one target trait is excluded); T06 is excluded. Thus 75 dev quiz items have 300 possible slots and 50 held-out items have 200. This is descriptive, not an error rate, because quiz gold labels only the target trait.

### `scripts/compare_runs.py`

- **Purpose and CLI:** compare two saved run IDs on common gold items. Positional arguments `run_a` and `run_b` are both required; no defaults; `-h/--help` is supported.
- **When you run it:** (1) parses the two IDs; (2) calls `evaluate_run()` for each, thereby refreshing both runs' offline result directories; (3) `_paired_report()` in the script joins common IDs, filters by matching gold set, compares quiz target traits and organic T01–T05, and counts null transitions separately from paired numeric deltas; (4) writes JSON to `evaluation/comparisons/`.
- **Inputs/outputs:** the two runs and evaluator inputs; one paired comparison JSON. No API calls.
- **Refusal and exit:** propagates missing/hash-invalid/duplicate run failures to its handler; success returns 0, caught `OSError`, `ValueError`, or `KeyError` returns 2.

### `scripts/build_task4_report.py`

- **Purpose and CLI:** rebuild the Task 4 report and its freeze manifest. No flags or arguments.
- **When you run it:** (1) `validate_frozen_status()` checks that the registry records v2.0 as frozen with the expected hash and that both v1.0 contract docs say they are frozen; (2) loads and checks v2.0 dev, v2.0 held-out, and v2.1 dev metrics/manifests; (3) verifies the candidate is v2.1 and raw response counts match metrics; (4) reads gold/split/eval data, saved raw responses, and supplementary outputs; (5) overwrites the report and writes the Task 4 artifact manifest.
- **Inputs/outputs:** frozen registry/contracts, three metrics/manifests/runs, supplementary results, gold/split/eval data, and prompt text; report and Task 4 artifact manifest. No API calls. The report appends a separately labeled post-freeze addendum without changing headline numbers.
- **Refusal and exit:** aborts on a frozen-status/hash, run ID/prompt hash, candidate version, or response-count mismatch and on missing/malformed inputs. No CLI parser means `--help` does not display help: it runs the builder. Success exits 0; uncaught errors exit non-zero. The report's generated date changes on each run.

### `scripts/update_file_structure.py`

- **Purpose and CLI:** regenerate root `file_structure.txt`; no flags or arguments.
- **When you run it:** (1) starts at repository root; (2) `render_tree()` recursively lists entries, omitting `.venv`, `.git`, `__pycache__`, `.pytest_cache`, and `*.egg-info`; (3) adds descriptions to selected root folders; (4) overwrites `file_structure.txt`.
- **Inputs/outputs and exit:** current filesystem tree in, generated tree file out; no API. It has no argument parser, so `--help` runs the tree writer. Success exits 0; uncaught filesystem errors exit non-zero.

## 21. Evaluation explained, and the results

`evaluation/runner.py` matches raw responses to the eval set by `item_id`; `evaluation/metrics.py` calculates metrics. Partial runs include only responses actually present. Headline score metrics pair numeric gold with numeric predictions; misses and coverage are reported separately.

### Metrics and formulas

The five half-open score bands are `[0.0,0.2)`, `[0.2,0.4)`, `[0.4,0.6)`, `[0.6,0.8)`, `[0.8,1.0]`. `score_band()` maps a score using `min(int(score * 5), 4)`.

| Metric | Plain-language formula | Implementation |
|---|---|---|
| MAE | `sum(abs(gold - prediction)) / paired numeric count` | `score_metrics()` |
| Exact-band accuracy | Same-band pairs / paired numeric count | `score_metrics()` |
| Within-one-band rate | Pairs no more than one band apart / pairs | `score_metrics()` |
| Quadratic-weighted kappa | `1 - observed weighted band disagreement / expected disagreement`; squared band distance weighted by 1/16 | `quadratic_weighted_kappa()` |
| Spearman rho | Pearson correlation of average ranks (ties get average rank) | `spearman_rho()` and helpers |
| Direction accuracy | Same side of 0.5; excludes gold exactly 0.5; predicted 0.5 counts as lower side | `score_metrics()` |
| Polarity inversion | Opposite side of 0.5 **and** absolute score error > 0.2; rate denominator is paired numeric scores | `score_metrics()` |
| Bootstrap 95% interval | Percentile interval over 2,000 paired-record resamples, seed 42; undefined correlations omitted | `_bootstrap_ci()` |
| Target non-null rate | Non-null quiz target predictions / quiz target items present | `analyze_items()` |
| Missed-signal rate | Gold-non-null organic T01–T05 traits predicted null / gold-non-null traits | `analyze_items()` |
| Unsupported-inference rate | Non-null prediction on gold-null organic T01–T05 / gold-null opportunities | `analyze_items()` |
| Status accuracy | Model status matching status derived from any numeric gold trait | `_expected_status()` and `analyze_items()` |
| Factor precision/recall | Per-decision factor TP/(TP+FP) and TP/(TP+FN); category agreement checks whether predicted categories include gold category | `analyze_items()` |
| Evidence grounding | Grounded returned quotes / all returned quotes; empty evidence adds no quote | `normalize_quote()`, `is_grounded()`, `analyze_items()` |
| Confidence metrics | Distribution across non-null scored traits; organic confidence MAE only for unambiguous numeric gold with both confidence values | `analyze_items()` |
| Edge pass rate | Passed defined qualitative expected checks / all defined checks | `_expected_edge_checks()` and `analyze_items()` |
| Evidence token-overlap F1 | Multiset token-overlap F1 against organic annotation evidence; report-only, not a source-grounding metric | `_token_f1()` |

The evidence normalizer has a post-hoc fix: after the initial development results, it was changed to accept balanced surrounding quote delimiters in addition to collapsing whitespace, normalizing typographic quotes, and case-folding. The corrected evaluator was applied to all saved runs, with a regression test. The original implementation was recovered from Git and compared against the corrected official normalizer in the post-hoc supplement. `validation.py` independently emits an `evidence_not_grounded` warning using whitespace and quote normalization; it does not reject a response for that warning.

### Post-hoc analyses

The supplementary CLI emits files explicitly labeled **post-hoc: added after
dev and held-out results were seen**. Quiz non-target scores are an off-target
scoring diagnostic, not an error rate: quiz gold labels only one target trait,
so non-target quiz traits and T06 are unassessed against gold. Situational
factor precision, recall, and category agreement remain separate; category
agreement is reported among true positives with its denominator. The
supplement compares the recovered original and corrected quote normalizers
and resamples quiz answers by question cluster (five options per question).
There are only 15 dev and 10 held-out quiz question clusters, too few for
stable cluster-bootstrap intervals. Organic narratives remain record-level.
All detailed values and item-level quote status differences are in the
[post-freeze report addendum](tasks/task-4-llm-extraction/06_evaluation_report.md).

### Error taxonomy

`error_log.jsonl` can contain multiple rows per item. Severity/category rules are specified in [the evaluation method](tasks/task-4-llm-extraction/04_evaluation_method.md):

| Category | Meaning | Severity in the evaluation method |
|---|---|---|
| `malformed_output` | Empty/non-JSON output or schema/semantic validation failure. | Critical |
| `missed_signal` | Organic gold numeric trait is null in the model output. | Major |
| `unsupported_inference` | Organic T01–T05 gold-null trait is scored. | Major |
| `polarity_inversion` | Prediction is across 0.5 by more than 0.2. | Critical |
| `score_deviation` | Numeric prediction differs by one or more bands. | Minor (1), major (2), critical (3+) |
| `evidence_not_grounded` | Evidence quote does not occur in normalized input text. | Major |
| `context_confusion` | Factor missed, hallucinated, miscategorized, or constraint treated as trait evidence. | Major |
| `confidence_miscalibration` | Confidence ≥0.8 with score error of at least two bands. | Major |
| `status_error` | Model status differs from status implied by gold. | Major |
| `t06_violation` | T06 is non-null without history. | Major |
| `edge_case_failure` | A qualitative expected behavior check fails. | Major |
| `needs_manual_review` | Deterministic sample of exact-band-correct items for human evidence-support review; not an automated error finding. | Review |

### The 13 proposed readiness criteria

They remain proposed readiness criteria; approval for the report is recorded by Zeyad Refaey on 2026-12-09. A missing denominator is `not_applicable`, not a pass.

| Criterion | Threshold |
|---|---:|
| Strict schema-valid rate | ≥95% |
| Schema-valid or recovered diagnostic rate | ≥99% (recovered still means invalid output) |
| Quiz target non-null rate | ≥90% |
| Quiz exact-band accuracy | ≥60% |
| Quiz within-one-band rate | ≥90% |
| Quiz MAE | ≤0.15 |
| Quiz direction accuracy | ≥90% |
| Quiz Spearman rho | ≥0.80 |
| Quiz polarity-inversion rate | ≤2% |
| Evidence grounding | ≥98% |
| T06 violations | 0 |
| Edge-case pass rate | ≥80% |
| Organic situational-factor recall | ≥80% |

Organic `ambiguous_gold` records are omitted from headline organic scoring, missed/unsupported inference, status, factor detection, and confidence metrics. Their available numeric score comparisons are reported separately under `ambiguous_gold_score_metrics`; they are not discarded from the dataset. T06 is excluded from organic score metrics because scores are calculated for T01–T05 only, and the output contract requires null T06 without history.


### The results snapshot

Headline figures below were read from the stored `metrics.json` files, not transcribed from memory:

| v2.0 metric | Dev (`v2.0__openai-gpt-oss-120b__all-dev__5825600d`) | Held-out (`v2.0__openai-gpt-oss-120b__all-heldout__5825600d`) |
|---|---:|---:|
| Responses | 100 | 56 |
| Quiz numeric target pairs / target items | 73 / 75 | 46 / 50 |
| Quiz target non-null rate | 97.3% | 92.0% |
| Quiz exact-band accuracy | 67.1% | 65.2% |
| Quiz MAE | 0.073 | 0.069 |
| Quiz within-one-band rate | 100% | 100% |
| Organic situational-factor recall | 100% (3 TP, 0 FN) | 100% (1 TP, 0 FN) |
| Organic factor category agreement | 0% | 100% |
| Edge checks | 39/47 = 83.0% | Not applicable; no held-out edge cases |
| Strict schema validity | 100% | 100% |
| Evidence grounding | 100% (168/168 quotes) | 100% (93/93 quotes) |

Known weaknesses matter more than the headline alone: held-out organic recall is based on only six organic records and one positive factor; factor category agreement is 0% on dev; quiz scores compress toward inner bands; quiz tasks are short/templated; T04 exact-band accuracy is only 33.3% held-out (MAE 0.128); model confidence is not calibrated; and human evidence cross-review is outstanding. The complete result tables and caveats are in the [Task 4 evaluation report](tasks/task-4-llm-extraction/06_evaluation_report.md).

**Post-hoc only:** quiz off-target scoring was 12.0% (36/300) for v2.0 dev,
15.5% (31/200) for v2.0 held-out, and 12.0% (36/300) for v2.1 dev. Each
denominator counts four possible non-target T01–T05 traits per quiz item,
excluding the target trait and T06. These are not error rates because
non-target gold labels do not exist. Existing
situational-factor metrics separately report precision/recall/category
agreement: v2.0 dev TP/FP/FN = 3/2/0, precision 60%, recall 100%, agreement
0/3; held-out = 1/1/0, 50%, 100%, agreement 1/1; v2.1 dev = 2/2/1, 50%,
66.7%, agreement 0/2. Full item details and bootstrap comparisons are in the
post-freeze report addendum and per-run supplementary reports.

## 22. Invariants and do not do this

1. Never edit gold files, the three checked-in `raw_responses.jsonl` files listed in the inventory, frozen prompts, or `data/processed/split_v1.json` after runs have begun.
2. Never use a non-frozen prompt for held-out evaluation. The runner enforces `frozen` status for `heldout` and `all` selections, including dry runs and new runs; status-only queries remain available.
3. Do not resume a run after changing the model, prompt/version hash, evaluation set, split, batch size, or other manifest-checked settings. Use a new run instead.
4. Do not copy gold fields into model-facing payloads, prompt text, or API requests.
5. Do not treat recovered JSON as valid output, model confidence as calibrated probability, or the held-out organic estimate as statistically stable.
6. Do not assign T06 from one narrative or a claim such as “I always do this”; Task 4 supplies no longitudinal history.
7. Do not turn situational factors into stable user traits. The downstream handoff recommends an explicit, validated relative weighting policy.
8. Observations are append-only; account deletion is the only permitted deletion path.
9. Every storage method takes `user_id` first and scopes reads/writes to that user.
10. Tunable values exist only in `src/decision_mirror/common/config.py`.
11. Synthetic records are always labelled and use `SYN_`-prefixed identifiers.
12. The quiz answer key never reaches a client.
13. Task 5 code makes no LLM or network call.
14. Stored decision and approval dates are timezone-aware UTC datetimes.


### Tests, and what each suite is for

- `python -m pytest -q` runs the offline suite: every model is a fake and nothing reaches a network.
  Current state: 1446 passed, 0 failed, 1 skipped (the skipped one is the old-row check in `tests/test_e2e_data_layer.py`, which only applies to the upgraded database).
- The suites worth knowing: `tests/test_api_endpoints.py` (every endpoint),
  `tests/test_error_paths.py` (nine failure modes per endpoint), `tests/test_concurrency.py` (two
  requests at once), `tests/test_stage5_choice.py` (the chosen option),
  `tests/test_prompt_files_match_registries.py` (prompt hashes),
  `tests/test_json_mode_fallback.py` (a provider without JSON mode).
- Frontend: `npx tsc --noEmit` and `npm run build`. There is no frontend test runner, so a screen
  change is checked in the browser.
- Data layer: `tests/test_storage_migration.py` (every schema shape, the backup, the refusal),
  `tests/test_time_canonical.py` (one timestamp shape, the local day), `tests/test_data_integrity.py`
  (constraints, evidence origin), `tests/test_stage4_concurrency_and_login.py` (two approvals at
  once, the sign-in limit, token lifetime) and `tests/test_e2e_data_layer.py` (the whole journey on
  a fresh database and on the oldest shape, upgraded by opening it).

## 23. How-to recipes

### Run the next 10 items in a dev run

Preview first, then run the same command again for successive pending batches. This command makes API calls when items are pending:

```bat
.\.venv\Scripts\python.exe scripts\run_extraction.py --prompt v2.0 --model openai/gpt-oss-120b --set all --split dev --batch-size 10 --dry-run
.\.venv\Scripts\python.exe scripts\run_extraction.py --prompt v2.0 --model openai/gpt-oss-120b --set all --split dev --batch-size 10
```

Repeat the second command until `RUN COMPLETE`; completed IDs are skipped.

### Check run status

```bat
.\.venv\Scripts\python.exe scripts\run_extraction.py --prompt v2.0 --model openai/gpt-oss-120b --set all --split all --status
```

`--status` lists all run folders and does not instantiate the API client.

### Evaluate a saved run

```bat
.\.venv\Scripts\python.exe scripts\evaluate_run.py --run-id v2.0__openai-gpt-oss-120b__all-dev__5825600d
```

This is offline and refreshes the six files in that run's results folder. A
held-out or `all` run whose recorded prompt is not currently registered as
frozen emits a loud warning; evaluation still completes for historical runs.

### Regenerate supplementary analyses

The post-hoc command reads saved runs and existing metrics without API calls:

```bat
.\.venv\Scripts\python.exe scripts\evaluate_supplementary.py
```

It writes only `supplementary_metrics.json` and `supplementary.md` under each
selected run's result directory; it does not overwrite `metrics.json` or
`tables.md`. Outputs are labeled **post-hoc: added after dev and held-out
results were seen**.

### Compare two prompt versions

First obtain saved dev runs for both versions; do not use held-out to iterate. Then compare:

```bat
.\.venv\Scripts\python.exe scripts\compare_runs.py v2.0__openai-gpt-oss-120b__all-dev__5825600d v2.1__openai-gpt-oss-120b__all-dev__5825600d
```

Comparison/evaluation makes no API calls, but it regenerates the two result folders and writes a paired comparison JSON.

### Add a prompt version

1. Create a new prompt file; do not edit `extraction_v2.0.md` in place.
2. Add a registry entry with unique version, parent, file path, status, date, summary, and the file's byte-level SHA-256; document the change in `prompts/extraction/CHANGELOG.md`.
3. Run `python -m pytest -q tests/test_prompt_loader.py tests/test_prompt_leakage.py` and review output/ontology alignment. The leakage test inspects every registry entry with `draft` or `frozen` status.
4. Run dev evaluation, review errors and cross-review sample; only after approval should a candidate be frozen and considered for held-out evaluation.

### Add a new gold set

Do not modify existing versioned gold or the frozen split. Add a separately versioned source file and provenance note; define its payload and annotation shape; update `scripts/build_eval_set.py` to map it (the current builder explicitly enumerates the three current sets); add a new split/eval-set version and manifest rather than silently changing v1; add schema/leakage/determinism tests; and approve/freeze the new split before making API calls. **UNVERIFIED:** no general plugin mechanism or automated new-set migration exists; this is a repository-change recipe, not an already-supported command.

### Reproduce the final report from a fresh clone

The committed runs permit offline reproduction; this sequence uses no API key. Use PowerShell's venv Python directly if activation is blocked.

```bat
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe scripts\evaluate_run.py --run-id v2.0__openai-gpt-oss-120b__all-dev__5825600d
.\.venv\Scripts\python.exe scripts\evaluate_run.py --run-id v2.0__openai-gpt-oss-120b__all-heldout__5825600d
.\.venv\Scripts\python.exe scripts\evaluate_supplementary.py
.\.venv\Scripts\python.exe scripts\build_task4_report.py
```

The report builder regenerates the report date and `TASK4_MANIFEST.json`; compare regenerated metrics with the committed values in the manifest before relying on the result. It also writes the post-freeze addendum from the supplementary files; report headline numbers remain unchanged.

### Run Task 5 synthetic and quiz generators

```bat
.\.venv\Scripts\python.exe scripts\make_synthetic_users.py --seed 42
.\.venv\Scripts\python.exe scripts\build_quiz_content.py
```

### Run the Task 5 secret scan and Gate 1 tests

```bat
.\.venv\Scripts\python.exe scripts\check_secrets.py
.\.venv\Scripts\python.exe -m pytest -q tests/test_gate1_profile_engine.py
```

The line-ending note exists because frozen Task 4 files were hashed with CRLF
byte sequences. `.gitattributes` restores CRLF for exactly the listed manifest
artifacts without changing the manifest or Task 4 source bytes.

## 24. FAQ and troubleshooting

| Symptom | What to do |
|---|---|
| Quota/rate-limit stop | Exit code **3** means 429 persisted through three attempts. Wait for quota, rerun the identical command, and let the runner resume the pending item. Completed responses remain saved. |
| PowerShell says scripts are disabled | Run `.\.venv\Scripts\python.exe -m pytest -q` (or invoke another command with that interpreter) rather than `Activate.ps1`. |
| Frozen prompt SHA-256 mismatch | Do not edit the prompt or registry hash to silence it. Restore the exact registered prompt or create a new version; the loader intentionally refuses altered frozen bytes. |
| Resume manifest mismatch | Keep all recorded settings the same or pass `--new-run`; that creates a timestamp-suffixed run and preserves prior files. |
| Evaluation-set hash mismatch | Restore the eval set associated with that run. Do not regenerate or modify the split/eval set to force an old run to evaluate. |
| Missing API key | Review `.env.example`, create local `.env` from it, and add your own `GROQ_API_KEY` without printing or committing the secret. Offline evaluation does not need it. |
| `--help` appears to execute work | `build_eval_set.py`, `build_task4_report.py`, and `update_file_structure.py` have no CLI parser; do not pass `--help` to them unless you intend their normal file-writing action. |
| pytest fails with SHA-256 mismatch on Linux/macOS | The root `.gitattributes` checks out the 13 CRLF-frozen Task 4 files with `eol=crlf`; verify the manifest in the recorded CRLF form. |

## 25. Open items and limitations

- Team-lead approval is recorded in the Task 4 report: Zeyad Refaey on 2026-12-09.
- Completed by two reviewers (Mohamed Ali, Shams) on 20 items, 90% agreement (18/20). The frozen `cross_review.csv` stays `PENDING` and untouched; the human verdicts and independence limits are in [`wp5_human_review_summary.md`](./tasks/task-5-profile-engine/notes/wp5_human_review_summary.md).
- Quiz confidence gold has a documented 0.70/0.90 source inconsistency; organic gold is only 20 records; edge checks are self-authored; and the held-out organic split is only six records.
- `docs/tasks/task-4-llm-extraction/07_handoff_to_profile_aggregation.md` expects downstream aggregation to keep T01–T05 evidence distinct from context, treat confidence as relative evidence weight only after defining policy, down-weight contextual observations via a documented policy, and leave T06 null until a future history-capable contract.
- The question-cluster bootstrap has only 15 dev / 10 held-out clusters and does not provide stable intervals. The original/corrected normalizer comparison is complete; the corrected normalizer remains official.
- The v2.1 prompt heading discrepancy (“System Prompt v2.0”) is documented in the prompt changelog and intentionally left unchanged because its hash is recorded in the registry and run manifest.
- `00_team_review.md` is retained as historical review material; its initial planning-state findings are not a current implementation status.
- **UNVERIFIED:** the Task 4 source archive's original assignment requirements were not independently reconciled against every final implementation detail; this guide relies on current repository code and checked-in Task 4 Markdown/specifications.
- Advisory and retrieval were placeholders at Task 5 and are implemented now; their output quality is not evaluated yet.
- Sign-in credentials are deferred to the API layer; `users` contains only repository identity fields.
- Settings are PROPOSED and remain unvalidated on real users.

## 26. History: how the tasks built this

The application did not arrive in one piece. Task 5 built the profile engine and the foundations
under it, and each work package below left its own policy, fixtures and tests behind. Read it when
you need to know why a threshold is what it is.

### WP4a Omar reference scenario

| Checklist item | Status found | Outcome |
|---|---|---|
| 1. Scenario file and synthetic labeling | MISSING | Added the scenario; all nine records are explicitly synthetic. |
| 2. Nine decisions, fields, dates, and invented descriptions | MISSING | Added nine fully scored records (one documented null), ascending past dates, and passed the normalized substring scan against quiz, organic, and edge-case text. |
| 3. T06 checkpoint table, counts, and exclusions | MISSING | Added both checkpoints, per-trait usable counts, and the exclusion reasons. |
| 4. Independent T06 recomputation | MISSING | Recomputed all traits at both checkpoints with a throwaway script outside the repository; T01 is 0.90 at four decisions and 0.74 at nine. |
| 5. Correct values and arithmetic | OK | No prior scenario values existed; the authored values match the formula and include the mean, squared-deviation sum, variance, SD, and final calculation. |
| 6. Machine-readable JSON block | MISSING | Added the final JSON block and verified its decision rows and checkpoint values against the Markdown tables. |
| 7. Frozen-file diff | OK | No frozen Task 4 or evaluation files were changed. |

Files added: [`00_task5_brief.md`](./tasks/task-5-profile-engine/00_task5_brief.md),
[`01_task5_schedule.md`](./tasks/task-5-profile-engine/01_task5_schedule.md),
[`omar_reference_scenario.md`](./tasks/task-5-profile-engine/source/omar_reference_scenario.md),
and [`lead_fix_decisions.md`](./tasks/task-5-profile-engine/notes/lead_fix_decisions.md).
The two Task 5 Markdown source files are text-preserving copies of the checked-in
PDFs. Files changed: this guide, [`README.md`](../README.md), and
[`file_structure.txt`](../file_structure.txt). `requirements.txt` already contains
only direct, used dependencies at their installed pinned versions, so it was
left unchanged.

This deliverable adds no dedicated pytest module; run the repository suite from PowerShell with:

```bat
.\.venv\Scripts\python.exe -m pytest -q
```

The full suite passed: `97 passed in 4.97s`. The scenario calculations and JSON/table parity were separately checked with a throwaway local Python script; no API call is needed.

### WP1 Shared models and configuration

| Checklist item | Status found | Outcome |
|---|---|---|
| 1. Shared models and extra-field policy | MISSING | Added strict Pydantic domain models with `extra="forbid"` in `src/decision_mirror/common/models.py`. |
| 2. Required enums and SituationalCategory parity | MISSING | Added all required enums; category values match the extraction-output schema exactly. |
| 3. Required WP1 model fields and envelopes | MISSING | Added extraction, observation, record, error, and validation models with separate decision and approval dates. |
| 4. Semantic and trait validators | MISSING | Added null-score, evidence, field, trait-order/name/status, and T06 history rules. |
| 5. Single settings object and validation | MISSING | Added plain-Pydantic `Settings` with `DM_*` environment overrides and no `pydantic-settings` dependency. |
| 6. Model and config tests | MISSING | Added fixture round-trip/rejection and validator tests plus config default/override/invalid tests. |
| 7. Pinned dependency | MISSING | Pinned installed Pydantic `2.14.1`; existing direct dependencies remain pinned. |
| 8. WP1 documentation | MISSING | Added `notes/wp1_models_config.md` with the model list, example, and settings table. |
| 9. Tunables outside modules | OK | Tunable WP1 values are declared only in `common/config.py`; the existing frozen extraction fake score is not a configuration value. |
| 10. Frozen-file integrity | OK | Verified all 37 entries in `TASK4_MANIFEST.json`; no frozen file changed. |

Files changed or created: [`models.py`](./../src/decision_mirror/common/models.py),
[`config.py`](./../src/decision_mirror/common/config.py),
[`test_models.py`](./../tests/test_models.py),
[`test_config.py`](./../tests/test_config.py),
[`wp1_models_config.md`](./tasks/task-5-profile-engine/notes/wp1_models_config.md),
this guide, [`README.md`](../README.md), and `requirements.txt`.

Run this work package's tests from the activated project environment:

```bat
pytest -q tests/test_models.py tests/test_config.py
```

### WP2 Storage layer design

| Checklist item | Status found | Outcome |
|---|---|---|
| 1. Required tables and keys | WRONG | Rebuilt the design around `users`, `sessions`, `chat_messages`, `observations`, and `extraction_results`, including primary and foreign keys. |
| 2. Names match WP1 models | WRONG | Reconciled model fields and storage columns; document now separately lists every model-to-column mapping and JSON adaptations. |
| 3. Repository signatures and observation API | WRONG | Added repository interfaces with `user_id` first and observation append/read-only methods. |
| 4. Append-only enforcement | WRONG | Documented database triggers plus Python's absence of observation update/delete methods and the whole-user deletion exception. |
| 5. Full user deletion | WRONG | Added `delete_user(user_id)` rules covering every row for only that user. |
| 6. Session lifecycle and quiz observations | WRONG | Documented approved-only extraction/observations, rejected chat retention, pending no extraction, and quiz source values. |
| 7. Extraction provenance | WRONG | Documented `prompt_version`, `prompt_sha256`, and `model_version` on each extraction result. |
| 8. Separate ISO-8601 UTC dates | WRONG | Added separate `decision_date` and `approval_date` columns and UTC string format. |
| 9. SQLite and parameterized SQL rules | WRONG | Documented standard-library `sqlite3`, foreign keys, and parameterized queries only. |
| 10. Open questions | WRONG | Added a short open-questions section. |
| 11. No storage implementation | OK | No files under `src/decision_mirror/storage/` were added or changed. |

Files changed: [`wp2_storage_design.md`](./tasks/task-5-profile-engine/notes/wp2_storage_design.md),
[`lead_fix_decisions.md`](./tasks/task-5-profile-engine/notes/lead_fix_decisions.md),
this guide, [`README.md`](../README.md), and `file_structure.txt`.

This deliverable has no dedicated storage tests. Run the existing repository suite from PowerShell:

```bat
pytest -q
```

### WP7 Security and privacy baseline

| Checklist item | Status found | Outcome |
|---|---|---|
| 1. Security threat table | MISSING | Added [`security_baseline_stage_ab.md`](./design/security_baseline_stage_ab.md) with all seven required threats, controls, requirement mappings, tests, and OWASP references. |
| 2. Privacy notice | MISSING | Added [`privacy_notice_draft.md`](./design/privacy_notice_draft.md) as a plain-language DRAFT for supervisor review, covering collection, external LLM processing, visibility, retention, and deletion. |
| 3. Secret scanner | MISSING | Added [`check_secrets.py`](../scripts/check_secrets.py) for tracked Groq keys, non-empty Groq assignments, private-key blocks, and tracked `.env` files; findings include file and line without secret values. |
| 4. Scanner throwaway-repository proof | MISSING | The baseline test module includes temp-git-repository fixtures that verify fake secrets fail safely and untracked secrets are excluded. |
| 5. Repository baseline tests | WRONG | Added repository scanner, `.gitignore`, and empty `.env.example` assertions to [`test_security_baseline.py`](../tests/test_security_baseline.py). |
| 6. Storage isolation scope | OK | No storage implementation or other storage work package files were touched. |
| 7. Frozen Task 4 files | OK | Frozen files remain limited to the Task 4 manifest and were verified by SHA-256 before Task 5 changes. |

**Authored by: coding agent — 2026-12-04**

Wave 2 verification now uses the merged real SQLite storage layer:

- [`test_user_isolation.py`](../tests/test_user_isolation.py) creates separate A and B users and exercises every abstract method from the storage repository interfaces, including account deletion with B's data retained.
- The isolation suite also checks cross-user reads and updates, quiz/decision observations, extraction results, chat messages, and SQL-like text stored verbatim.
- [`test_sql_construction_static.py`](../tests/test_sql_construction_static.py) parses every Python file under `storage/` with `ast` and rejects f-strings, `BinOp(Add)`, `BinOp(Mod)`, `.format()` calls, and non-literal SQL arguments used with SQLite execute methods.
- The targeted security suite passed with `24 passed`; the full pytest suite passed with `302 passed, 1 skipped`.
- No storage implementation weakness was found, so no storage code or decision-log entry was required for this prompt.

Run the narrow baseline test and repository scanner with:

```bat
.\.venv\Scripts\python.exe -m pytest -q tests/test_security_baseline.py
.\.venv\Scripts\python.exe scripts/check_secrets.py
```

### WP6 Quiz content and key

| Checklist item | Status found | Outcome |
|---|---|---|
| 1. Gold checksum and unchanged file | OK | `quiz_gold_v1.0.json` matches `CHECKSUMS.txt` at SHA-256 `fc0c39...faba8`; no gold-file diff was made. |
| 2. Deterministic builder | MISSING | Added [`build_quiz_content.py`](../scripts/build_quiz_content.py); it reads gold read-only and writes three deterministic outputs. |
| 3. Client-safe content | MISSING | [`quiz_content_v1.json`](../data/processed/quiz_content_v1.json) contains 25 questions and 5 options each. Per-question objects contain only `question_id`, `scenario`, and `option_id`/`text` options. |
| 4. Option-position protection | WRONG | Gold A-E positions correlate directly with ascending anchors, so the builder uses fixed seed 42 and records both the seed and exact displayed order for every question. |
| 5. Server-side key | MISSING | [`quiz_key_v1.json`](../data/processed/quiz_key_v1.json) has all 125 question-option pairs with exact gold trait IDs and values. |
| 6. Output manifest | MISSING | [`quiz_MANIFEST.json`](../data/processed/quiz_MANIFEST.json) records the gold, content, and key SHA-256 hashes. |
| 7. Quiz content tests | MISSING | [`test_quiz_content.py`](../tests/test_quiz_content.py) checks structure, forbidden content fields, exact key parity, fixed display order, hashes, and deterministic rebuilding. |
| 8. Client key isolation | OK | No source or server code reference to `quiz_key_v1.json` was found under client-facing paths. |
| 9. Frozen Task 4 files | OK | All frozen Task 4 manifest artifacts retain their recorded SHA-256 values. |

Run the focused test and regenerate the assets with:

```bat
.\.venv\Scripts\python.exe -m pytest -q tests/test_quiz_content.py
.\.venv\Scripts\python.exe scripts/build_quiz_content.py
```

### WP4b T06 policy

| Checklist item | Status found | Outcome |
|---|---|---|
| 1. PROPOSED policy file | MISSING | Created [`t06_policy.md`](./design/t06_policy.md) as `PROPOSED`. |
| 2. Per-trait eligible history and no LLM extraction | MISSING | Documented approved, non-null-for-trait, non-situational eligibility and explicit no-LLM extraction rule. |
| 3. Population-SD formula and sample open point | MISSING | Documented population variance/SD and why it is used; sample-SD remains an open point. |
| 4. Tiers and setting names | WRONG | Documented hidden/moderate/strong boundaries using `t06_min_usable`, `t06_strong_at`, and the 4/8 defaults. |
| 5. Shift rule and synthetic calibration | MISSING | Documented splitting, too-short behavior, six histories, all 12 parameter pairs, and the selected 4/0.15 calibration. |
| 6. Omar scenario consistency | OK | Independently recomputed both checkpoints outside the repository; scenario and JSON values agree. |
| 7. T06 outside aggregation engine | OK | Policy explicitly states T06 is not part of `profiling/aggregation.py`. |
| 8. No profiling implementation file in this work package | OK | No file was added under `src/decision_mirror/profiling/`; its existing `__init__.py` is unchanged. |

Files changed or created: [`t06_policy.md`](./design/t06_policy.md),
[`config.py`](../src/decision_mirror/common/config.py),
[`test_config.py`](../tests/test_config.py),
[`lead_fix_decisions.md`](./tasks/task-5-profile-engine/notes/lead_fix_decisions.md),
this guide, and [`README.md`](../README.md).

Run the WP4 policy/config checks and full suite from the activated environment:

```bat
pytest -q tests/test_config.py
pytest -q
```

### WP4c T06 engine

The T06 implementation is in
[`self_consistency.py`](../src/decision_mirror/profiling/self_consistency.py).
It computes population-SD values and shift flags only for approved, non-null,
non-situational per-trait observations. The function is pure and reads thresholds
and calibration settings from `Settings`; it is not part of aggregation.

Run the focused T06 tests and full suite:

```bat
.\\.venv\\Scripts\\python.exe -m pytest -q tests/test_self_consistency.py
.\\.venv\\Scripts\\python.exe -m pytest -q
```

### WP3 Aggregation policy and oracle fixtures

| Checklist item | Status found | Outcome |
|---|---|---|
| 1. PROPOSED policy file | WRONG | Kept [`aggregation_policy.md`](./design/aggregation_policy.md) and removed mismatched/conflicting settings while preserving its PROPOSED status. |
| 2. Null and insufficient rules | OK | The policy specifies null-dropping, no midpoint replacement, and insufficient output with zero confidence. |
| 3. Observation weighting and recency | WRONG | Corrected the policy to the baseline `k = 1.0` and documented source, situational, category-independent, and recency rules. |
| 4. Weighted mean and T06 exclusion | OK | The policy specifies weighted mean and explicitly excludes T06 observations and aggregation. |
| 5. Confidence formula and properties | WRONG | Changed to `C = W / (W + 1.0)`, with numeric reference values and property statements. |
| 6. Quiz/decision disagreement | OK | The policy states that the weighted mean is the only rule and neither source is overridden. |
| 7. Setting-name consistency | FIXED | Added the v1 `confidence_k = 1.0` setting to `common/config.py`; aggregation reads it and the environment override `DM_CONFIDENCE_K`. |
| 8. Oracle fixture coverage | WRONG | Rebuilt [`aggregation_oracle.json`](../tests/fixtures/aggregation_oracle.json), recomputed values and arithmetic, corrected observation shape, and marked every case `added_by_lead_fix: true`. |
| 9. Independent recomputation | OK | Recomputed every case outside the repository and corrected confidence values from `k = 1.5` to `k = 1.0`. |
| 10. Open-points document | MISSING | Added [`wp3_open_points.md`](./tasks/task-5-profile-engine/notes/wp3_open_points.md) stating no rules remain unsettled. |
| 11. Profiling implementation | FIXED | Verified and retained `src/decision_mirror/profiling/aggregation.py`; corrected the Settings contract and fixture/test field mismatch required to execute the implementation. |

Files changed or created: [`aggregation_policy.md`](./design/aggregation_policy.md),
[`aggregation_oracle.json`](../tests/fixtures/aggregation_oracle.json),
[`wp3_open_points.md`](./tasks/task-5-profile-engine/notes/wp3_open_points.md),
[`lead_fix_decisions.md`](./tasks/task-5-profile-engine/notes/lead_fix_decisions.md),
this guide, and [`README.md`](../README.md).

Run the repository suite from PowerShell:

```bat
pytest -q
```

### WP5 Agent evidence review

Two independent coding-agent passes reviewed the 20 Task 4
`needs_manual_review` items listed in `human_review/review_pass1_agent.csv`
and `human_review/review_pass2_agent.csv`. Both passes judged 19 items
`supported` and 1 item (`ORG07::T02`) `partially supported`; agreement was
100.0% and no grounding check failed.

The comparison is recorded in
[`wp5_agent_review_summary.md`](./tasks/task-5-profile-engine/notes/wp5_agent_review_summary.md).
These passes are technical agent reviews, not human approvals. Mohamed Ali
and Shams completed their human reviews. The human review is completed by two
reviewers on 20 items with 90% agreement; independence limits are documented
in [`wp5_human_review_summary.md`](./tasks/task-5-profile-engine/notes/wp5_human_review_summary.md).

### WP5 Session state machine

The pure session lifecycle module is at
[`state.py`](../src/decision_mirror/sessions/state.py).
It allows only `pending -> approved` and `pending -> rejected`; approved and
rejected states are final. Approval sets `approval_date` and preserves
`decision_date`, while rejection changes only `status`. Reminder calculations
use the caller-provided time and `Settings.reminder_days`, with no clock or I/O.

Regression coverage is in
[`test_session_state.py`](../tests/test_session_state.py),
including every status/event combination and exact reminder boundaries.

### WP8 Synthetic data generator

**Authored by: coding agent — 2026-12-04**

The WP8 generator is in
[`synthetic.py`](../src/decision_mirror/common/synthetic.py), with the seed-42
CLI at [`make_synthetic_users.py`](../scripts/make_synthetic_users.py).
It emits six explicitly labelled synthetic users and the generated
[`synthetic_users_v1.json`](../data/processed/synthetic_users_v1.json).
The labelling guard rejects missing or false `synthetic` flags and missing,
blank `synthetic_label` values across top-level payloads, users, decisions,
and quiz observations.

Regression coverage is in
[`test_synthetic.py`](../tests/test_synthetic.py), covering determinism,
labelling, stripped-record refusal, Omar scenario parity, user/decision counts,
invented gold-free text, model-record validation, and past ascending dates.
No API or LLM call is involved.
