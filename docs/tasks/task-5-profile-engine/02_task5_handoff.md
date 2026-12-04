# Task 5 Handoff

## Built in Task 5

**WP1 — Shared models and configuration:** strict Pydantic domain models,
UTC decision datetimes, lifecycle validation, provenance fields, and a single
`Settings` object. No Task 5 value is copied into another module.

**WP2 — Storage:** SQLite and repository interfaces isolate all reads and writes
by `user_id`, retain append-only observations, join extraction provenance into
approved decision records, and support complete account deletion.

**WP3 — Aggregation:** T01-T05 observations are weighted by confidence, source,
and situational factor. T06 is not aggregated here.

**WP4 — T06:** approved, non-null, non-situational per-trait histories are
ordered by UTC date and decision ID; population variance produces T06, and the
shift flag uses the final calibrated rule.

**WP5 — Session lifecycle:** pending decisions can approve or reject; approval
sets the UTC approval date; reminder age is measured from decision time.

**WP6 — Quiz:** a deterministic 25-question client payload and server-only
125-answer key produce fixed-anchor `TraitObservation` values.

**WP7 — Security:** repository secret scanning, isolation tests, SQL
construction checks, and a privacy/security baseline.

**WP8 — Synthetic data:** seeded synthetic histories are labelled and carry
`SYN_`-prefixed IDs.

## Public functions

- `decision_mirror.common.synthetic.refuse_unlabelled(records) -> None`
- `decision_mirror.common.synthetic.build_synthetic_users(seed: int = 42) -> list[dict[str, Any]]`
- `decision_mirror.profiling.aggregation.observation_weight(observation: TraitObservation, settings: Settings) -> float`
- `decision_mirror.profiling.aggregation.compute_trait_state(observations: Sequence[TraitObservation], settings: Settings) -> TraitState`
- `decision_mirror.profiling.aggregation.compute_profile(observations: Sequence[TraitObservation], settings: Settings) -> dict[TraitId, TraitState]`
- `decision_mirror.profiling.self_consistency.shift_flag(usable_scores: Iterable[object], shift_window: int, shift_threshold: object, min_usable: int | None = None) -> bool`
- `decision_mirror.profiling.self_consistency.compute_t06(decisions: Iterable[object], settings: Settings) -> dict[TraitId, T06State]`
- `decision_mirror.sessions.state.apply_event(session, event, now) -> session`
- `decision_mirror.sessions.state.is_reminder_due(session, now, settings: Settings) -> bool`
- `decision_mirror.quiz.content.load_quiz() -> list[dict[str, Any]]`
- `decision_mirror.quiz.scoring.score_answers(answers: dict[str, str]) -> list[TraitObservation]`

## Final settings

| Setting | Default | Environment override |
|---|---:|---|
| `t06_min_usable` | 4 | `DM_T06_MIN_USABLE` |
| `t06_strong_at` | 8 | `DM_T06_STRONG_AT` |
| `reminder_days` | 7 | `DM_REMINDER_DAYS` |
| `situational_weight` | 0.5 | `DM_SITUATIONAL_WEIGHT` |
| `quiz_weight` | 0.5 | `DM_QUIZ_WEIGHT` |
| `quiz_confidence` | 0.30 | `DM_QUIZ_CONFIDENCE` |
| `confidence_k` | 1.0 | `DM_CONFIDENCE_K` |
| `recency_half_life_days` | null | `DM_RECENCY_HALF_LIFE_DAYS` |
| `shift_window` | 3 | `DM_SHIFT_WINDOW` |
| `shift_threshold` | 0.15 | `DM_SHIFT_THRESHOLD` |

## Data flow

Quiz answers become T01-T05 quiz observations through `score_answers`.
Approved extraction results become T01-T06 decision observations. The
aggregation engine consumes T01-T05 observations and returns five
`TraitState` values. `compute_t06` separately consumes approved, non-null,
non-situational decision histories to return T06 values and shift flags.

## Deliberately not built

Advisory and retrieval implementations are placeholders. There is no API,
authentication, sign-in credential storage, or real recency-decay
implementation. Sign-in credentials are a later API concern.

## Known limits

The settings are proposed and not validated on real users. The synthetic
generator and Omar scenario are not measured human evidence. Human review is
completed on 20 items with 90% agreement, but independence limits remain
documented. The quiz, aggregation, and T06 policies are policy baselines, not
validated clinical models.

## Policy locations

- Aggregation: `docs/design/aggregation_policy.md`
- T06: `docs/design/t06_policy.md`
- Security: `docs/design/security_baseline_stage_ab.md`
- Privacy: `docs/design/privacy_notice_draft.md`
- Storage: `docs/tasks/task-5-profile-engine/notes/wp2_storage_design.md`
