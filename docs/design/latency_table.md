# D5: latency and failure behaviour

The build plan asks for two things for D5 (NFR-08, NFR-11):

> Measures response time for each role with the real model, adds retries with
> backoff for rate limits and timeouts that fail cleanly. The measured numbers
> are recorded so the report can cite them as measured; nothing is quoted before
> the run.

The measured numbers live in the block below. Fill it with one run, using the
team key in `.env`:

```
python scripts/measure_latency.py --runs 5
```

That calls each role five times against the configured model and rewrites the
block between the two markers with the timing table, the model name, the prompt
versions and the failure counts. Everything outside the markers stays as it is.
Until the run happens the block stays a placeholder on purpose: no number in
this file is estimated.

<!-- d5:table:start -->
**Status:** Measured against the real model. These are the numbers the report cites.

| Field | Value |
|---|---|
| Measured at | 2026-12-12 01:25 UTC |
| Model | `openai/gpt-oss-120b` |
| Runs per role | 5 |
| Python | 3.12.0rc1 |
| Retry policy | up to 4 attempts, 0.5s base delay, 8s ceiling, jitter 0.25 |
| Simulated rate limit | no |
| Extraction prompt | `v2.0` |

## Timing per role

Wall-clock time for one call, in milliseconds, including any retry.

| Role | Calls ok | Failed | min | p50 | p95 | max | mean | Retries |
|---|---|---|---|---|---|---|---|---|
| `elicitation.next_turn` | 5 | 0 | 3848.5 | 5802.9 | 6960.1 | 6960.1 | 5623.8 | 0 |
| `elicitation.consolidate` | 5 | 0 | 4616.5 | 4713.2 | 7186.4 | 7186.4 | 5326.1 | 0 |
| `advisor.advise` | 5 | 0 | 8984.0 | 18736.8 | 26159.4 | 26159.4 | 16702.0 | 0 |
| `extraction.decision` | 5 | 0 | 2624.5 | 29269.7 | 33718.5 | 33718.5 | 19694.9 | 0 |

## Failures

None: every call succeeded within the retry budget.

## How these numbers were produced

```
python scripts/measure_latency.py
```

- One sample is one full role call: the same code path the API uses, with the real client and the D5 retry wrapper around it.
- The sample decision text is written by the script. No real person's words are sent or recorded.
- The report holds durations, attempt counts and exception types only. Prompts, decision text and model replies are never written to it.
- The Groq SDK retries some failures on its own before D5's wrapper sees them, so a measured call can be longer than one HTTP round trip.

<!-- d5:table:end -->

## What was added

**Retries with backoff** (`src/decision_mirror/common/llm_retry.py`). Every
model call in the app goes through one of two clients, and both are now wrapped:

- `RetryingChatClient` around the chat client, so `elicitation.next_turn`,
  `elicitation.consolidate` and `advisor.advise` all retry.
- `RetryingExtractionClient` around the extraction client, so the approval
  pipeline's extraction call retries too.

Both are wired in `runtime_from_env()`, the one place the real clients are built.

| Setting | Default | Environment override |
|---|---|---|
| Total attempts per call | 4 | `DM_LLM_MAX_ATTEMPTS` |
| First backoff | 0.5 s | `DM_LLM_BASE_DELAY_SECONDS` |
| Ceiling for one backoff | 8 s | `DM_LLM_MAX_DELAY_SECONDS` |
| Longest `Retry-After` waited inside one request | 30 s | `DM_LLM_MAX_RETRY_AFTER_SECONDS` |

The wait doubles each attempt (0.5, 1, 2, 4 s) with ±25% jitter, so a burst of
users does not come back at the same instant. When the provider sends
`Retry-After`, that value wins. If it asks for a wait longer than the ceiling
above, the request ends instead of parking the person's page for a minute.

Retried: 429, 408, 425, every 5xx, connection errors and timeouts.

Not retried: 400, 401, 403 and 422. The provider will refuse those again, so the
error is raised on the first attempt and no quota is spent on it.

**Clean failure.** When the attempts run out the caller gets
`RetryExhaustedError`, which the services layer turns into the existing 503 with
`Retry-After`. Nothing is written on the way out, so the person can send the same
request again and it is stored once, not twice. For the approval pipeline this
is the rule the plan already chose for extraction failures: the decision stays
approved, nothing is stored, and the session is flagged for retry.

**Nothing private is logged.** A retry record carries the attempt number, the
delay, the HTTP status and the exception type. Prompt text, decision text and
model replies never reach a log line or an error message.

## Evidence

| Test file | What it proves |
|---|---|
| `tests/test_retry_backoff.py` | The policy, the backoff shape, jitter bounds, `Retry-After` handling (seconds and HTTP date), which failures are retried, that a 400 is not, that giving up reports the attempt count without leaking text, and that both wrappers pass their arguments through unchanged. |
| `tests/test_rate_limit_data_loss.py` | A simulated 429 is absorbed and the exchange is stored exactly once; a 429 that never clears returns a clean 503 and every row in the database is identical before and after; the same request then succeeds and is stored once; a timeout behaves the same way; approval keeps the decision text, stores no extraction and flags a retry. |
| `tests/test_measure_latency.py` | The harness writes a marked dry-run report, never overwrites the measured one, fills this block without touching the rest of the file, and prints the table in the shape above. |

Run them together:

```
python -m pytest tests/test_retry_backoff.py tests/test_rate_limit_data_loss.py tests/test_measure_latency.py -q
```

## What this does not cover

- **Latency is measured, never estimated.** If the block above still shows
  dashes, the measured run has not happened yet; the script fills it, and
  nothing in this file is a guess.
- **Latency is one machine, one network.** The table measures the person's wait
  on the machine that runs the script, which is what the plan asks for; it is not
  a load test.
- **The Groq SDK retries some failures before D5's layer sees them.** A measured
  call can therefore be longer than one HTTP round trip, and the attempt counts
  in the table are D5's attempts, not the SDK's.
- **The HTTP timeout is the SDK's own default.** D5 retries a timeout and fails
  cleanly, but it does not shorten how long the SDK waits before calling it one.
  Changing that means editing the two client files, which belong to other people.
- **A non-transient 4xx still surfaces as a 503** with `Retry-After`, because the
  services layer maps every role failure that way. It is a small inaccuracy for
  the frontend, not a data problem.
