# Omar reference scenario

Authored by: coding agent (lead run) — 2026-11-27

This is a fully synthetic reference history for user `SYN_OMAR`. Every decision
record below is invented, is marked `synthetic: true`, and describes no real
person or event. Descriptions were checked with normalized substring matching
against the scenario/answer text in `quiz_gold_v1.0.json` and the decision text
in `organic_gold_v1.0.json` and `edge_cases_v1.0.json`; no description matched.

All nine decisions are approved and have strictly ascending dates in the past.
Each numeric trait entry is `score / confidence`. Confidence is recorded for
completeness but is not part of the T06 calculation. A null score has confidence
`0.0` and includes its reason.

| ID | Date | Synthetic description | Status | Synthetic | T01 score / confidence | T02 score / confidence | T03 score / confidence | T04 score / confidence | T05 score / confidence | Situational factor |
|---|---|---|---|---|---:|---:|---:|---:|---:|---|
| SYN_OMAR_01 | 2024-02-11 | I took a smaller workshop room after comparing several lease terms. | approved | true | 0.43 / 0.82 | 0.34 / 0.78 | 0.30 / 0.72 | 0.62 / 0.81 | 0.40 / 0.75 | No |
| SYN_OMAR_02 | 2024-04-03 | I booked a mountain lodge only after reviewing the cancellation options. | approved | true | 0.48 / 0.84 | 0.41 / 0.80 | 0.40 / 0.76 | 0.58 / 0.79 | 0.45 / 0.78 | No |
| SYN_OMAR_03 | 2024-07-22 | I replaced an aging screen with a refurbished unit after testing samples. | approved | true | 0.52 / 0.86 | 0.48 / 0.82 | 0.50 / 0.80 | 0.60 / 0.83 | 0.50 / 0.81 | No |
| SYN_OMAR_04 | 2024-10-14 | I delayed a neighborhood planting plot until the annual fee was confirmed. | approved | true | 0.57 / 0.88 | 0.55 / 0.84 | 0.60 / 0.82 | 0.56 / 0.85 | 0.55 / 0.83 | No |
| SYN_OMAR_05 | 2025-01-08 | A rail service interruption reshaped my route choice for the regional fair. | approved | true | 0.16 / 0.70 | 0.61 / 0.70 | 0.65 / 0.70 | 0.55 / 0.70 | 0.61 / 0.70 | Yes — `external_constraint`: A temporary rail disruption limited the available routes. |
| SYN_OMAR_06 | 2025-03-17 | I chose a flexible evening course instead of the fixed-term cohort. | approved | true | 0.19 / 0.76 | 0.63 / 0.77 | 0.65 / 0.78 | 0.49 / 0.79 | 0.64 / 0.78 | No |
| SYN_OMAR_07 | 2025-06-02 | I scheduled a repair visit after the replacement parts arrived. | approved | true | 0.24 / 0.78 | 0.66 / 0.79 | 0.70 / 0.80 | 0.46 / 0.81 | 0.60 / 0.80 | No |
| SYN_OMAR_08 | 2025-09-11 | I shared a workroom to keep the recurring monthly cost manageable. | approved | true | 0.29 / 0.80 | 0.69 / 0.81 | 0.75 / 0.82 | 0.42 / 0.83 | 0.57 / 0.82 | No |
| SYN_OMAR_09 | 2026-02-26 | I returned to one project outline after comparing notes from earlier attempts. | approved | true | 0.34 / 0.82 | 0.72 / 0.83 | null / 0.0 — The narrative does not provide evidence relevant to T03. | 0.38 / 0.84 | 0.53 / 0.84 | No |

## T06 checkpoints

T06 uses approved decisions that have a score for the trait and no situational
factor that says the person had no real choice. A factor in any other category
stays on the decision as context and the decision still counts
(`docs/design/t06_policy.md`). The population standard deviation is used:

`T06 = 1 - 2 × population_SD(scores)`, where
`population_SD = sqrt(sum((score - mean)^2) / usable_count)`.

Values below are rounded to two decimals. The usable count is shown separately
for every trait.

| Trait | 4-decision checkpoint: T06 (usable count) | 9-decision checkpoint: T06 (usable count) |
|---|---:|---:|
| T01 | 0.90 (4) | 0.72 (9) |
| T02 | 0.84 (4) | 0.75 (9) |
| T03 | 0.78 (4) | 0.71 (8) |
| T04 | 0.96 (4) | 0.84 (9) |
| T05 | 0.89 (4) | 0.85 (9) |

### Exclusions

- At the 4-decision checkpoint, no decision is excluded: decisions 1–4 are
  approved, non-situational, and have non-null scores for all five traits.
