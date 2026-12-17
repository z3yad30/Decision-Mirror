# Hard-rule coverage after the baseline triage (PR #54, Stage 2)

Stage 2 keeps a set of rules Hard: a reading that breaks one is never shown to the person. The baseline triage turned 54 tests strict xfail because they assert the ranked, citation-bearing reply P0-4 removes. Some of those xfailed tests were also the only coverage of a Hard rule, which would leave the rule unprotected until Stage 4 rewrites it.

This file lists, per Hard rule, what covered it before, which of that coverage is now xfail, and the new independent test that protects it. The new tests are in `tests/test_pr54_stage2_hard_rules.py`. They call `validate_advice` directly with a reading that carries no ranking, so they stay valid through the Stage 4 rewrite.

`X` means the test is now `@pytest.mark.xfail(strict=True, reason="P0-4 replaced in Stage 4: ...")`.

| Hard rule | Coverage before | Now | New independent test |
| --- | --- | --- | --- |
| judgment words | `test_rule_judgment_language_is_rejected` X, `test_judgment_words_are_matched_in_any_case_but_not_inside_other_words` X, `test_a_citation_id_that_contains_a_judgment_word_is_not_flagged` X | no passing coverage | `test_hard_judgment_words_are_refused`, `test_hard_judgment_words_are_found_regardless_of_case` |
| invented quotes | none | none | `test_hard_an_invented_quote_is_refused`, `test_hard_a_verbatim_quote_is_allowed` |
| digits, percentages, decimals | none of its own (only inside the judgment test's fixture) | none | `test_hard_digits_percentages_and_decimals_are_refused` (3 cases) |
| trait ids | `test_rule_trait_that_was_not_sent_is_rejected_in_brackets` X, `test_a_bare_trait_id_that_was_not_sent_is_rejected` X, `test_a_trait_without_a_score_cannot_be_cited` X; `test_t06_cannot_be_cited_when_it_is_hidden` still passes but checks citation permission, not the ban | no passing coverage of the ban | `test_hard_trait_ids_are_refused_when_they_were_not_sent` (bare and bracketed) |
| profile / trait / score / data / confidence / percentile | none | none | `test_hard_the_internal_vocabulary_is_refused` (5 cases; confidence and percentile are caught by the plain-words rule) |
| third person ("the user", "the person") | none | none | `test_hard_third_person_is_refused` (2 cases) |
| citations or past-decision claims that were not sent | `test_claims_about_past_decisions_are_rejected_when_none_were_found` X, `test_rule_decision_that_was_not_returned_is_rejected` X, `test_a_decision_that_c3_did_not_return_cannot_be_used_as_an_example` X, `test_an_invented_citation_never_reaches_the_caller` X; `test_the_required_sentence_itself_is_not_mistaken_for_a_claim` passes but only checks the negative | only the negative check | `test_hard_a_past_decision_is_refused_when_none_were_sent`, `test_hard_an_invented_citation_is_refused` |
| unexpected or missing JSON keys | `test_unexpected_fields_and_wrong_types_are_rejected` passes, `test_rule_malformed_json_is_rejected` passes, `test_rule_missing_field_inside_a_ranking_entry_is_rejected` passes but is about a ranking entry | covered, kept | `test_hard_unexpected_and_missing_keys_are_refused` (3 cases), independent of the combined test |
| empty fields | inside `test_unexpected_fields_and_wrong_types_are_rejected` (passes) | covered, kept | `test_hard_an_empty_field_is_refused` (2 cases) |
| unsupported generalisations ("always", "never", "usually", "tend to", "typically") | none | none | `test_hard_an_unsupported_generalisation_is_refused` |

## Notes

* `test_hard_an_unsupported_generalisation_is_refused` covers the case Stage 2 asks for now: a generalisation about the person with nothing sent to support it. Today that is caught by the no-past-decisions rule; Stage 2 gives it its own name, and Stage 4 extends it to the "pattern of" wording with support checking.
* "risky" is not in the judgment word list, so the case-insensitivity check uses "BAD", a word the list holds.
* The new tests pass on the current code. No rule needed a test that fails for a stated reason.
* If a strict xfail starts passing during Stage 2 it is moved to a normal test, not re-marked.

## What changed once the tiers were wired in

* Every rule now carries a name and a tier (`RULES`, `tier_of`, `RuleProblems` in `advisor.py`), and `AdvisorOutputError` carries `hard_errors` and `soft_errors` next to `errors`. An unknown rule counts as Hard.
* Soft rules no longer refuse a reading. The style tests in `tests/test_reading_grounding.py` and `tests/test_pr54_stage1.py` now read the Soft problems through `check_advice` instead of expecting a raise; the rule and the message they assert are unchanged.
* The unvalidated fallback (`_salvage`/`best`) is deleted, so a reply that breaks a Hard rule is never returned. Several scripted model replies in `scripts/cli_demo.py`, `scripts/generate_role_samples.py` and `scripts/measure_latency.py` were the old ranked shape and are rewritten in the current register; they are fixtures, not tests.
* Three strict xfails started passing and were moved to normal tests, not re-marked: `test_an_invented_citation_never_reaches_the_caller`, `test_two_invalid_replies_raise_and_nothing_is_returned`, `test_a_dry_run_shows_what_a_retry_costs`.
* The fixed uncertainty sentences (`SENTENCE_NO_DATA`, `SENTENCE_QUIZ_ONLY`, `SENTENCE_NO_SIMILAR`) are the product's own words and say "ranking" and "profile" on purpose, so they are taken out before the register rules are applied to the rest of the text. Without that, every reply that must carry one would fail the internal-vocabulary rule.
