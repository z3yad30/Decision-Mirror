# Advisor prompt changelog

- **v0.1 — draft:** Registry entry created in C2 with a placeholder file. The prompt text has not been written yet; the owner (Mohamed Ali, C5) provides it.
- **v0.1 — draft (C5):** The placeholder file was replaced with the first
  prompt text: rules for ranking every option exactly once, citing only the ids
  in `citable_ids`, using T06 and similar past decisions without overclaiming,
  copying the required limited-history sentences into the pattern, and avoiding
  judgment language. The registry entry is no longer marked as a placeholder and
  its hash was updated. The code now reads the prompt through
  `prompt_registry.load_prompt`. Still a draft; freezing waits for the F3 human
  evaluation.
- **v0.3 — draft (C5):** A reading that follows an earlier reading now answers
  the person's latest message first, takes a correction as given, drops a quote
  the person contradicts, and never repeats a sentence from the earlier reading.
  Everything else is v0.2 unchanged.
- **v0.4 — draft (C5):** A reading may not restate what the person said as its
  substance: at most one short quote, used only as evidence for something they
  have not noticed. It must add one thing they did not say (an unresolved
  condition, an option they listed and then dropped, or a cost they described
  without pricing it), must say so when one of their own options dissolves the
  tension, and ends on the open question rather than a summary. The register is
  unchanged from v0.3.
- **v0.5 — draft (C5):** v0.4 with the recap closed off. A reading may not open
  with what the person said and may not build a paragraph out of their answers
  ("you said", "you mentioned", "you also", "you keep", "you noted" are banned),
  no dashes, and it ends on the open question itself instead of announcing it.
  First live run on the promotion session: no recap opening, the third option
  the person raised is used, and it closes on whether they move without the
  backing they asked for.
- **v0.5 — fix (C5):** The register said no sentence longer than 22 words while
  the validator rejects anything over 18, and a real session lost two readings to
  that gap. The prompt now says 18 and tells the model the validator counts.
- **v0.6 — draft (C5):** The session's own reading inputs are computed in code
  and sent to the model (`reading_inputs`): the condition the person attached,
  the sentence where they raised another way, the listed option that matches it
  and therefore removes that condition, and their own sentences as evidence. The
  reading must name that option, and any sentence about how the person decides
  must rest on one of their sentences, so a trait number can no longer become a
  claim about who they are. Everything else is v0.5 unchanged.
- **v0.7 — draft (C5):** Every rule now says the same thing as the validator.
  The worked example no longer opens with a banned phrase ("You keep ...") that
  the section above forbids; a reading carries at most one quote and never as
  its opening; the banned recap phrases are listed in full and any occurrence is
  rejected; a sentence about how the person decides is allowed only where one of
  their own sentences supports it, so a trait number can never become a claim
  about who they are; and the reading speaks only in the second person.
- **v0.8 — draft (C5):** The option the person raised does not satisfy the
  condition they attached, it makes it unnecessary. The reading has to say what
  choosing it removes, never that it satisfies, meets, fulfils or achieves the
  condition, and the validator rejects the wrong wording.
- **v0.9 — draft (C5):** The phrase list is gone. A sentence restates the
  person only when all of its information is already theirs in their own order;
  adding one thing is enough to pass, so "you also" is allowed when it carries
  news. The model is handed four computed parts (P1 condition, P2 raised option,
  P3 what P2 makes unnecessary, P4 the open question) and connects them, and every
  sentence about the person must rest on a part or a quote. The worked example is
  rewritten to obey this.
- **v1.0 — draft:** The reading only. Shorter than v0.9, and it states the rules
  the validator enforces and nothing else: two paragraphs of noticing and one of
  tension, second person, no judgment, no numbers, no trait ids or names, no
  profile vocabulary, one verbatim quote at most, and every sentence about how
  the person decides resting on a tendency, a supporting quote, a similar
  decision or a session sentence. Generalisations without support are refused.
  The fixed uncertainty sentences and the P1-P4 parts are gone; the two hints
  and the thin-evidence sentence take their place, and the ranking moves to the
  Ranker in 4.3.

- **v1.1 - draft:** Two rules at the top of section 3: do not retell the situation, and connect two things the person said but did not connect (the deadline and what it costs them; the person who depends on the money and the option they are drawn to). The thin-evidence rule is removed: asking for that sentence produced filler, and the screen now says it from `history.level`. A real session on 4bd110f is why: the reading retold the situation and never connected a three-month trial to a two-week deadline.