- At the 9-decision checkpoint, `SYN_OMAR_05` is **not** excluded: its
  situational factor is an `external_constraint` (a rail disruption limited the
  routes), which is context only, so the decision still counts for every trait
  it scores. Only a factor whose category means the person had no real choice
  (emergency, coercion, no_choice, directive, incapacity) removes a decision.
- `SYN_OMAR_09` is excluded for T03 only because its T03 score is null. It
  remains usable for T01, T02, T04, and T05.
- No decision is pending or rejected; therefore none is excluded for status.

### Hand calculation

The following values were computed in a throwaway Python script outside the
repository. `sum_sq` is `sum((score - mean)^2)`; the population variance is
`sum_sq / n`.

**4-decision checkpoint**

- T01 scores `[0.43, 0.48, 0.52, 0.57]`: sum `2.00`; mean `0.50000000`;
  sum_sq `0.0106000000`; variance `0.0026500000`; SD `0.0514781507`;
  `1 - 2 × 0.0514781507 = 0.8970436986` → **0.90**.
- T02 scores `[0.34, 0.41, 0.48, 0.55]`: sum `1.78`; mean `0.44500000`;
  sum_sq `0.0245000000`; variance `0.0061250000`; SD `0.0782623792`;
  `1 - 2 × 0.0782623792 = 0.8434752416` → **0.84**.
- T03 scores `[0.30, 0.40, 0.50, 0.60]`: sum `1.80`; mean `0.45000000`;
  sum_sq `0.0500000000`; variance `0.0125000000`; SD `0.1118033989`;
  `1 - 2 × 0.1118033989 = 0.7763932023` → **0.78**.
- T04 scores `[0.62, 0.58, 0.60, 0.56]`: sum `2.36`; mean `0.59000000`;
  sum_sq `0.0020000000`; variance `0.0005000000`; SD `0.0223606798`;
  `1 - 2 × 0.0223606798 = 0.9552786405` → **0.96**.
- T05 scores `[0.40, 0.45, 0.50, 0.55]`: sum `1.90`; mean `0.47500000`;
  sum_sq `0.0125000000`; variance `0.0031250000`; SD `0.0559016994`;
  `1 - 2 × 0.0559016994 = 0.8881966011` → **0.89**.

**9-decision checkpoint**

- T01 usable scores `[0.43, 0.48, 0.52, 0.57, 0.16, 0.19, 0.24, 0.29, 0.34]`:
  sum `3.22`; mean `0.35777778`; sum_sq `0.1775555556`;
  variance `0.0197283951`; SD `0.1404578053`;
  `1 - 2 × 0.1404578053 = 0.7190843894` → **0.72**.
- T02 usable scores `[0.34, 0.41, 0.48, 0.55, 0.61, 0.63, 0.66, 0.69, 0.72]`:
  sum `5.09`; mean `0.56555556`; sum_sq `0.1370222222`;
  variance `0.0152246914`; SD `0.1233883761`;
  `1 - 2 × 0.1233883761 = 0.7532232478` → **0.75**.
- T03 usable scores `[0.30, 0.40, 0.50, 0.60, 0.65, 0.65, 0.70, 0.75]`:
  sum `4.55`; mean `0.56875000`; sum_sq `0.1696875000`;
  variance `0.0212109375`; SD `0.1456397525`;
  `1 - 2 × 0.1456397525 = 0.7087204950` → **0.71**.
- T04 usable scores `[0.62, 0.58, 0.60, 0.56, 0.55, 0.49, 0.46, 0.42, 0.38]`:
  sum `4.66`; mean `0.51777778`; sum_sq `0.0565555556`;
  variance `0.0062839506`; SD `0.0792713733`;
  `1 - 2 × 0.0792713733 = 0.8414572534` → **0.84**.
- T05 usable scores `[0.40, 0.45, 0.50, 0.55, 0.61, 0.64, 0.60, 0.57, 0.53]`:
  sum `4.85`; mean `0.53888889`; sum_sq `0.0488888889`;
  variance `0.0054320988`; SD `0.0737027731`;
  `1 - 2 × 0.0737027731 = 0.8525944538` → **0.85**.

### Shift results (`shift_window = 3`, `shift_threshold = 0.15`)

Using the final policy (`shift_window = 3`, `shift_threshold = 0.15`, `t06_min_usable = 4`, requiring at least 2 earlier usable decisions before the last 3):

- **4-decision checkpoint:** Every trait has 4 usable decisions and only 1 earlier decision before the last 3 (`1 < 2`), so every trait is ineligible and `shift_flag = false`.
- **9-decision checkpoint:**

| Trait | Usable | Earlier mean | Recent mean (last 3) | Absolute difference | Shift flag |
|---|---:|---:|---:|---:|---|
| T01 | 9 | `0.391667` | `0.290000` | `0.101667` | `false` |
| T02 | 9 | `0.503333` | `0.690000` | `0.186667` | `true` |
| T03 | 8 | `0.490000` | `0.700000` | `0.210000` | `true` |
| T04 | 9 | `0.566667` | `0.420000` | `0.146667` | `false` |
| T05 | 9 | `0.525000` | `0.566667` | `0.041667` | `false` |

