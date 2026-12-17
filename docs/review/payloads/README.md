# Example Advisor inputs (not part of the running app)

Two example payloads of exactly what the code sends the Advisor as the user
message (prompt v1.0). They are committed so the shape can be read without
running anything. Nothing in the application reads these files, and no test
depends on them.

- `payload_advisor_history.json` - a user with approved decisions: `history.level`
  is `established`, five tendencies, one similar decision (`D1`), session
  evidence (`E1`), and both hints set.
- `payload_advisor_quiz_only.json` - the synthetic quiz-only user
  (`SYN_QUIZ_ONLY`): `history.level` is `quiz_only`, five tendencies all marked
  `thin`, one supporting quote each, no similar decisions, no stability lines.

Both files were produced through the real `ChatAdvisor` path, with a capturing
fake model client, so they are the payload the app builds, not a hand-written
sketch. Each tendency now carries quotes from its own trait's observations and
no quote is repeated under two tendencies; `stability` is keyed by the tendency
id (`TD1`..), so no trait id appears anywhere in the payload.

- `ranker_example.json` - one Ranker call (prompt v0.1) from the same real app
  path (`services.get_advice` -> `ChatRanker` -> `advisory.ranker.rank`), with a
  capturing fake model client: the exact input object, the model reply, and the
  `ranked_options` the API returned. `history.level` is `few_decisions`, so
  `stability` is empty (the T06 tier is still hidden). A quote may also be one
  of the `similar_decisions`: the repetition is accepted, so a tendency keeps
  the person's words behind it even when the same sentence is retrieved again.

- `real_run_4c1.json` - one real-model run of the reconstructed 4C.1 session
  (`evaluation/roles/sessions/real_session_4c1.json`) through
  `services.get_advice`, before the 4C.1 fixes (4bd110f, advisor prompt v1.0)
  and after (a4dfa48, prompt v1.1). Both readings, both rankings, the basis and
  the history level are kept side by side. The session is a paraphrase of a real
  session the person reported, not their verbatim text.
