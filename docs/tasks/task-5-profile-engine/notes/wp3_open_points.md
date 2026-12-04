# WP3 Open Points (Aggregation Policy)

Owner: Mohamed Abdelhakam Abdelaal · Zeyad decides.
Status: reconciled 2026-12-04 against `src/decision_mirror/common/config.py`,
`src/decision_mirror/profiling/aggregation.py`, and
`docs/design/aggregation_policy.md`.

| Open point | Status | Final decision |
|---|---|---|
| 1. `confidence_k` location | Settled | `confidence_k = 1.0`, in `Settings`, constrained to `> 0`, override `DM_CONFIDENCE_K`. |
| 2. Observation with confidence 0.0 | Settled | A scored observation with confidence zero has zero weight and is not counted as usable evidence. |
| 3. Confidence ignores agreement | Settled | No dispersion penalty in v1; inconsistency is measured separately by T06. |
| 4. Property-(b) inequality | Settled | The defaults satisfy `5 * quiz_confidence * quiz_weight < 1.5`; `test_config.py` verifies the property. |
| 5. Status values | Settled | `sufficient` / `insufficient`; no separate low-confidence status. |
| 6. `n_observations_used` | Settled | Count scored observations with weight greater than zero. |
| 7. Quiz confidence | Settled | Quiz observations use `settings.quiz_confidence = 0.30`, not gold 0.70 source confidence. |
| 8. Recency date | Settled for v1 | Recency is disabled (`recency_half_life_days = None`); no observation date is required by the v1 engine. |
| 9. Weight validation | Settled as proposed | `situational_weight = 0.5`, `quiz_weight = 0.5`, and `confidence_k = 1.0` are proposed and not validated on real users. |
| 10. Weak traits | Settled | No per-trait weights in v1. |

No open point cited by `docs/design/aggregation_policy.md` is unresolved;
policy references use the settled values above.
