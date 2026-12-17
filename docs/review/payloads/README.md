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
