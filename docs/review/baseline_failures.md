# Baseline failures at 1e834eb (PR #54)

Written before Stage 1 hardening was reported. Everything below was measured, not recalled.

## How the baseline was measured

* A clean git worktree at `1e834eb` (`/tmp/base-1e834eb`), not the working tree, so no Stage 1 edit could reach it.
* A fresh virtualenv (`/tmp/base-venv`), **Python 3.10.12**, created with `--system-site-packages`. Every version pinned in `requirements.txt` was already present in the system site-packages and matched the pin exactly (checked with `importlib.metadata`), so nothing was installed and nothing was missing. The machine is offline: no network call, no model download and no missing file is involved in any of these failures. Every model in the suite is a fake.
* Result at `1e834eb`: **57 failed, 937 passed, 1 skipped**.
* The PR #54 description claims *969 passed, 2 skipped* at `1e834eb`. Measured at that commit, the suite does not produce that: the description is stale or describes a different tree. This is recorded as a closeout finding (see the addendum below) and the description must be corrected at the end of Stage 8.
* Category D check: the same run at `3187c58` (the last commit before the advisor rule work) gives the identical 57-test failure set (compared with `comm`: zero differences). None of the 57 is a regression from the v0.2 to v0.9 Advisor commits; all of them predate that work.

## Category B fixes (still-valid rules, failing for another reason)

1. `tests/test_generate_role_samples.py::test_every_recorded_input_is_exactly_what_the_model_was_sent` - the test walked the recorded rows and the client's calls in lockstep. Rows are read back in stored order, which is not the send order, and a retried sample sends the same data payload twice, so the walk drifted and later rows were compared against another sample's call. Now the check is by payload: every recorded input must be a payload the model was actually sent, and no payload may go out that no record kept.
2. `tests/test_role_prompt_registry.py::test_real_registries_exist_and_are_all_draft` - it asserted exactly one prompt entry per role. The advisor registry legitimately holds more than one draft entry. Now it asserts at least one entry and that every entry is `draft`.
3. `tests/test_advisor.py::test_a_placeholder_registry_entry_is_refused_by_the_advisor` - the fixture wrote its placeholder registry under `v0.1` while the loader asks for `ADVISOR_PROMPT_VERSION` (`v0.9`), so the test failed on an unknown version instead of the placeholder rule. The fixture now uses the version the loader asks for, and the placeholder rule itself is unchanged.

## Category C

None. Every failure is reproducible offline with the pinned dependencies; there is no environment or flakiness component. (The single `skip` is `tests/test_storage_contract.py:409`, "file reopen is verified by the file-backed parametrization", and it predates this work.)

## Category A - behaviour Stage 4 replaces on purpose (54)

These encode the ranked, citation-bearing advisor reply that P0-4 removes. They are marked `@pytest.mark.xfail(strict=True, reason="P0-4 replaced in Stage 4: ...")`. None was deleted, weakened or made non-strict, and a strict xfail fails the run if the behaviour comes back without the mark being removed.

