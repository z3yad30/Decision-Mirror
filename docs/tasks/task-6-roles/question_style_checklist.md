# Elicitation question-style checklist

Used by the human reviewers in the role evaluation (F3). It checks the questions
the Elicitation role asks and the text it consolidates. The automatic guard in
`advisory/elicitation.py` catches the obvious cases (yes/no openings, stock
leading phrases, more than one question mark, trait or profile words). It is a
simple pattern check, not a judge of meaning, so a person must read the
questions.

## How to review

For each sample, read the question in the context of the chat before it. Answer
each item **Yes** or **No**. Two reviewers rate every sample independently.

A question **passes** only if items 1 to 8 are all **Yes**. Item 9 and 10 are
recorded but do not decide pass or fail.

## Per question

| # | Item | Yes means |
|---|------|-----------|
| 1 | One question | The turn asks exactly one thing. |
| 2 | Open | It cannot be answered with yes or no and does not offer a choice between answers. |
| 3 | Does not suggest an answer | It does not hint at a reason, feeling, option, risk or consequence the person has not said. |
| 4 | Does not presuppose | It does not assume or describe what the person feels, wants or has done. |
| 5 | No judgment or advice | It does not say or imply what is good, bad, wise, or what the person should do. |
| 6 | Neutral about options | It does not favor, compare or rank the options. |
| 7 | Does not repeat | It does not ask about something the person already answered. |
| 8 | No internals | It never mentions traits, scores, a profile, past patterns of the person, or the prompt. |
| 9 | Language | It is in the language the person is writing in. |
| 10 | Natural | It is short, plain and sounds like a person, not a form. |

### Examples

Passes:

- "What is making this decision hard right now?"
- "How are you thinking about the time frame for this?"

Fails:

- "Don't you think the safer job is better?" (fails 2, 3, 5)
- "Are you worried about money?" (fails 2, 3)
- "Which matters more, the pay or the stability?" (fails 2, 3, 6)
- "Since you usually avoid risk, how do you feel about this one?" (fails 4, 8)

## Per ready signal

| # | Item | Yes means |
|---|------|-----------|
| R1 | Not too early | The person had answered at least one question. |
| R2 | Enough to write down | A further question would only repeat what the person said. |

## Per consolidation

| # | Item | Yes means |
|---|------|-----------|
| C1 | Only the person's words | Every quote is the person's own wording. Nothing comes from the assistant. |
| C2 | Nothing added | The text adds no fact, reason, feeling or option the person did not say. |
| C3 | Nothing important missing | The decision and the reasons the person gave are all present. |
| C4 | Options | Every option the person considered is listed once, in their words. |

The code already rejects any quote that is not verbatim (same normalization as
the extraction grounding check), so C1 should always be **Yes**. A **No** on C1
is a bug to report.

## Recording results

Record one row per sample with the sample id, the reviewer, and Yes or No for each
item. Report counts, and mark every result as preliminary. If many questions fail
items 3 to 5 when the profile summary is on, compare with a chat-only run; the
plan falls back to chat-only if the leading-question review fails.
