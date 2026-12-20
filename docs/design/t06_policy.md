# T06 Policy

**Status: PROPOSED**

Authored by: coding agent (lead run) — 2026-11-28

T06 (Self-Consistency) is a history-derived profile value for traits T01 through
T05. For each trait, include only decisions that are approved, have a non-null
score for that trait, and carry no situational factor that says the person had
no real choice. Pending and rejected decisions are excluded. A null score is
excluded only for that trait; that decision may remain usable for another trait.
T06 is never extracted by the LLM and is never inferred from a single narrative
or quiz response.

## Situational factors

A situational factor is context, not a disqualification. A decision taken under
an external deadline, an external constraint, low stakes or family pressure
still shows how the person decides, so it counts for T06 and its factor stays on
the record as context. Only a factor whose category means the person had no real
choice is left out, and those categories are listed in
`t06_excluding_factor_categories` in `src/decision_mirror/common/config.py`
(default `emergency`, `coercion`, `no_choice`, `directive`, `incapacity`,
`limited_alternatives`; the `DM_T06_EXCLUDING_FACTOR_CATEGORIES` environment
variable overrides it with a comma-separated list).

The category is read from the factor itself: a stored `SituationalFactor` model
or a dict with a `category` key, matched case-insensitively. A factor given as a
bare string, or as a dict with no usable `category`, is not excluded and the
decision still counts; an unreadable factor never silently removes history.

Updated 2026-12-20, replacing the earlier rule that excluded every decision
carrying any situational factor. On a real five-decision history the old rule
left usable counts of 1, 1, 1, 0 and 3 for T01–T05, so T06 never appeared.

The exclusion works on the categories the extraction schema actually emits. Of
the frozen v2.0 categories (`financial_dependency`, `family_pressure`,
`external_deadline`, `external_constraint`, `limited_alternatives`,
`social_influence`, `low_stakes`, `other`) only `limited_alternatives` says the
person had no real choice, so it is in the default set; every other category the
extractor emits today is context only and the decision counts. A category added
to the schema later is excluded by adding it to
`t06_excluding_factor_categories` (or the environment variable); nothing else
changes.

For the usable population of `n` scores:

```text
mean = sum(scores) / n
population variance = sum((score - mean)^2) / n
population standard deviation = sqrt(population variance)
value = 1 - 2 * population standard deviation
```

Population standard deviation is used because the usable approved decisions are
the complete population for the current history, not an estimate of a larger
unobserved population. The sample standard deviation alternative is an open
point and would divide its squared deviations by `n - 1`; it is not used until
the team explicitly adopts it.

For the settings named in `src/decision_mirror/common/config.py`:

- fewer than `t06_min_usable` (4) usable decisions: `tier = hidden`
- at least 4 and fewer than `t06_strong_at` (8): `tier = moderate`
- at least 8: `tier = strong`

Thus the two thresholds give hidden for 0–3, moderate for 4–7, and strong for
8 or more usable decisions.

## Shift flag

A shift flag fires when the mean of the last `shift_window` usable decisions
differs from the mean of **all** earlier usable decisions before them by at
least `shift_threshold`. Usable decisions for a trait are ordered ascending by
UTC `decision_date`, breaking ties by `decision_id`.

Eligibility requires both:

1. `usable_count >= t06_min_usable` (`4`), and
2. at least `2` usable decisions exist before the last `shift_window` decisions
   (i.e., `usable_count >= shift_window + 2`).

When eligible:

```text
recent = last shift_window usable scores
earlier = all usable scores before recent
shift_flag = abs(mean(recent) - mean(earlier)) >= shift_threshold
```

When ineligible, `shift_flag` is `false`. The same rule applies after per-trait
status, null, and situational exclusions.

Comparisons use `Decimal` arithmetic (`shift_threshold` converted via `Decimal`),
so an exact mathematical equality such as `0.15` is inclusive and fires (`>=`).
No tolerance is applied; values strictly below the threshold remain `false`.

## Synthetic calibration

Updated: 2026-12-04 (Task 5 close-out recalibration against the all-earlier-mean rule)

Fourteen synthetic histories (lengths 5–10 plus two too-short cases) had their
expected labels fixed **before** evaluating any `(shift_window, shift_threshold)`
pair. Decisions marked `S` are the ones a situational factor removes (a
no-choice category under the current rule); they are excluded first.

