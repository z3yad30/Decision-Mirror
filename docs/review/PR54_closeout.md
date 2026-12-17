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
