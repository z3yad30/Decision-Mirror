P02 — The requested `00_task5_brief.md` and `01_task5_schedule.md` do not exist; I treated the checked-in PDF versions as the available source of truth and did not add duplicate Markdown source documents.
P02 — No remote branch name contains `t5-wp4` after fetch; I used `origin/main` as directed and created `lead-fix/p02-wp4`.
P02 — The requested Omar scenario file was absent, so I authored all nine synthetic records to the supplied creation specification.
P02 — All nine scenario decisions are approved; the brief requires the first four to be approved and the later five to shift the example trait, but does not require pending or rejected rows, so keeping one approved history makes the checkpoints directly comparable.
P02 — I placed the situational decision at record 5 and the T03 null at record 9 so the first checkpoint retains four usable values for every trait while the final checkpoint exercises both exclusion rules.
P02 — The brief requires the scenario's shift flag to fire but the project-wide calibration policy is outside this deliverable; I used a four-observation window and an illustrative 0.20 threshold for the scenario check only, and explicitly marked it non-global.
P02 — Exact table-to-JSON verification found the T05 value omitted from the situational decision's Markdown row; I added `0.61 / 0.70` to make the visible row match the JSON block.
P02 — Per follow-up request, I created text-preserving Markdown copies of both checked-in PDFs in page order, retaining their wording and normalizing typographic ligatures for searchable text without editorial changes.
P5 — The activation script was blocked by process execution policy; I enabled script execution only for the current PowerShell process and used the existing `.venv`.
P5 — Pydantic v2.14.1 is already installed; I pinned that exact installed version and did not add `pydantic-settings`.
P5 — Plain Pydantic `Settings` reads `DM_*` overrides in `__init__`, keeping environment override support separate from the prohibited `pydantic-settings` package.
P5 — The frozen contract requires trait names inside extraction objects, while the brief defines `TraitObservation` without a trait name; I kept extraction trait names on a separate strict `ExtractionTrait` model.
P5 — WP2 is documents only: I did not add or modify code under `src/decision_mirror/storage/`.
P5 — The storage design uses `sessions.decision_id` as the primary key and retains `session_id` as a unique session key because `DecisionRecord` identifies decisions by `decision_id`, while the brief and existing draft also use `session_id`.
P5 — JSON text columns represent `evidence`, `situational_factor`, and validation warnings; this preserves Pydantic list/nested-object values while keeping SQLite's native scalar column types.
P5 — The Chapter 3 PDF had no installed local text extractor, so I reconciled the design to the entity names explicitly listed by section 6.2 and the WP1 Pydantic models rather than changing it to code or inventing an extracted diagram.
P5 — I selected the calibrated T06 shift defaults `shift_window = 4` and `shift_threshold = 0.15`: among the required 12 synthetic pairs, this pair flags gradual drift and abrupt shift while not flagging stable, noisy-stable, too-short, or the history with one situational decision.
P5 — I recomputed the Omar 4-decision and 9-decision T06 values outside the repository with the population-SD formula; all authored checkpoint values match the recomputation, so no scenario or JSON correction was needed.
P6 — The WP3 policy's existing `confidence_k = 1.5` is not present in the WP1 `Settings` model; I adopted the brief's simplest baseline `k = 1.0`, removed `confidence_k`, and recomputed every aggregation oracle.
P6 — I changed oracle observations from the policy-mismatched `situational_category` field to `situational_factor`, using `null` or a category/object shape, so the fixture matches the policy and source models.
P6 — I removed the non-policy `confidence_k_changed` fixture and rebuilt all remaining oracle expected values and working arithmetic with the independently recomputed formulas.
P5 Issue 3 correction — Chapter 3 page 4 was visually inspected and text-extracted. The ERD has no separate Decision entity: Session represents the decision fields and Session 1 -> 0..1 ExtractionResult. The ERD also explicitly shows ExtractionResult 1 -> N TraitObservation and QuizResponse 1 -> N TraitObservation. The WP2 design now links organic observations to `extraction_results.decision_id` and quiz observations to `quiz_responses.quiz_response_id`; it does not invent a direct Session-to-TraitObservation FK.

P6 — The approved brief Chapter 3-aligned WP2 design is authoritative over the pre-existing storage draft API. I reconciled `interfaces.py` and `sqlite_store.py` to `decision_id` session identity, separate extraction/quiz observation owners, Pydantic field names, and append-only SQLite triggers. The design's quiz repository remains a separate concrete storage capability; the brief requires five repository interfaces, so no sixth abstract repository interface was added.

P7 — 2026-12-04: I added `confidence_k = 1.0` with a positive-only Pydantic constraint to `Settings` because the aggregation engine uses the policy's fixed v1 confidence constant and the assigned checklist requires tunable constants to come from `Settings`.
P7 — 2026-12-04: I corrected `test_aggregation.py` to read the policy/source-model field `situational_factor` from oracle records instead of the obsolete `situational_category` key; no oracle values or frozen files were changed.

P8 — 2026-12-04: I extended `refuse_unlabelled` to validate nested `users`, `decisions`, and `quiz_observations` in synthetic payloads and updated the CLI to guard the complete payload before writing it; no frozen files or synthetic Omar values were changed.

## CLEANUP (Task 5 close-out)
- Found during resume audit — D2: README.md and docs/PROJECT_GUIDE.md still contained stale pending human-review and approval statements; updated the close-out status to completed human review with independence limits.
- Found during resume audit — WP1: wp1_models_config.md had stale `shift_window = 4` and omitted `confidence_k`; regenerated the settings table from Settings.
- Found during resume audit — WP3: wp3_open_points.md listed `confidence_k = 1.5` and unsettled points that are settled by the final code/policy; reconciled the open-point list to the implemented 1.0 baseline.
- Found during resume audit — WP2: the model-to-column table still listed provenance on sessions; corrected provenance and approval-date ERD mappings and documented deferred API credentials.
