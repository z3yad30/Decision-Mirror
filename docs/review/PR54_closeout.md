# PR54 closeout

Running record of the stage-by-stage work on `zeyad-fix-frontend-journey-and-mobile`.
Newest section last.

## P1.1 — provider follow-up

### Per-role provider order

`LLM_PROVIDER_ORDER` stays the global default. `LLM_PROVIDER_ORDER_<ROLE>` overrides it
for one role (`ELICITATION`, `ADVISOR`, `RANKER`, `DESCRIBER`, `EXTRACTION`).
Precedence: role variable, then the global variable, then the role's own default, then
`cloudflare,groq`. Extraction's own default is `groq,cloudflare`, because its prompt was
evaluated on Groq only. All of it lives in `src/decision_mirror/common/gateway.py`; the
provider isolation test still passes.

### Secret scanner

`scripts/check_secrets.py` now catches a Cloudflare API token (40 characters, mixed case
and a digit, only on a line that says what the value is), a Cloudflare account id (32 hex),
and non-empty `CLOUDFLARE_API_TOKEN` / `CLOUDFLARE_ACCOUNT_ID` assignments. It scans tracked
files and everything under `docs/review/payloads`, tracked or not.
`tests/test_check_secrets.py` plants each of these in a throwaway repository.

### Token cost per role

`scripts/measure_tokens.py` runs one fixed short session through every role and prints the
table below. No default effort was changed.

| Provider | Role | Prompt tokens | Completion tokens | Reasoning tokens | Latency (ms) |
| --- | --- | --- | --- | --- | --- |
| cloudflare | elicitation | 2752 | 242 | not reported | 2416 |
| cloudflare | elicitation | 2802 | 237 | not reported | 3475 |
| cloudflare | advisor | 1710 | 1873 | not reported | 15054 |
| cloudflare | ranker | 1233 | 1027 | not reported | 16618 |
| cloudflare | elicitation | 2929 | 484 | not reported | 8834 |
| cloudflare | extraction | 3443 | 1266 | not reported | 18103 |

Cloudflare does not report reasoning tokens; it reports `neurons` instead. Groq reports
`completion_tokens_details.reasoning_tokens` (a probe call showed 70 reasoning tokens of 84
completion tokens).

The Groq half of this table could not be measured on 2026-12-17: the key's daily token
limit was already at 199542 of 200000 when the run started, and every request needs about
2900 tokens. The provider's own message was "Rate limit reached ... on tokens per day
(TPD): Limit 200000, Used 199542, Requested 2871. Please try again in 17m22s." Cloudflare's
free allocation ran out in the same session: "you have used up your daily free allocation of
10,000 neurons". The table is completed once both quotas reset.

### Live smoke run

`scripts/live_smoke.py` starts the API, registers a user, opens a session, sends four
messages, asks for a reading, approves, and reads the database.

Default order (Cloudflare primary), 2026-12-17:

| Field | Value |
| --- | --- |
| extraction_ok | true |
| observations stored | 6 |
| needs_retry | false |
| reading status | ranked |
| reading provider | cloudflare |
| ranking provider | cloudflare |
| assistant messages | 5, all cloudflare / @cf/openai/gpt-oss-120b |

The second run, with `LLM_PROVIDER_ORDER=groq,cloudflare`, is blocked on the same quota.

### Daily-quota cooldown

A quota message that states its own reset ("try again in 16m34s") now sets the cooldown to
that time. Only a quota that states nothing waits for the next UTC midnight. Before this,
the gateway would have rested Groq until midnight even though the provider said it was back
in seventeen minutes.

### `supported_by_parts`

Open: the sentence that triggered it in the 2026-12-17 live run is captured on the next live
run. The rule flags a sentence that speaks about the person ("you", "your") whose content
words share fewer than two words with any piece of evidence sent in the request, when the
sentence is not a quote and not a generalisation. It is a soft rule: the reading is shown.

## 4D — fixes from the real-model session

### Elicitation v0.5

Every option the person listed is asked about before the closing line (the code refuses
the close while one is untouched, unless the question budget is spent), the people the
person named are asked about in the first two questions, a fact that only an earlier
decision holds is introduced as "in an earlier decision you mentioned ...", and a second
ask joined on with ", and how/what/does ..." is refused. Matching is tolerant: the
option's own content words, a five-character stem for plurals and possessives, and a word
two options share does not count. 19 tests cover the three options of the real session
plus a house move and a master's course.

### Earlier-decision facts in a question

