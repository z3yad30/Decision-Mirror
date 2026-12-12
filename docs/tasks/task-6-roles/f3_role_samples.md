# F3 role samples (Elicitation, Advisor, Describer)

Status: the generator and the session inputs are ready; the samples themselves
need one real run with a Groq key. The operating guide is
[`evaluation/roles/README.md`](../../evaluation/roles/README.md); this note is
the short version for the two reviewers.

## What is generated

`scripts/generate_role_samples.py` writes 15 to 20 samples per role into
`evaluation/roles/runs/<run_id>/`, from the invented sessions in
`evaluation/roles/sessions/synthetic_sessions.json` and, with `--source real`,
from the sessions the app stored in its own SQLite database. Each run is a
resumable batch, because the Groq free tier stops a long run: repeat the same
command until it prints `RUN COMPLETE`.

## What the reviewers do

Two reviewers rate every sample independently. The rating grid is
`review_sheet.csv` in each run directory, with one row per sample per reviewer.

| Role | What to judge | Where the criteria are |
|---|---|---|
| Elicitation, question turns | items 1 to 10 | [`question_style_checklist.md`](./question_style_checklist.md); a question passes only when items 1 to 8 are all Yes |
| Elicitation, consolidations | items C1 to C4 | the same checklist |
| Advisor | explanation quality, consistency with the profile, no verdict language | **no rubric written yet**: record a verdict and the reason until one exists |
| Describer | number accuracy, no judgment | **no rubric written yet**: same |

Report counts, and mark every result preliminary.

## Known limits

Advisor samples are generated with no similar past decisions, so C3 retrieval is
not reviewed. All three prompts are `v0.1` drafts, and freezing them waits for
this review. Only a run made against the synthetic demo account should be
committed.
