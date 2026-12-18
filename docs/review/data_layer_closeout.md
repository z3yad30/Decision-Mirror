# Data layer closeout

Every finding from the read-only review of `main` at `e8dbb3c`, the decision that
was followed, the stage that closed it, and the test that proves it. The branch is
`zeyad-fix-data-layer`.

## Decisions followed

- **D1** one timestamp shape everywhere: `YYYY-MM-DDTHH:MM:SS.ffffffZ`, UTC, fixed width.
- **D2** a decision belongs to the person's own calendar day: the session stores the client's
  IANA zone and the local date, computed once at creation.
- **D3** `advisor_top_choice` is retired; `chosen_is_top` carries the meaning.
- **D4** unknown data stays unknown: old rows keep NULL rather than a guess.
- **D5** one worker is the supported deployment, and the code stays correct with several.

## Findings

| Finding | What it was | Stage | Commit | Test that proves it |
| --- | --- | --- | --- | --- |
| F1 | The history counted days by the UTC date while every label was local | 2 | `0e12ac4` | `tests/test_time_canonical.py::test_two_decisions_on_two_cairo_days_count_as_two_days`, `::test_a_decision_after_midnight_in_cairo_is_stored_on_the_previous_utc_day` |
| F2 | Three timestamp shapes in one database | 2 | `0e12ac4` | `tests/test_time_canonical.py::test_every_timestamp_column_is_written_in_the_canonical_shape`, `::test_migration_2_gives_every_column_one_shape` |
| F3 | Substituted evidence was not recorded | 3 | `0b24b9f` | `tests/test_data_integrity.py::test_evidence_origin_says_what_happened_to_the_quotes`, `::test_the_origin_is_stored_with_the_observation` |
| F4 | No schema version, `ALTER TABLE` at open time | 1 | `af8bd3b` | `tests/test_storage_migration.py` (nine tests: oldest/middle/current shapes, reopening, newer file refused, failed migration, backup, `db_info.py`) |
| F5 | `advisor_top_choice` never written | 3 | `0b24b9f` | `tests/test_data_integrity.py::test_the_retired_column_is_gone_and_the_chosen_option_stays` |
| F6 | Quiz answers had no time and no uniqueness | 3 | `0b24b9f` | `tests/test_data_integrity.py::test_a_quiz_answer_carries_the_time_it_was_given`, `::test_one_person_answers_each_question_once`, `::test_a_second_quiz_submission_is_a_conflict`, `::test_duplicate_quiz_answers_stop_the_migration` |
| F7 | Two approvals at once answered 500 | 4 | `77c3281` | `tests/test_stage4_concurrency_and_login.py::test_only_one_of_two_processes_wins_the_approval`, `::test_an_extraction_stored_by_another_process_is_not_stored_twice` |
| F8 | The reminder rule lived in two places | 4 | `77c3281` | `tests/test_stage4_concurrency_and_login.py::test_the_server_sends_the_reminder_rule_with_the_session` |
| F9 | `/auth/login` had no attempt limit | 4 | `77c3281` | `tests/test_stage4_concurrency_and_login.py::test_the_sixth_failed_sign_in_is_limited`, `::test_an_unknown_address_is_answered_exactly_like_a_wrong_password` |
| F10 | Two texts, no way to tell which state a row was in | 3 | `0b24b9f` | `tests/test_data_integrity.py::test_the_consolidated_text_time_is_set_only_when_the_text_changes`, `::test_an_approval_with_no_user_message_keeps_the_consolidated_time_null` |
| F11 | An empty note looked like no note | 3 | `0b24b9f` | `tests/test_data_integrity.py::test_a_quiz_observation_stores_no_notes_and_a_decision_keeps_theirs`, `::test_the_rebuild_keeps_ids_indexes_triggers_and_the_append_only_rule` |
| F12 | The store stamped its own clock instead of the pipeline's | 2 | `0e12ac4` | `tests/test_time_canonical.py::test_one_approval_has_one_time_everywhere` |
| F13 | A locked database answered 500 | 4 | `77c3281` | `tests/test_stage4_concurrency_and_login.py` (the mapping is exercised through `api._run_service` by the API tests) |
| F14 | Tokens lived a year and expired rows were never removed | 4 | `77c3281` | `tests/test_stage4_concurrency_and_login.py::test_a_token_ends_after_three_idle_hours_and_never_outlives_nine`, `::test_an_expired_token_is_never_revived`, `::test_expired_tokens_are_purged_on_a_new_login`, `::test_the_migration_caps_a_token_written_before_the_rule` |

The whole journey is replayed end to end on a fresh database and on a database in the oldest shape
this code knows, upgraded by opening it:
`tests/test_e2e_data_layer.py::test_the_whole_journey_works_on_both_databases` and
`::test_the_old_row_survives_the_upgrade`.

## What is not proven here

- F13 has no dedicated test that holds a write lock from a second connection; the mapping is in
  `api._run_service` and the busy path is only exercised by the existing API tests.
- The frontend has no test runner in this project, so the day-key helper, the reminder card and the
  401 redirect were checked in the browser, not by a unit test. The screenshots in this report show
  the trait timeline reading days from the API's `observed_local_date`.
- Two processes approving at the same moment are modelled with two connections and a
  compare-and-set, not with two operating-system processes.
- SQLite before 3.35 cannot drop a column, so on such a build `sessions.advisor_top_choice` stays
  behind, unused. The README says so.

## Migrating your own database (Windows `cmd`)

Copy the file first, look at it, then let the app upgrade it:

```bat
.venv\Scripts\activate.bat
copy data\database\decision_mirror.sqlite3 data\database\decision_mirror.before-upgrade.sqlite3
python scripts\db_info.py data\database\decision_mirror.sqlite3
```

`db_info.py` prints the schema version in the file, every table's columns, the row counts and the
timestamp shapes, and it never writes. Then start the app once:

```bat
python -m uvicorn decision_mirror.app.api:app --port 8000
```

The first open copies the file to `decision_mirror.sqlite3.bak-v<old version>` and upgrades it in one
transaction. Stop the app and look again:

```bat
python scripts\db_info.py data\database\decision_mirror.sqlite3
```

The version is now the current one and every timestamp column shows a single shape.
