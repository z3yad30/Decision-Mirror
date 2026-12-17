# Additions to the master instruction document (PR #54)

The stage instructions this branch follows are the user's document. The items
below were added to it while the work ran; they live here so the document and
the branch carry the same text.

## From the baseline triage

See `docs/review/baseline_failures.md`: the end-of-Stage-4 rule (zero xfail
marks, every category A test rewritten or deleted with its reason in the commit
message), the end-of-Stage-8 closeout rule (no xfail and no skip anywhere), the
three numbers reported separately every stage, and the closeout finding that
the PR description's "969 passed" does not match the measured baseline.

## Stage 4: NFR-10, honest uncertainty

NFR-10 lost its only guarantee when the fixed sentences stopped being required.
Stage 4 adds a Soft rule `states_thin_evidence`: when `history.level` is
`no_data`, `quiz_only` or `few_decisions`, the reading must say plainly, in its
own words, that the evidence is early or thin.

* The check is defined on a small, documented set of phrases plus the
  tendencies' evidence word.
* It is tested for all three thin levels, and for `established` it must not be
  required.
* The wording guidance goes in the advisor prompt v1.0.
* `SENTENCE_*` constants and the `required` plumbing are removed in Stage 4,
  not before.

## Stage 6: live JSON-mode verification

Live JSON-mode verification moved to Stage 6, because it needs the key.

* One real call per JSON role with `response_format={"type": "json_object"}`,
  recording either success or the exact error.
* If the provider does not support it, `response_format` is removed from the
  clients and the reason is documented.
* Until then the closeout keeps "JSON mode: not verified live" as an open item.

## Stage 6: open item from 4A.1

**Supporting quotes may not actually support their trait.** In the synthetic
example, TD3's quotes come from decisions that were scored on T03, but nothing
checks that the sentence really speaks to the area it is attached to. Do not
change the extraction prompt for this. Measure it in Stage 6 by human rating on
real extractions, and keep the item open in the closeout until then.

## Stage 4 (4B.1): a failed ranking never costs the reading

Section 4.3 says a Ranker that still fails after its retry fails the whole
advice request with 503 and stores nothing. The lead changed that on review:
the reading is kept. `services._advise` returns and stores the reading with an
empty ranking and `ranking_status: "failed"`; the ranking alone is retried on
the next request for the same session, without asking for a second reading.
The ranking is stored with its reading message in `advice_rankings`, which
4.4's `advice_readings` replaces.

## Stage 4 (4B.1): a quote may repeat a similar decision

A supporting quote and a similar decision may be the same sentence. The
earlier rule stripped the quote; it emptied `supporting_quotes` in the common
case, where the three retrieved decisions are also the decisions the quotes
come from. The repetition is accepted, and Stage 6's human rating reads the
quotes as they stand.