| Test | One-line cause | Category |
| --- | --- | --- |
| `tests/test_advisor.py::test_a_bare_trait_id_that_was_not_sent_is_rejected` | asserts the ranked, citation-bearing reading the redesign replaces | A |
| `tests/test_advisor.py::test_a_citation_id_that_contains_a_judgment_word_is_not_flagged` | asserts bracket citations ([T01], [SYN_OMAR_08]) inside the reading | A |
| `tests/test_advisor.py::test_a_decision_that_c3_did_not_return_cannot_be_used_as_an_example` | asserts the ranked, citation-bearing reading the redesign replaces | A |
| `tests/test_advisor.py::test_a_justification_without_any_citation_is_rejected` | asserts bracket citations ([T01], [SYN_OMAR_08]) inside the reading | A |
| `tests/test_advisor.py::test_a_trait_without_a_score_cannot_be_cited - ...` | asserts the ranked, citation-bearing reading the redesign replaces | A |
| `tests/test_advisor.py::test_an_invalid_reply_is_retried_once_with_the_reasons` | asserts the ranked, citation-bearing reading the redesign replaces | A |
| `tests/test_advisor.py::test_an_invented_citation_never_reaches_the_caller` | asserts bracket citations ([T01], [SYN_OMAR_08]) inside the reading | A |
| `tests/test_advisor.py::test_an_option_that_was_not_offered_is_rejected` | asserts a ranked option list with per-option justifications | A |
| `tests/test_advisor.py::test_claims_about_past_decisions_are_rejected_when_none_were_found[History shows a steady preference for low commitments.]` | fixture carries the ranking and bracket citations the reading drops | A |
| `tests/test_advisor.py::test_claims_about_past_decisions_are_rejected_when_none_were_found[In similar past decisions the user chose cheaper rooms.]` | fixture carries the ranking and bracket citations the reading drops | A |
| `tests/test_advisor.py::test_claims_about_past_decisions_are_rejected_when_none_were_found[Previously the user preferred short leases.]` | fixture carries the ranking and bracket citations the reading drops | A |
| `tests/test_advisor.py::test_claims_about_past_decisions_are_rejected_when_none_were_found[The user has always avoided fixed terms.]` | fixture carries the ranking and bracket citations the reading drops | A |
| `tests/test_advisor.py::test_claims_about_past_decisions_are_rejected_when_none_were_found[Your past decisions show a preference for flexibility.]` | fixture carries the ranking and bracket citations the reading drops | A |
| `tests/test_advisor.py::test_empty_retrieval_rejects_any_decision_citation` | asserts bracket citations ([T01], [SYN_OMAR_08]) inside the reading | A |
| `tests/test_advisor.py::test_empty_retrieval_says_so_and_still_ranks_the_options` | asserts a ranked option list with per-option justifications | A |
| `tests/test_advisor.py::test_empty_retrieval_without_the_sentence_is_rejected` | asserts an empty retrieval still ranks every option | A |
| `tests/test_advisor.py::test_every_citation_in_a_returned_advice_was_sent` | asserts bracket citations ([T01], [SYN_OMAR_08]) inside the reading | A |
| `tests/test_advisor.py::test_every_option_appears_exactly_once_in_the_result` | asserts a ranked option list with per-option justifications | A |
| `tests/test_advisor.py::test_few_decisions_profile_states_the_number_of_decisions` | asserts the ranked, citation-bearing reading the redesign replaces | A |
| `tests/test_advisor.py::test_judgment_words_are_matched_in_any_case_but_not_inside_other_words` | fixture is a one-paragraph, citation-bearing reply | A |
| `tests/test_advisor.py::test_prompt_exists_is_draft_and_names_every_rule` | asserts ADVISOR_PROMPT_VERSION == v0.1 and the v0.1 ranking rules | A |
| `tests/test_advisor.py::test_quiz_only_profile_must_say_so - IndexError...` | asserts the ranked, citation-bearing reading the redesign replaces | A |
| `tests/test_advisor.py::test_ranks_must_run_from_one_without_gaps_or_repeats[ranks0]` | asserts a ranked option list with per-option justifications | A |
| `tests/test_advisor.py::test_ranks_must_run_from_one_without_gaps_or_repeats[ranks1]` | asserts a ranked option list with per-option justifications | A |
| `tests/test_advisor.py::test_ranks_must_run_from_one_without_gaps_or_repeats[ranks2]` | asserts a ranked option list with per-option justifications | A |
| `tests/test_advisor.py::test_ranks_must_run_from_one_without_gaps_or_repeats[ranks3]` | asserts a ranked option list with per-option justifications | A |
| `tests/test_advisor.py::test_result_is_ordered_by_rank_even_if_the_reply_is_not` | asserts a ranked option list with per-option justifications | A |
| `tests/test_advisor.py::test_role_sends_the_prompt_and_only_the_evidence` | asserts the ranked, citation-bearing reading the redesign replaces | A |
| `tests/test_advisor.py::test_rule_decision_that_was_not_returned_is_rejected` | asserts the ranked, citation-bearing reading the redesign replaces | A |
| `tests/test_advisor.py::test_rule_duplicated_option_is_rejected - Asser...` | asserts a ranked option list with per-option justifications | A |
| `tests/test_advisor.py::test_rule_judgment_language_is_rejected[justification-bad]` | fixture is a one-paragraph, citation-bearing reply | A |
| `tests/test_advisor.py::test_rule_judgment_language_is_rejected[justification-good]` | fixture is a one-paragraph, citation-bearing reply | A |
| `tests/test_advisor.py::test_rule_judgment_language_is_rejected[justification-inconsistent]` | fixture is a one-paragraph, citation-bearing reply | A |
| `tests/test_advisor.py::test_rule_judgment_language_is_rejected[justification-irrational]` | fixture is a one-paragraph, citation-bearing reply | A |
| `tests/test_advisor.py::test_rule_judgment_language_is_rejected[pattern-bad]` | fixture is a one-paragraph, citation-bearing reply | A |
| `tests/test_advisor.py::test_rule_judgment_language_is_rejected[pattern-good]` | fixture is a one-paragraph, citation-bearing reply | A |
| `tests/test_advisor.py::test_rule_judgment_language_is_rejected[pattern-inconsistent]` | fixture is a one-paragraph, citation-bearing reply | A |
| `tests/test_advisor.py::test_rule_judgment_language_is_rejected[pattern-irrational]` | fixture is a one-paragraph, citation-bearing reply | A |
| `tests/test_advisor.py::test_rule_judgment_language_is_rejected[tension-bad]` | fixture is a one-paragraph, citation-bearing reply | A |
| `tests/test_advisor.py::test_rule_judgment_language_is_rejected[tension-good]` | fixture is a one-paragraph, citation-bearing reply | A |
| `tests/test_advisor.py::test_rule_judgment_language_is_rejected[tension-inconsistent]` | fixture is a one-paragraph, citation-bearing reply | A |
| `tests/test_advisor.py::test_rule_judgment_language_is_rejected[tension-irrational]` | fixture is a one-paragraph, citation-bearing reply | A |
| `tests/test_advisor.py::test_rule_missing_required_field_is_rejected[ranked_options]` | asserts a ranked option list with per-option justifications | A |
| `tests/test_advisor.py::test_rule_skipped_option_is_rejected - Assertio...` | asserts a ranked option list with per-option justifications | A |
| `tests/test_advisor.py::test_rule_trait_that_was_not_sent_is_rejected_in_brackets` | asserts the ranked, citation-bearing reading the redesign replaces | A |
| `tests/test_advisor.py::test_running_the_advisor_changes_nothing_in_storage_and_runs_no_sql` | asserts the returned reply still has ranked_options | A |
| `tests/test_advisor.py::test_text_in_brackets_that_is_not_evidence_is_rejected` | asserts the ranked, citation-bearing reading the redesign replaces | A |
| `tests/test_advisor.py::test_two_invalid_replies_raise_and_nothing_is_returned` | asserts the ranked reply schema | A |
| `tests/test_advisor.py::test_valid_response_is_returned_as_the_existing_advice_schema` | asserts the ranked, citation-bearing reading the redesign replaces | A |
| `tests/test_cli_demo.py::test_advice_ranks_every_option - assert [] == ...` | asserts a ranked option list with per-option justifications | A |
| `tests/test_gate2_roles_pipeline.py::test_gate2_omar_roles_pipeline - d...` | scripted model reply is the ranked advice shape | A |
| `tests/test_measure_latency.py::test_a_dry_run_shows_what_a_retry_costs` | canned dry-run reply is the ranked advice shape, rejected by the current validator | A |
| `tests/test_rate_limit_data_loss.py::test_advice_is_retried_and_still_ranks_every_option` | asserts a ranked option list with per-option justifications | A |
| `tests/test_reference_scenario_omar.py::test_omar_end_to_end_through_the_services` | end-to-end scenario asserts a ranking | A |

## Additions to the master instruction document

These are the rules this triage adds to the stage instructions; they are stated here so the document and the branch carry the same text.

* **End of Stage 4.** Zero `xfail` marks remain in the suite. Every test in the table above is either rewritten to the behaviour Stage 4 introduces, or deleted with the reason recorded in the commit message. `pytest -q` must show `0 failed, 0 xfailed, 0 skipped` for the advisor tests.
* **End of Stage 8 (closeout).** The closeout fails if any `xfail` or `skip` exists anywhere in the suite. The three numbers - passed, xfailed, failed - are reported separately every stage; "green" means `failed == 0` and `xfailed == 0`.
* **Closeout finding.** "PR #54 description claims 969 passed; measured at 1e834eb: 57 failed, 937 passed, 1 skipped." The PR description is corrected at the end of Stage 8, and the corrected text is the measured numbers of the final tree.