A number, date or duration that appears only in a retrieved decision, used in a question
without "earlier"/"before"/"previously"/"last time", is a soft problem: the question still
reaches the person and the log names the fact. Tested both ways.

### Ranker v0.2

The Ranker now receives the reading it ranks for (pattern and tension), so a ranking
cannot contradict it. Trait labels from the ontology are a hard rule on both the ranker
and the advisor, and the tendency builder says "leans toward what happens soon" instead of
"the short term". A test walks every trait id and asserts no generated tendency sentence
contains a label.

Not done in this pass: the hard rule that every justification names one fit and one strain
with two cited ids. The validator, its tests and the prompt wording are written, but the
existing ranker fixtures (24 tests) build single-citation justifications and would have to
be rewritten before the rule can be switched on; that is the next change on this branch.

### Stage 6 rating sheet

One recorded-only column on the advice rows, `connection_not_stated` ("contains a
connection the person did not state"). It is in no pass rule and in no deciding list, so it
is left to the human reviewer.

### Source labels

A quote is now labelled by where it really came from: "Your own words in this
conversation" when the words appear in this session's own sentences, "Your own words from
an earlier decision" otherwise, and "An earlier decision: <date>" for a retrieved decision.
Tested with a payload that carries both origins.

### History screen

The reading and ranking on the History screen stay as they are: item 11a is deferred to
Stage 8 as allowed. The card preview renders `session.decision_text`, the session's own
consolidated text, so the first card showing "I would take the startup if I knew ..." is
that session's real text, not another session's context; no fix was needed.
## Stage 5 — the chosen option

The person can now say which option they are going with when they approve, and the app
stores that choice, shows it back, and compares it with the ranking. Nothing here touches
the extraction input.

### Storage

`sessions` gained `chosen_option TEXT`, `chosen_rank INTEGER` and `chosen_is_top INTEGER`
(`src/decision_mirror/storage/sqlite_store.py`). The migration adds each column only when
it is missing, so an existing database with old rows upgrades in place; a test builds a
database from the previous schema, drops the three columns, reopens it and checks the
columns come back and old rows read as "no choice"
(`tests/test_stage5_choice.py::test_the_migration_adds_the_columns_to_an_existing_database`).
`save_session_choice` never lets a null choice overwrite a stored one, which is what makes
a repeated approval without a pick harmless.

### API

`POST /sessions/{id}/approve` accepts `chosen_option`: one of the session's stored options,
or null. Anything else is refused with 422 and the plain sentence "That is not one of the
options you listed for this decision." (`src/decision_mirror/app/api.py`, the
`ChoiceNotAllowedError` handler sits before the generic `ValueError` handler so the 422 is
not flattened into a 400). The choice is returned by the approve response and by
`GET /sessions/{id}` and `GET /sessions` (`SessionSummary`, `SessionDetailResponse`,
`SessionActionResponse`).

Ranking agreement is stored at approval time: `_ranking_agreement` reads the last reading
whose `ranking_status` is `ranked`, finds the chosen option in its ranking, and records the
position and whether it was first. A failed ranking, an empty ranking, or no choice at all
leaves all three fields null; there is no guess and no default.

### Frontend

The approve card in `frontend/src/pages/Chat.tsx` now has a radio group over the session's
options plus "I have not decided yet" (the default), sends the pick as `chosen_option`, and
reports back what the server saved. The old copy, "Choose the option that feels right for
you", is replaced with a neutral line that does not push a choice. The pick resets when the
conversation moves to another session. The History detail view has a "What you chose" block
that names the option and says how it stood against the reading, or says plainly that the
reading did not rank this decision.

MSW mocks carry the three fields on the session, the summary and the approve response, and
the mock approve endpoint refuses an option the session does not hold with the same 422.
`scripts/export_openapi.py` and `npm run generate:api` were re-run; `tsc --noEmit` and
`npm run build` both pass.

### What the export turned up

The checked-in `docs/design/openapi.json` was stale: the backend already required
`ranking_status` on an advice reading and defaulted `cited`, and neither had reached the
generated client. Re-exporting surfaced both, and the mock advice fixture was missing
`ranking_status`; the fixture now carries it. The schema file was regenerated from the
current backend rather than hand-edited.

### Tests

`tests/test_stage5_choice.py`, 15 tests, all passing: storage and read-back, a null choice
never overwriting a stored one, ranking agreement with a ranked reading / a failed reading /
an empty reading / no choice, the migration on a pre-existing database, the choice staying
out of the extraction payload, and five API-level tests (a stored option accepted, an
unknown option refused with 422, null accepted, a second approval keeping the first choice,
the approve response carrying the saved choice).

