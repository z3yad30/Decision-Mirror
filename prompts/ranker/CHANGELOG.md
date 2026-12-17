# Ranker prompt changelog

- **v0.1 — draft:** First text for the new Ranker role (C7). It ranks the options against the evidence the reading was built from, cites the ids it was sent, and describes fit instead of advising. Hard rules: every option once, ranks 1..n, at least one citation, no unknown ids, no judgment, no digits, no trait ids, no imperatives. With no history it ranks on the session's own sentences only.

- **v0.1 (4B.1 wording):** The banned wording is now stated as constructions, matching the validator: an order that opens a sentence, advice such as "you should" or "I recommend", and grades such as "is a mistake" or "the better fit". Words taken from the option text or from the cited evidence are the person's own and are allowed.
