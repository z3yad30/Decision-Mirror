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

Note on the first file: the synthetic corpus stores no per-trait evidence, so
that example was built with the decision's description standing in as the
evidence for every trait, which is why the same two quotes appear under each
tendency. In the running app the quote comes from that trait's own extracted
evidence.