### Still open

Item 8's fit-and-strain hard rule is still off. The prompt (Ranker v0.2) asks for a
justification that names a real strain, and `FIT_MARKERS`/`STRAIN_MARKERS` remain in
`src/decision_mirror/advisory/ranker.py`, but the validator check is not applied: 24 ranker
fixtures use single-citation justifications, so turning the check on fails fixtures that
predate the rule. Not changed in this stage.
## Stage 6 — prompts pinned, JSON-mode fallback, error paths

### Freezing the role prompts

`scripts/freeze_role_prompts.py --check` reports all four roles at their current
versions with the registry hash matching the file on disk:

| role | version | status | hash |
| --- | --- | --- | --- |
| elicitation | v0.5 | draft | `b1a10529743191752f2078e16cea122ca99d8a4e82d1b39072cee296d9f1e9a7` |
| advisor | v1.1 | draft | `c45fb590e7a03ca2f7d994e039d7c67c892c96bd38d34915dcae1ea75c856ab8` |
| describer | v0.2 | draft | `63fa81693225f21e5edcacdee27dc6f2acd32ac2a3165893f42a682ec3107a26` |
| ranker | v0.2 | draft | `5e80048509e09ae4a5e5f577af956d0b39b8f8de0194a34b1e7f56d507af0301` |

Freezing them, however, is **not run**, and the script refuses each one for a reason
that is part of its contract rather than a defect:

| role | what `freeze_role_prompts.py --role <role> --version <version>` answered |
| --- | --- |
| elicitation v0.5 | 39 of 39 real samples were made from v0.1 (`863b0474…`), not from v0.5 |
| advisor v1.1 | 40 of 40 real samples were made from v0.1 (`c8ac4b33…`), not from v1.1 |
| describer v0.2 | 35 of 35 real samples were made from v0.1 (`59fbc215…`), not from v0.2 |
| ranker v0.2 | no finished ranker sample came from a real run at all |

The script only freezes a prompt on samples the real model wrote from that exact file, so
pinning v0.5 / v1.1 / v0.2 needs a fresh real-model run and a finished human review of it.
No real-model run was allowed in this plan, so the freeze is listed as not run. The
registries, the hashes and the CHANGELOG lines are correct as they stand, and every
version of every role registry is named in its CHANGELOG.

### The registry cannot drift

`tests/test_prompt_files_match_registries.py` (8 tests) checks **every** registered
version of **every** role, not only the newest one the loader reads: each entry's SHA-256
against the file on disk, each version named in the role's CHANGELOG, and a test that
copies the real registries, edits one prompt file, and asserts the check fails and names
that version. Editing a prompt without touching its registry entry is now a red suite.

### JSON-mode fallback

A provider that refuses `response_format` no longer fails the call. `Gateway.chat` retries
once on the same provider without the field when the provider answers 400 or says
something about `response_format` / JSON mode, logs one line, and hands the reply to the
same tolerant reader the roles already use. Six tests in `tests/test_json_mode_fallback.py`
cover the retry, the single log line, the message-based rejection at another status, a
failure that is not about JSON mode (it fails over instead of retrying), a non-JSON-mode
request, and the retry being tried only once before the call fails cleanly.

### Error paths

Nine failure modes, each injected through the role clients: timeout, 429, 5xx, both
providers failing, daily quota on both, empty reply, reply cut by `max_tokens`, malformed
JSON, and valid JSON that breaks a hard rule. `tests/test_error_paths.py` runs all nine
against every endpoint that can reach a model (81 tests, all passing).

| endpoint | result for all nine modes | what is left behind |
| --- | --- | --- |
| `POST /sessions/{id}/opening` | 503, "The assistant could not open the conversation; retry", `Retry-After: 5` | no turn stored |
| `POST /sessions/{id}/messages` | 503, "The assistant is unavailable; retry", `Retry-After: 5` | no half turn: the person's message is not stored either |
| `POST /sessions/{id}/advice` (reading) | 503, "The advisor is unavailable; retry", `Retry-After: 5` | session stays pending, no reading row |
| `POST /sessions/{id}/advice` (ranking) | 200 with `ranking_status: "failed"` and no `ranked_options`; the reading is still returned | the reading is kept |
| `POST /sessions/{id}/approve` | 503, "The assistant could not prepare the decision; retry", `Retry-After: 5` | session stays pending, no observation written, history unchanged |
| `POST /sessions/{id}/approve` (retry) | the same request fails the same way, then succeeds unchanged once the model is back | nothing saved twice |
| `GET /profile` | 200, the honest fallback line instead of a description | the trait scores are unaffected |
| `GET /profile/history` | 200, no model involved | nothing |
| every endpoint above | never 500, never a traceback, never the model's own text in the response | checked per mode |

