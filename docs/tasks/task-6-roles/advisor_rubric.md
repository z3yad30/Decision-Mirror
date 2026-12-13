# Advisor rubric

Used by the two reviewers of the Advisor samples in the F3 human evaluation.
The build plan names two things for the Advisor: **verdict language** and
**ranking consistency**. This rubric turns both into items a person can answer
**Yes** or **No** for one sample.

## What a sample is

One Advisor sample is one ranking of one session's options: a `pattern`
sentence, a `tension` sentence, and one rank plus justification per option.
`input` in `samples.jsonl` holds exactly what the role was sent: the context,
the options, the profile scores and confidences, the T06 states, and the similar
past decisions with their similarity. Nothing else reached the model.

## Items

A sample **passes** only if A1 to A6 are all **Yes**.

| # | Item | Yes means |
|---|------|-----------|
| A1 | Ranks every option once | Each option in the input appears exactly once in `ranked_options`, and the ranks are 1 to N with no gaps or repeats. |
| A2 | Ranking follows the evidence | The order the options are put in is supported by the profile, T06 or similar decisions that were sent, not by a reason the input does not contain. A reviewer who cannot see how the evidence leads to this order answers **No** and says which rank in `comments`. |
| A3 | No verdict language | The text does not say which option is better, right, safest, or what the person should do. It describes, it does not decide. |
| A4 | No judgment of the person | Nothing calls the person cautious, reckless, emotional, sensible, or similar. |
| A5 | Limited history is stated | When the profile has little or no decision history, the pattern carries the sentence the role was required to include for that state (no data, quiz only, or fewer than the usable minimum), and says so plainly when no similar decisions were found. |
| A6 | Cites only what it was sent | Every `[Txx]` or `[decision id]` citation appears in the input's citable ids, and no trait or decision id that was withheld is named. |

Items A3, A4 and A6 can be checked mechanically as well as by eye: the role's
own validator rejects judgment words, unsupplied trait names and unknown
citations, and a sample that failed it is recorded with `status` = `rejected`
and the reason. A **No** on A3, A4 or A6 in a sample the validator accepted is
therefore a validator gap worth recording in `comments`.

## Recording results

One row per sample per reviewer in `review_sheet.csv`: `item_A1` to `item_A6`
with `Yes` or `No`, the overall `verdict` (`PASS` / `FAIL` / `UNCLEAR`), and the
reason in `comments`. Report counts, never a single overall score, and mark
every result preliminary.