| # | History | Synthetic sequence (`S` = situational, excluded first) | Expected |
|---:|---|---|---|
| 1 | Stable (len 5) | `[0.50, 0.50, 0.50, 0.50, 0.50]` | N |
| 2 | Stable (len 10) | `[0.62, 0.62, 0.62, 0.62, 0.62, 0.62, 0.62, 0.62, 0.62, 0.62]` | N |
| 3 | Noisy stable ±0.05 (len 7) | `[0.45, 0.55, 0.47, 0.53, 0.46, 0.54, 0.48]` | N |
| 4 | Noisy stable ±0.10 (len 9) | `[0.40, 0.60, 0.42, 0.58, 0.41, 0.59, 0.40, 0.60, 0.43]` | N |
| 5 | Gradual drift (len 6) | `[0.20, 0.26, 0.32, 0.38, 0.44, 0.50]` | Y |
| 6 | Gradual drift (len 8) | `[0.20, 0.25, 0.30, 0.35, 0.40, 0.45, 0.50, 0.55]` | Y |
| 7 | Gradual drift (len 10) | `[0.20, 0.24, 0.28, 0.32, 0.36, 0.40, 0.44, 0.48, 0.52, 0.56]` | Y |
| 8 | Abrupt shift (len 5) | `[0.30, 0.30, 0.70, 0.70, 0.70]` | Y |
| 9 | Abrupt shift (len 8) | `[0.30, 0.30, 0.30, 0.30, 0.70, 0.70, 0.70, 0.70]` | Y |
| 10 | Single non-situational outlier (len 6) | `[0.50, 0.50, 0.50, 0.50, 0.90, 0.50]` | N |
| 11 | Single non-situational outlier (len 8) | `[0.50, 0.50, 0.50, 0.50, 0.50, 0.50, 0.90, 0.50]` | N |
| 12 | Situational outlier → stable (len 7) | `[0.50, 0.52, 0.48, 0.95(S), 0.50, 0.49, 0.51]` | N |
| 13 | Situational outlier → drifting (len 9) | `[0.20, 0.25, 0.30, 0.95(S), 0.35, 0.40, 0.45, 0.50, 0.55]` | Y |
| 14 | Too short after situational (len 5) | `[0.20, 0.90(S), 0.90(S), 0.80, 0.80]` | N |

Every `shift_window` in `{2, 3, 4}` × `shift_threshold` in `{0.10, 0.15, 0.20, 0.25}`
was evaluated against these 14 fixed expectations (`t06_min_usable = 4`):

| Window | Threshold | Agreements | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 | 12 | 13 | 14 |
|---:|---:|---:|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 2 | 0.10 | 12/14 | N | N | N | N | Y | Y | Y | Y | Y | Y | Y | N | Y | N |
| 2 | 0.15 | 12/14 | N | N | N | N | Y | Y | Y | Y | Y | Y | Y | N | Y | N |
| 2 | 0.20 | 11/14 | N | N | N | N | N | Y | Y | Y | Y | Y | Y | N | Y | N |
| 2 | 0.25 | 10/14 | N | N | N | N | N | N | N | Y | Y | N | N | N | N | N |
| 3 | 0.10 | 12/14 | N | N | N | N | Y | Y | Y | Y | Y | Y | Y | N | Y | N |
| 3 | 0.15 | 14/14 | N | N | N | N | Y | Y | Y | Y | Y | N | N | N | Y | N |
| 3 | 0.20 | 13/14 | N | N | N | N | N | Y | Y | Y | Y | N | N | N | Y | N |
| 3 | 0.25 | 10/14 | N | N | N | N | N | N | N | Y | Y | N | N | N | N | N |
| 4 | 0.10 | 11/14 | N | N | N | N | Y | Y | Y | N | Y | Y | Y | N | Y | N |
| 4 | 0.15 | 13/14 | N | N | N | N | Y | Y | Y | N | Y | N | N | N | Y | N |
| 4 | 0.20 | 12/14 | N | N | N | N | N | Y | Y | N | Y | N | N | N | Y | N |
| 4 | 0.25 | 9/14 | N | N | N | N | N | N | N | N | Y | N | N | N | N | N |

The unique winner is `shift_window = 3` and `shift_threshold = 0.15` (14/14
agreements). Margin: among histories expected to flag, the smallest absolute mean
difference is `0.1800` (case 5); among eligible histories expected not to flag,
the largest absolute mean difference is `0.1333...` (cases 10 and 11). The
threshold `0.15` lies cleanly between `0.1333...` and `0.1800`. `shift_window = 3`
and `shift_threshold = 0.15` are stored in `src/decision_mirror/common/config.py`.

## Aggregation boundary

T06 is not part of the aggregation engine in `profiling/aggregation.py`.
Aggregation handles T01–T05 observations; T06 remains a separate
history-derived computation in the later WP4 T06 implementation.