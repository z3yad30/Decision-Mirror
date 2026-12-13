# F3 role samples (Elicitation, Advisor, Describer)

Status: the generator, the session inputs, the three checklists and the freeze
step are ready, and the samples exist - six real-model runs in
`evaluation/roles/runs/`: 20 Elicitation synthetic and 20 real, 20 Advisor
synthetic and 20 real, 20 Describer synthetic and 15 real, all on
`openai/gpt-oss-120b`. What is left is the review itself: every review sheet
row is still `PENDING`. The operating guide is
[`evaluation/roles/README.md`](../../evaluation/roles/README.md);
this note is the short version for the two reviewers.

## What is generated

`scripts/generate_role_samples.py` writes 15 to 20 samples per role into
`evaluation/roles/runs/<run_id>/`, from the invented sessions in
`evaluation/roles/sessions/synthetic_sessions.json` and, with `--source real`,
from the sessions the app stored in its own SQLite database. Each run is a
resumable batch, because the Groq free tier stops a long run: repeat the same
command until it prints `RUN COMPLETE`.

The Advisor gets two samples per session, one with the user's real evidence
(profile, T06 and the similar decisions C3 returns at `MIN_SIMILARITY = 0.45`)
and one with no history; the Describer gets one sample per profile, including a
user's history at one and two decisions, the quiz-only state, and one profile
where a trait has no evidence at all (D6 asks how that is worded).

A sample from a real session is **retrospective**: that decision has already
been made, so its profile and T06 leave that decision's observations out and the
ranking is judged as "defensible given the history before it", not as a
forecast. The profile still holds everything else the app would use, quiz
answers included. The context paragraph of a stored session can itself state the
outcome, so this is not a blind prediction.

The Advisor samples come in pairs, so an odd `--target` is rounded down to an
even number (a target of 15 gives 14 Advisor samples). The Elicitation "ready"
sample that the role answers without calling the model records
`"model_called": false` and does not count towards the 15 samples a freeze
needs.

## What the reviewers do

Two reviewers rate every sample independently. The rating grid is
`review_sheet.csv` in each run directory, with one row per rated sample per
reviewer and only the item columns that apply to that row's kind. A reply the
role's own validator rejected has no row: it stays in `samples.jsonl` with
`status` = `rejected` and the reason in `errors`.

| Role | What to judge | Where the criteria are |
|---|---|---|
| Elicitation, question turns | items 1 to 10 | [`question_style_checklist.md`](./question_style_checklist.md); a question passes only when items 1 to 8 are all Yes |
| Elicitation, consolidations | items C1 to C4 | the same checklist |
| Elicitation, ready signals | items R1 and R2 | the same checklist |
| Advisor | verdict language and ranking consistency, items A1 to A6 | [`advisor_rubric.md`](./advisor_rubric.md) |
| Describer | number fidelity and no judgment, items D1 to D6 | [`describer_rubric.md`](./describer_rubric.md) |

Tally the filled sheets with `python scripts/generate_role_samples.py --summary`
and report counts, marked preliminary. No number is reported before a reviewer
has written it.

## Freezing the prompts

Freezing happens after the review, never before:

```bash
python scripts/freeze_role_prompts.py --role all --dry-run
python scripts/freeze_role_prompts.py --role all
```

It refuses unless at least 15 finished samples of that role came from real runs
and every one of them was made from the very prompt file being frozen (its
recorded hash has to match the file), refuses again while any review row is
still unfilled, records the hash it computed from the file, and never rewrites a
frozen hash.

## Known limits

All three prompts are `v0.1` drafts and freezing waits for this review. Only a
run made against the synthetic demo account should be committed. Two reviewers
on 15 to 20 samples per role is a preliminary result, not a measurement.

The two reviewer slots are not enforced: one person can fill both. `--summary`
flags a sample whose two slots carry the same name, but independent reviews have
to be arranged and checked by hand.

Running the whole test suite rewrites three tracked files under
`evaluation/results/` (`tests/test_supplementary.py` does it on `main` too), so
put them back with `git checkout -- evaluation/results/` before committing.