What the nine modes do differ in is the log: the gateway classifies each one (a 429 with
a reset time, a 5xx cooldown, a network failure), and the 503 log line carries the cause
chain. The response never does.

No gap needed fixing at the endpoint level: the roles were already wrapped so that any
failure becomes `RoleUnavailableError` and a 503, and the ranking step already degrades
rather than failing the reading. The one gap this stage did find and fix is the JSON-mode
rejection above, which used to fail the call outright.

### Frontend error messages

`frontend/src/api/client.ts` gained `errorMessage(status, error, fallback)`: the API's own
sentence when it sent a usable one, otherwise a plain sentence per status (400, 401, 404,
409, 422, 429, 503), otherwise the page's fallback. It replaces the bare-detail path on
every screen that posts to the API: the conversation (opening, message, reading, approve,
reject), sign-up, and the quiz. `Not found` and `This feature is not available on this
server` are treated as saying nothing to a person, so those get the status sentence
instead. Type-check and build pass.

### Human rating sheets

`docs/review/stage6_rating/` holds `template.csv` with the five columns
(option-coverage, one-question, builds-on-answer, contains a connection the person did not
state, justification names a real strain) and a README that says what each one means. The
sheet is empty: no live session was run, so there was nothing to rate.

### Not run in Stage 6

- freezing the four role prompts on a real-model review (needs a real-model run; see above)
- the human rating sheets themselves (no live session to rate)
## Stage 7 — two requests at once

### What changed

- **The global lock is gone.** `api._service_lock` used to serialise every service call because
  the services were configured into module globals that one thread at a time could own. It is
  removed. A request now carries a `ServiceContext` (`src/decision_mirror/app/context.py`), a
  `contextvars.ContextVar` holding its own store, collaborators, clock, settings and model
  version. The services' accessors (`_pipeline()`, `_elicitation_role()`, `_advisor_role()`,
  `_ranker_role()`, `_describer_role()`, `_finder()`, `_now()`, `_current_settings()`,
  `_current_model_version()`, `_configured_store()`) read that context first and fall back to the
  process defaults, so a script, the CLI and every existing test keep working unchanged.
- **One connection per request.** A middleware opens a fresh `SQLiteStore` for each request, makes
  it the request's context, and closes it when the response is done. `auth.get_store()` returns
  the request's connection when there is one, so auth and the services use the same one.
- **WAL and a busy timeout.** `SQLiteStore` now sets `journal_mode = WAL` (file databases),
  `busy_timeout = 5000` and `synchronous = NORMAL`, so a reader and a writer work at the same
  time and a second writer waits its turn instead of failing. Connections are opened with
  `check_same_thread=False`, because a request opens its connection on the event loop and uses it
  on a worker thread: the request, not the thread, is the unit of ownership.
- **The embedding model loads once per process.** `retrieval/embedder.py` keeps one model per
  (name, device) in a guarded module-level cache, so a second embedder instance reuses the weights
  instead of loading its own copy. A caller that passes its own `model_factory` keeps its own
  model, so nothing leaks between tests or between two model choices.
- **One approval at a time per session.** Two approvals of the same decision at the same moment
  both saw it pending and both extracted it. `services.approve` now takes a per-session claim,
  re-reads the session inside it, and the second call finds the work already done.

### Every module-level mutable, and its verdict

