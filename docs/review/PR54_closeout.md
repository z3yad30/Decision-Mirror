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
