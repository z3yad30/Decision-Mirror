# Ranker prompt changelog

- **v0.1 — draft:** First text for the new Ranker role (C7). It ranks the options against the evidence the reading was built from, cites the ids it was sent, and describes fit instead of advising. Hard rules: every option once, ranks 1..n, at least one citation, no unknown ids, no judgment, no digits, no trait ids, no imperatives. With no history it ranks on the session's own sentences only.