## End-to-end scenario for Task 6 (F1, proposed)

Proposed by Ahmed in F1, on the scenario Zeyad wrote in Task 5. Nothing above or in the
machine-readable block below changes. This section only says how the same nine decisions
are used by the Task 6 tests.

The nine decisions are not all stored history. `SYN_OMAR_01` to `SYN_OMAR_08` are stored
as approved synthetic history (their ids start with `SYN_`, so the chart labels them
synthetic). The ninth decision is replayed live through the real approval path with a
scripted fake extraction client that answers with the recorded `SYN_OMAR_09` scores. Its
decision date is the date of the run, not 2026-02-26. The T06 values are the same,
because T06 uses the scores and not the dates.

| Step | What is checked | Expected |
|---|---|---|
| Display | Quiz-only profile | Scores shown, confidence empty ("Not enough decisions yet") |
| Four decisions stored | Confidence appears; T06 at the 4-decision checkpoint | T01 0.90, T02 0.84, T03 0.78, T04 0.96, T05 0.89; usable 4 each; tier moderate; no shift flag |
| Retrieval | `find_relevant` on a lodge context | `SYN_OMAR_02` first; only this user's approved decisions |
| Chat | Elicitation asks, then signals ready | Ready after the second user message (fake client script) |
| Advice | Advisor ranks every option once | Cites only trait ids and decision ids that were sent; history level "established" |
| Approval | Consolidate, extract, save, embed | Approved; decision text is the user's own words; no retry flag |
| Update | T06 at the 9-decision checkpoint | T01 0.72 (9), T02 0.75 (9, shift), T03 0.71 (8, shift), T04 0.84 (9), T05 0.85 (9); every tier strong |
| History | Chart data | Observations at the decision date; stored ids start with `SYN_`; the live decision does not |

Tests: `tests/test_reference_scenario_omar.py` (through the services) and
`tests/test_omar_api.py` (through the HTTP API), both with fake clients only. The shared
history and scripted fakes are in `tests/omar_support.py`. One run with the real model
and the real embedding model is done by hand with `scripts/run_omar_real.py`, which writes
`docs/tasks/task-8-finalize/omar_real_run.md` and records the time of the first embedding
call.

Open point: closed. `GET /profile` returns one T06 state per trait (T01 to T05) from the
engine, so the T06 transition above is checked through the API as well as through the
engine: `tests/test_omar_api.py::test_api_t06_follows_the_omar_checkpoints` follows the 4-
and 9-decision checkpoints, and `tests/test_omar_api.py::test_api_profile_carries_one_t06_state_per_trait`
covers a user with no usable history.

## Machine-readable scenario