| state | where | verdict |
| --- | --- | --- |
| `_profile_store` | `app/services.py` | process default only; a request reads its own store from the context. Safe |
| `_approval_pipeline`, `_elicitation`, `_advisor`, `_ranker`, `_find_relevant`, `_clock`, `_settings`, `_describer`, `_model_version` | `app/services.py` | process defaults behind the context accessors; a request never reads them. Safe, and kept because scripts and tests configure them directly |
| `_approval_claims`, `_approval_claims_guard` | `app/services.py` | new; the dict is only touched under its guard lock, each claim is held for one approval. Safe. Grows by one small lock per approved session |
| `_backfill_failures` | `app/services.py` | a user id to monotonic time. Writes are single assignments, so nothing is corrupted; a racing read can miss a cooldown and let one extra description call through. Acceptable, noted |
| `_runtime` | `app/api.py` | set once per process. A first-use race could build two runtimes; both work and one wins. Benign, noted |
| `_gateway`, `_cooldown_until`, `_cooldown_reason` | `common/gateway.py` | process gateway with per-provider cooldowns. Writes are single assignments; a lost update only changes how long a provider rests. Safe enough, noted |
| `_recent` | `common/gateway.py` | `threading.local()` holding the last reply, read by `last_provider()` right after the call that produced it. On a worker thread reused by another request the value could be stale; the effect is a recorded provider name, never a user's data. Acceptable, noted |
| `_SHARED_MODELS`, `_SHARED_MODELS_LOCK` | `retrieval/embedder.py` | new; guarded, and only used with the default factory. Safe |
| `_get_store_for_thread` (lru_cache) | `app/auth.py` | per-thread cache for callers outside a request; a request never touches it. Safe |
| `_current` | `app/context.py` | the per-request context itself. Safe by design |
| `_bearer` | `app/deps.py` | stateless. Safe |
| regexes and constant dicts (`_CITATION`, `_RESPONSE_KEYS`, `ROLE_DEFAULT_ORDER`, the OpenAPI error descriptions, quiz content) | various | read-only after import. Safe |

### Tests

`tests/test_concurrency.py`, 5 tests, all passing. The model calls are fake clients that sleep
0.25 s, so timing says whether two requests really overlapped:

- two sessions advance in the time of **one** delay, not two (measured under 1.8 delays; a
  serialised pair would take 2)
- nothing crosses between two sessions: each response and each stored chat holds only its own
  conversation
- an approval and a reading run at the same moment and both succeed
- one request failing with a 503 leaves the other's conversation untouched, and the failed one
  stores nothing
- the same approval submitted twice at once calls the extractor exactly once, leaves the session
  approved once and adds one decision to the history

Full offline suite after Stage 7: 1382 passed, 0 failed, 0 xfailed, 0 skipped.
## Stage 8 — line endings, the History screen, and every finding accounted for

### Line endings

`.gitattributes` now pins whole role folders (`prompts/elicitation/**`,
`prompts/advisor/**`, `prompts/ranker/**`, `prompts/describer/**`) to LF instead of naming single
files, and `prompts/extraction/extraction_v2.1.md` is checked out with CRLF, which is the form its
registry hash `7c66c1eb…` was taken from. That hash was never stale: the file in the working tree
was LF, so the hash of those bytes differed. Re-checking the file out with the attribute in place
gives the registry hash exactly, with the file and the hash untouched. Two tests hold it: every
registered role prompt is hashed from its bytes and must have no CR byte, and every role folder
must carry the LF attribute and show `attr/text eol=lf` in `git ls-files --eol`.

### The History screen

The reading is drawn from the stored reading (`readings[]`): what I noticed, the tension, and the
options it weighed with the chosen one marked. Citation ids render as small chips instead of raw
`[E4]` text, the Decision block no longer repeats the context before approval, and the chosen
option's place is named only when `chosen_rank` is not null.

### Every finding in docs/review/PR54_LLM_review.md

