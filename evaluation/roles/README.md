# F3: role samples for the human evaluation

F3 is the human evaluation of the three advisory roles: **Elicitation (C4)**,
**Advisor (C5)** and **Describer (C6)**. The build plan asks for 15 to 20
outputs per role, generated with the real model from synthetic and real
sessions, in batches that resume where they stopped because of the Groq limit.
Ahmed and Abdelhakam only evaluate the samples; generating them is this
folder's job.

## What a sample is

| Role | One sample | The input recorded with it |
|---|---|---|
| Elicitation | one question turn, or one consolidation | the context paragraph, the options and the chat before the question |
| Advisor | one ranking of the session's options | the context, the options, the profile and the T06 evidence it was sent |
| Describer | one description of one profile | the scores and confidences it was sent |

A sample record holds the input, the output, the prompt version and SHA-256, the
model, the temperature, the attempt count and the latency, so a reviewer can
judge the output without re-running anything.

## What is here

- `sessions/synthetic_sessions.json` - 16 invented sessions (two in Arabic, one
  with no chat yet, one with three options). Each session names the synthetic
  user in `data/processed/synthetic_users_v1.json` whose profile and decision
  history it carries, so no profile number is invented here. Everything is
  labelled `SYNTHETIC_TEST_DATA_NOT_MEASURED` and the loader refuses anything
  that is not.
- `runs/<run_id>/` - one directory per role and source:
  - `manifest.json`: role, source, client, model, settings, prompt inputs hash,
    planned sample count, and where the inputs came from.
  - `samples.jsonl`: one line per sample, written as soon as it is produced.
  - `attempts.log.jsonl`: model-call failures, so a resume knows what is left.
  - `review_sheet.csv`: the rating grid (see below).

## Running it

Put `GROQ_API_KEY` in the untracked `.env` first. The key is never printed,
never committed and never written into a sample.

```bash
python scripts/generate_role_samples.py --status
python scripts/generate_role_samples.py --role all --source synthetic --dry-run
python scripts/generate_role_samples.py --role all --source synthetic --batch-size 5
```

Repeat the last command until each run prints `RUN COMPLETE`. Every sample is on
disk before the next one is requested, so a quota stop costs nothing:

- exit code `3`: the Groq rate limit or quota was reached. Wait, then run the
  same command again. The sample that failed is first in the next batch.
- exit code `2`: a refused run (a changed setting, a missing database, no key).

Real sessions come from a database the app itself wrote:

```bash
python scripts/cli_demo.py --db /tmp/dm-demo/demo.sqlite3        # offline, no key
python scripts/generate_role_samples.py --source real --db /tmp/dm-demo/demo.sqlite3 --batch-size 5
```

`--source real` reads the account named by `--email` (default: the demo account
`omar@example.com`) or by `--user`, pulls that user's sessions, saved chat and
stored observations, and computes the profile from them. A missing database is
an error; the script never creates an empty one.

Offline, without a key:

```bash
python scripts/generate_role_samples.py --role all --source synthetic --fake --batch-size 10
```

`--fake` uses the project's fake client, so the pipeline can be exercised with
no API call. Those runs are marked `"client": "fake"` in the manifest and
`__fake` in the run id: they are a smoke test, never evidence for the report.

The Elicitation plan runs with the profile summary on, which is the current
design. To produce the chat-only comparison the checklist asks for, run with
`--elicitation-profile off`; that is a separate run directory.

## Reviewing

`review_sheet.csv` has two rows per sample, one for each reviewer
(`reviewer_slot` = `reviewer_1`, `reviewer_2`), so the two reviews are
independent. Fill `reviewer_name`, `verdict` and `comments`, and set
`review_status` when you are done. The sample text itself is in `samples.jsonl`
under the same `sample_id`; a sample the role's own validator rejected has
`status` = `rejected` and the reason in `validator_errors`.

For Elicitation, `item_1` to `item_10` are the ten items of
[`question_style_checklist.md`](../../docs/tasks/task-6-roles/question_style_checklist.md):
a question passes only when items 1 to 8 are all `Yes`. Write `Yes` or `No` in
each item column. The consolidation samples are judged with items C1 to C4 of
the same checklist; put that verdict in `verdict` and the item-by-item answers
in `comments`.

**Open item:** the Advisor and Describer rubrics the build plan mentions ("rubric
rating by two reviewers") are not written yet. Until they are, use `verdict`
(`PASS` / `FAIL` / `UNCLEAR`) and explain the reason in `comments`.

Report every count and rate as preliminary: these are two reviewers on 15 to 20
samples per role, not a measurement.

## Limits to keep in mind

- **No similar past decisions.** Advisor samples are generated with an empty
  similar-decision list (`similar_decisions: []`), so C3 retrieval is not
  exercised and the Advisor's "no similar decisions" sentence is always part of
  its required text. Wiring C3's embedder into the generator is the next step
  if that path needs review.
- **Draft prompts.** All three prompts are `v0.1` drafts; the samples evaluate
  the drafts, and freezing waits for this review.
- **Real runs hold the person's own words.** Sample inputs quote what the person
  wrote. Only commit a `--source real` run made against the synthetic demo
  account. The samples carry a pseudonym (`real-user-1`), never an account or a
  user id, but the manifest records the database path and the account flags so
  the run can be reproduced.
- **Counts per source.** The synthetic corpus gives 20 Elicitation samples (10
  questions, 10 consolidations), 16 Advisor samples and 20 Describer samples.
  A real database gives as many as its sessions support and prints a warning
  when that is fewer than 15.