```json
{
  "user_id": "SYN_OMAR",
  "synthetic": true,
  "decisions": [
    {
      "id": "SYN_OMAR_01",
      "date": "2024-02-11",
      "description": "I took a smaller workshop room after comparing several lease terms.",
      "status": "approved",
      "synthetic": true,
      "traits": {
        "T01": {"score": 0.43, "confidence": 0.82},
        "T02": {"score": 0.34, "confidence": 0.78},
        "T03": {"score": 0.30, "confidence": 0.72},
        "T04": {"score": 0.62, "confidence": 0.81},
        "T05": {"score": 0.40, "confidence": 0.75}
      },
      "situational_factor": null
    },
    {
      "id": "SYN_OMAR_02",
      "date": "2024-04-03",
      "description": "I booked a mountain lodge only after reviewing the cancellation options.",
      "status": "approved",
      "synthetic": true,
      "traits": {
        "T01": {"score": 0.48, "confidence": 0.84},
        "T02": {"score": 0.41, "confidence": 0.80},
        "T03": {"score": 0.40, "confidence": 0.76},
        "T04": {"score": 0.58, "confidence": 0.79},
        "T05": {"score": 0.45, "confidence": 0.78}
      },
      "situational_factor": null
    },
    {
      "id": "SYN_OMAR_03",
      "date": "2024-07-22",
      "description": "I replaced an aging screen with a refurbished unit after testing samples.",
      "status": "approved",
      "synthetic": true,
      "traits": {
        "T01": {"score": 0.52, "confidence": 0.86},
        "T02": {"score": 0.48, "confidence": 0.82},
        "T03": {"score": 0.50, "confidence": 0.80},
        "T04": {"score": 0.60, "confidence": 0.83},
        "T05": {"score": 0.50, "confidence": 0.81}
      },
      "situational_factor": null
    },
    {
      "id": "SYN_OMAR_04",
      "date": "2024-10-14",
      "description": "I delayed a neighborhood planting plot until the annual fee was confirmed.",
      "status": "approved",
      "synthetic": true,
      "traits": {
        "T01": {"score": 0.57, "confidence": 0.88},
        "T02": {"score": 0.55, "confidence": 0.84},
        "T03": {"score": 0.60, "confidence": 0.82},
        "T04": {"score": 0.56, "confidence": 0.85},
        "T05": {"score": 0.55, "confidence": 0.83}
      },
      "situational_factor": null
    },
    {
      "id": "SYN_OMAR_05",
      "date": "2025-01-08",
      "description": "A rail service interruption reshaped my route choice for the regional fair.",
      "status": "approved",
      "synthetic": true,
      "traits": {
        "T01": {"score": 0.16, "confidence": 0.70},
        "T02": {"score": 0.61, "confidence": 0.70},
        "T03": {"score": 0.65, "confidence": 0.70},
        "T04": {"score": 0.55, "confidence": 0.70},
        "T05": {"score": 0.61, "confidence": 0.70}
      },
      "situational_factor": {
        "category": "external_constraint",
        "description": "A temporary rail disruption limited the available routes."
      }
    },
    {
      "id": "SYN_OMAR_06",
      "date": "2025-03-17",
      "description": "I chose a flexible evening course instead of the fixed-term cohort.",
      "status": "approved",
      "synthetic": true,
      "traits": {
        "T01": {"score": 0.19, "confidence": 0.76},
        "T02": {"score": 0.63, "confidence": 0.77},
        "T03": {"score": 0.65, "confidence": 0.78},
        "T04": {"score": 0.49, "confidence": 0.79},
        "T05": {"score": 0.64, "confidence": 0.78}
      },
      "situational_factor": null
    },
    {
      "id": "SYN_OMAR_07",
      "date": "2025-06-02",
      "description": "I scheduled a repair visit after the replacement parts arrived.",
      "status": "approved",
      "synthetic": true,
      "traits": {
        "T01": {"score": 0.24, "confidence": 0.78},
        "T02": {"score": 0.66, "confidence": 0.79},
        "T03": {"score": 0.70, "confidence": 0.80},
        "T04": {"score": 0.46, "confidence": 0.81},
        "T05": {"score": 0.60, "confidence": 0.80}
      },
      "situational_factor": null
    },
    {
      "id": "SYN_OMAR_08",
      "date": "2025-09-11",
      "description": "I shared a workroom to keep the recurring monthly cost manageable.",
      "status": "approved",
      "synthetic": true,
      "traits": {
        "T01": {"score": 0.29, "confidence": 0.80},
        "T02": {"score": 0.69, "confidence": 0.81},
        "T03": {"score": 0.75, "confidence": 0.82},
        "T04": {"score": 0.42, "confidence": 0.83},
        "T05": {"score": 0.57, "confidence": 0.82}
      },
      "situational_factor": null
    },
    {
      "id": "SYN_OMAR_09",
      "date": "2026-02-26",
      "description": "I returned to one project outline after comparing notes from earlier attempts.",
      "status": "approved",
      "synthetic": true,
      "traits": {
        "T01": {"score": 0.34, "confidence": 0.82},
        "T02": {"score": 0.72, "confidence": 0.83},
        "T03": {
          "score": null,
          "confidence": 0.0,
          "null_reason": "The narrative does not provide evidence relevant to T03."
        },
        "T04": {"score": 0.38, "confidence": 0.84},
        "T05": {"score": 0.53, "confidence": 0.84}
      },
      "situational_factor": null
    }
  ],
  "checkpoints": {
    "4": {
      "traits": {
        "T01": {"value": 0.90, "usable_count": 4, "shift_flag": false},
        "T02": {"value": 0.84, "usable_count": 4, "shift_flag": false},
        "T03": {"value": 0.78, "usable_count": 4, "shift_flag": false},
        "T04": {"value": 0.96, "usable_count": 4, "shift_flag": false},
        "T05": {"value": 0.89, "usable_count": 4, "shift_flag": false}
      },
      "excluded_decisions": []
    },
    "9": {
      "traits": {
        "T01": {"value": 0.72, "usable_count": 9, "shift_flag": false},
        "T02": {"value": 0.75, "usable_count": 9, "shift_flag": true},
        "T03": {"value": 0.71, "usable_count": 8, "shift_flag": true},
        "T04": {"value": 0.84, "usable_count": 9, "shift_flag": false},
        "T05": {"value": 0.85, "usable_count": 9, "shift_flag": false}
      },
      "excluded_decisions": [
        {
          "id": "SYN_OMAR_09",
          "traits": ["T03"],
          "reason": "T03 score is null"
        }
      ]
    }
  }
}
```
