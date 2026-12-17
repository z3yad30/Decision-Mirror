# Elicitation prompt changelog

- **v0.1 — draft:** Registry entry created in C2 with a placeholder file. The prompt text has not been written yet; the owner (Habiba, C4) provides it.
- **v0.1 — draft (C4):** The placeholder file was replaced with the first prompt
  text: rules for one open, non-leading question per turn, a ready signal, and
  consolidation from the person's own words only. The registry entry is no
  longer marked as a placeholder and its hash was updated. Still a draft.
- **v0.2 — draft:** The interviewer writes its own turn when it stops asking:
  the ready signal now carries a `reply` closing line ("I have enough, give me a
  moment and I will write it"), so the role never substitutes a fixed sentence
  for the interviewer. A `wrap_up` flag makes the model close the round instead
  of the code returning a canned line at the question budget, and a new section
  says how to answer a message that comes after a reading: one follow-up
  question about what the person just said, or a closing line that names it.
  Never a generic line, never a sentence already used in the conversation.
- **v0.3 — draft:** The same interviewer as v0.2, with the rules the validator
  enforces written out for the model: exactly one question mark, no question
  that can be answered yes or no (an auxiliary first and no question word), the
  polite openers that ask for an account and are allowed, the leading phrases
  that are refused, and what a closing line may and may not do. A new section
  says how to use `profile_summary` to choose a topic without ever revealing it,
  a trait, a score or how much evidence there is.

- **v0.4 - draft:** Three rules from a real session on 4bd110f: one thing at a time (no second question mark, no joined asks), build the next question on a word from the last answer, and ask in the first two questions who else the decision carries.
- **v0.5 - draft:** Three rules from a real session on ec54400: every option
  the person listed must be asked about before the closing line (the code
  refuses the closing line while one is untouched), the people the person named
  as affected are asked about in the first two questions, and a fact that
  appears only in `similar_past_decisions` is introduced as "in an earlier
  decision you mentioned ..." or left out. The validator also refuses a second
  ask joined on with ", and how/what/does ...", which carried one question mark
  but asked two things.
