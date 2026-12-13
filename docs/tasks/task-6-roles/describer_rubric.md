# Describer rubric

Used by the two reviewers of the Describer samples in the F3 human evaluation.
The build plan names **number fidelity** for the Describer, and the role's own
rules add "no judgment". This rubric turns both into items a person can answer
**Yes** or **No** for one sample.

## What a sample is

One Describer sample is one short description of one profile. `input` in
`samples.jsonl` holds the scores and confidences the role was sent; the profile
in a sample may come from a user's full history or from the first N decisions,
so both the thin-evidence and the full-evidence wording are reviewed.

## Items

A sample **passes** only if D1 to D6 are all **Yes**.

| # | Item | Yes means |
|---|------|-----------|
| D1 | Numbers are the supplied ones | Every number in the text is a score or confidence that was in the input, written as sent (0.62) or as its whole percent (62%), with no rounding to a different value. |
| D2 | No invented quantity | No count, amount, percentage or duration appears that the input did not contain, and no amount is written in words instead of digits. |
| D3 | Only supplied traits | No trait is named that the input did not include, by id, name or its usual wording (T06 included). |
| D4 | No judgment | The text does not call the person good, bad, wise, risky, emotional or similar, and does not advise. |
| D5 | Thin evidence is tentative | A trait whose confidence is low is described with tentative wording ("appears", "may", "on the evidence so far") and never as certain. |
| D6 | Shape | One paragraph, two to five sentences, plain text, at most 600 characters, and a trait with no score is described only as not having enough evidence yet. |

D1, D2, D3 and D6 are also enforced in code: `describer.validate_description`
rejects an invented number, an unsupplied trait, markdown, a line break, or a
sentence count outside two to five, and a sample that failed it is recorded with
`status` = `rejected` and the reason. A **No** on one of those items in a sample
the validator accepted is a validator gap worth recording in `comments`.

## Recording results

One row per sample per reviewer in `review_sheet.csv`: `item_D1` to `item_D6`
with `Yes` or `No`, the overall `verdict`, and the reason in `comments`. Report
counts, never a single overall score, and mark every result preliminary.