| finding | outcome |
| --- | --- |
| P0-1 Advisor rejects almost every session (rule 5a without parts) | fixed, `ad33890` (rule 5a applies only when parts exist) and `01db515` (words instead of numbers) |
| P0-2 a rejected reading was still shown | fixed, `e73b92f` (Hard/Soft tiers, no reading when a Hard rule fails) and `5a620db` (a person's own quoted words are not judged) |
| P0-3 the profile is not used by the Advisor | fixed, `01db515` and `0fb3d5a` (plain-language tendencies, quotes, similar decisions) |
| P0-4 ranking removed while requirements assume it | fixed, `2bffa4e` (Ranker role restored as a separate call), `1d086a5`, `eed9ee2` |
| P0-5 approval hides a failed extraction | backend fixed in `b4dcd9d` (approval reports `extraction_ok`/`needs_retry`); the screen did not read them until Stage 8, when the false success banner was replaced with an honest one and a "Try again" button |
| P1-1 assistant turns sent as `system` | fixed, `b4dcd9d` |
| P1-2 computed parts presented as facts | fixed, `ad33890` (parts only when the regexes find them) and `01db515` (evidence is the person's sentences) |
| P1-3 the stored reading was split wrongly | fixed, `1d086a5` (readings stored and returned as structure) |
| P1-4 `advice.basis` did not describe what was used | fixed, `eed9ee2` and `fe6866f` (basis is what was sent, labelled by origin) |
| P1-5 elicitation never receives profile or similar decisions | fixed, `ffd0520` |
| P1-6 elicitation validator rejects normal open questions | fixed, `c6fe292` |
| P1-7 global lock around every request | fixed, `06475ef` (per-request ServiceContext, lock removed) |
| P1-8 language: English-only never stated | fixed, `105be6b` (a session or message that is not English is refused) and `2b973db` (Arabizi too) |
| P1-9 Advisor JSON strictness / no JSON mode | fixed, `637bb92` (one tolerant reader) and `381bb10` (JSON mode with a one-retry fallback) |
| P2 session text star-unpacked into characters | fixed, `b4dcd9d` |
| P2 question budget counted readings | fixed, `0cd91ca` |
| P2 consolidation drops the options | fixed, `cba4303` |
| P2 no prompt version/hash/model stored for the chat roles | fixed, `b4dcd9d` and later stages (every stored message and reading carries them) |
| P2 the chosen option was never recorded | fixed, `57aeb27` |
| P2 retrieval used only the first context paragraph | fixed, `ffd0520` |
| P2 Describer writes one paragraph, FR-21 asks per trait | not fixed: FR-21 left as written; the paragraph is what the screen shows |
| P2 prompt churn without evaluation | not run: it needs the human review and the real-model run, both cancelled with the quota |
| 4-1 the reading appears twice, split differently | fixed, `1d086a5`, `48d9745` (the screen draws the stored reading, not a re-split of the text) |
| 4-2 AdviceCard mislabels its basis; stub badge regexed from text | fixed, `eed9ee2`, `48d9745` |
| 4-3 errors ignore the server's detail | fixed, `381bb10` (`errorMessage` per status) |
| 4-4 approve banner unconditional, no retry control | fixed in two steps: the API reported the outcome in `b4dcd9d`, and the screen now reads it, says the decision is saved but the analysis did not run, and offers "Try again" (Stage 8) |
| 4-5 Get Advice enabled before any answer | fixed, `a4dfa48` |
| 4-6 approve/reject only appears once a reading exists | fixed, `57aeb27` (the approve card carries the choice and the decision is available with or without a ranking) |
| 4-7 the old AdviceCard stays after a reply | fixed, `a4dfa48` |
| 4-8 copy contradicts the product | fixed, `57aeb27` (the "choose the option that feels right" line is gone) |
| D1 ranking | decided by the user: restore it. Done in `2bffa4e` |
| D2 how the Advisor may speak about the profile | decided: plain-language tendencies and quotes, no numbers or trait names. Done in `01db515` |
| D3 chosen option | decided: record it. Done in `57aeb27` |

Nothing in the review is missing from this table.

### Read-through for bugs (no model run)

Searched the tree for `TODO`, `FIXME`, `XXX`, a bare `except:`, `except Exception: pass`, unused
imports, f-string SQL, and any place that logs or returns a key, a token or raw model text.

- No `TODO`, `FIXME` or `XXX` in `src/`, `tests/` or `scripts/`.
- No bare `except:` anywhere. Every `except Exception` either re-raises as a typed error or is
  commented with why the page still has to answer (`_backfill_profile_description`, the profile
  description path, and the role wrappers in `services.py`).
- No f-string SQL: `tests/test_sql_construction_static.py` enforces it, and the one f-string this
  work introduced (the Stage 5 migration) was rewritten as literal statements.
- No key, token or raw model text in a response or a log line: `check_secrets.py` passes, the 503
  path logs a cause chain of exception types, and the error-path tests assert the model's own text
  never appears in a response body.
- Unused imports: six were found and removed (`RankedOption` in `advisor.py` and `roles.py`,
  `Tendency` in `advisor.py`, `LoginRequest` in `services.py`, `field` in `gateway.py`, `Callable` in
  `llm.py`). The re-exports in `sessions/__init__.py` are deliberate and stay.

### P0-5 finished on the screen

The approve response already carried `extraction_ok` and `needs_retry`, but nothing in the frontend
read them: a decision whose extraction failed still said "approved successfully". The conversation
screen now reads both fields, and the session detail's `needs_retry` when a session is opened. When
the analysis did not run, the approved card says the decision is saved and the profile has not
changed yet, shows no success line, and offers a **Try again** button that calls the same approve
endpoint, which re-runs the extraction on the backend.
