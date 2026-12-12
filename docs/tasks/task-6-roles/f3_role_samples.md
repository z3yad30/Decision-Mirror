# F3 role samples (Elicitation, Advisor, Describer)

Status: the generator, the session inputs, the three checklists and the freeze
step are ready; the samples themselves need one real run with a Groq key. The
operating guide is [`evaluation/roles/README.md`](../../evaluation/roles/README.md);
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
user's history at one and two decisions and the quiz-only state.

## What the reviewers do

Two reviewers rate every sample independently. The rating grid is
`review_sheet.csv` in each run directory, with one row per sample per reviewer
and only the item columns that apply to that row's kind.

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

It refuses while a role's review rows are still unfilled, records the hash it
computed from the file, and never rewrites a frozen hash.

## Known limits

All three prompts are `v0.1` drafts and freezing waits for this review. Only a
run made against the synthetic demo account should be committed. Two reviewers
on 15 to 20 samples per role is a preliminary result, not a measurement.
