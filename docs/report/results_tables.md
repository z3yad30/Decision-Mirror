# Decision Mirror: Results tables

**Owner:** Abdelhakam (F5) · **Date:** 12 Dec 2026 · **Status:** DRAFT for team-lead review

Every number below is copied from a source file in the repository or from a run described in section 1. Nothing is estimated. Where a number is missing, the cell says so.

---

## 1. Automated test run

| Field | Value |
|---|---|
| Repository / commit | `z3yad30/Decision-Mirror`, `main`, `7664fd2` (12 Dec 2026, 17:29 +02:00; includes the C7 `cli_demo.py` PR #42) |
| Environment | Python 3.12.3; pinned `groq`, `httpx`, `jsonschema`, `fastapi`, `argon2-cffi`, `numpy`, `pydantic`, `python-dotenv`, `pytest` |
| Not installed | `sentence-transformers` (so the real-model embedding test is skipped) |
| Tests collected | 866 |
| Passed / skipped / failed | **864 / 2 / 0** |
| Duration | about 33 s |
| Real API calls | none (all tests use fake clients) |

The first run of the day (commit `3e58d33`: 854 passed, 2 skipped, 0 failed) was replaced by this run after `scripts/cli_demo.py` and `tests/test_cli_demo.py` (10 tests) were merged. The 2 skips are unchanged: the real embedding model test (`test_sentence_transformer_embedder.py:235`) and `test_storage_contract.py:409`.

One test, `test_day0_contracts.py::test_exported_openapi_matches_a_fresh_export`, failed in an earlier run with a newer, unpinned FastAPI and passes with the pinned version.

## 2. Task 4: extraction (model `openai/gpt-oss-120b`, prompt v2.0, contract v1.0)

Source: `docs/tasks/task-4-llm-extraction/06_evaluation_report.md`. Run IDs: `v2.0__openai-gpt-oss-120b__all-dev__5825600d` (dev, 2026-10-26) and `v2.0__openai-gpt-oss-120b__all-heldout__5825600d` (held-out, 2026-10-28). Temperature 0.0. One logical run per split. Evaluation set: 156 items (125 quiz gold, 20 organic, 11 self-authored edge cases), 100 dev and 56 held-out evaluated. Intervals are 95% percentile bootstrap (2,000 replicates, seed 42).

### 2.1 Quiz target traits, overall

| Metric | Dev (paired 73 of 75) | Held-out (paired 46 of 50) |
|---|---|---|
| Target non-null rate | 97.3% | 92.0% |
| MAE [95% CI] | 0.073 [0.053, 0.094] | 0.069 [0.044, 0.094] |
| Exact band accuracy [95% CI] | 67.1% [56.2%, 78.1%] | 65.2% [52.2%, 78.3%] |
| Within one band | 100.0% | 100.0% |
| Quadratic weighted kappa | 0.906 | 0.898 |
| Spearman rho [95% CI] | 0.918 [0.873, 0.947] | 0.927 [0.861, 0.964] |
| Direction accuracy | 100.0% | 100.0% |
| Polarity inversions | 0 | 0 |

### 2.2 Quiz target traits, per trait (exact band accuracy, held-out)

| Trait | Held-out paired / target N | Exact band [95% CI] | MAE [95% CI] |
|---|---|---|---|
| T01 | 9 / 10 | 66.7% [33.3%, 100.0%] | 0.063 [0.011, 0.118] |
| T02 | 9 / 10 | 66.7% [33.3%, 100.0%] | 0.063 [0.007, 0.122] |
| T03 | 9 / 10 | 77.8% [44.4%, 100.0%] | 0.052 [0.004, 0.113] |
| T04 | 9 / 10 | 33.3% [11.1%, 66.7%] | 0.128 [0.061, 0.178] |
| T05 | 10 / 10 | 80.0% [50.0%, 100.0%] | 0.042 [0.005, 0.086] |

Each per-trait held-out cell rests on 9 or 10 items, so the intervals are wide. T04 is the weakest trait on exact band.

### 2.3 Organic narratives

| Metric | Dev | Held-out |
|---|---|---|
| Paired numeric scores | 15 | 7 |
| MAE [95% CI] | 0.105 [0.053, 0.170] | 0.079 [0.036, 0.121] |
| Exact band accuracy [95% CI] | 46.7% [20.0%, 73.3%] | 57.1% [14.3%, 85.7%] |
| Missed-signal rate | 11.8% | 0.0% |
| Unsupported-inference rate | 15.4% | 7.1% |
| Situational-factor precision | 60.0% (TP 3, FP 2) | 50.0% (TP 1, FP 1) |
| Situational-factor recall | 100.0% (TP 3, FN 0) | 100.0% (TP 1, FN 0) |

**Limit:** the held-out organic set has 6 records. These values are not statistically meaningful and must not be read as stable rates. The source report says the same.

### 2.4 Pre-registered criteria (13)

**Order of events (one account, used in every file of this report):** the 13 thresholds were written down in `04_evaluation_method.md` before the runs, marked *proposed, pending team lead approval*, with the rule not to change them after seeing results. The runs were on 2026-10-26 (dev) and 2026-10-28 (held-out). The team lead then approved those thresholds on **2026-12-09**, after the runs, and signed the approval line in §11 of the evaluation report. The approval therefore confirms thresholds that were already written; it was not given before the runs, and the report does not say it was. `not_applicable` is not counted as a pass.

| Criterion | Threshold | Dev | Held-out | Result |
|---|---|---|---|---|
| Strict schema-valid rate | ≥ 95.0% | 100.0% | 100.0% | pass / pass |
| Schema-valid or recovered diagnostic rate | ≥ 99.0% | 100.0% | 100.0% | pass / pass |
| Quiz target non-null rate | ≥ 90.0% | 97.3% | 92.0% | pass / pass |
| Quiz exact-band accuracy | ≥ 60.0% | 67.1% | 65.2% | pass / pass |
| Quiz within-one-band rate | ≥ 90.0% | 100.0% | 100.0% | pass / pass |
| Quiz MAE | ≤ 0.150 | 0.073 | 0.069 | pass / pass |
| Quiz direction accuracy | ≥ 90.0% | 100.0% | 100.0% | pass / pass |
| Quiz Spearman rho | ≥ 0.800 | 0.918 | 0.927 | pass / pass |
| Quiz polarity-inversion rate | ≤ 2.0% | 0.0% | 0.0% | pass / pass |
| Evidence grounding | ≥ 98.0% | 100.0% | 100.0% | pass / pass |
| T06 violations | = 0 | 0 | 0 | pass / pass |
| Edge-case pass rate | ≥ 80.0% | 83.0% (39 of 47) | n/a | pass / not applicable |
| Organic situational-factor recall | ≥ 80.0% | 100.0% | 100.0% | pass / pass |

The "schema-valid or recovered" row is a diagnostic: it counts each strict-valid response plus each response flagged `recovered`, and a recovered response is never used. Because strict validity is already 100.0%, the two rows are equal here.

### 2.5 What these results do and do not show

- **The evidence-grounding figure (100%) was reached after a normalizer change made after dev results were observed.** The source report discloses this and records a regression test. Say so in the report.
- Quiz items are easier than real narratives. These numbers overstate real-world accuracy.
- One model, one provider, one run per split.
- **Approval date.** The evaluation report on `main` (§7 and §11) records the team lead's approval as 2026-12-09, signed by Zeyad Refaey. That is the date this report uses. `CLOSEOUT_NOTE.md` (dated 2026-12-04) and `TASK4_MANIFEST_NOTE.md` describe an earlier sign-off edit, dated 2026-12-04 and "delegated to the coding agent"; that wording is not in the report on `main` and this report does not use it. Both notes are stale and belong to F2 (Zeyad) to correct.
- The 90.0% human agreement (18 of 20 items, Mohamed Ali and Shams) cannot be quoted as independent inter-rater reliability: Shams's decisions equal the AI suggestion on 20 of 20 rows, and Mohamed Ali's review was not blind (`wp5_human_review_summary.md`).

## 3. Retrieval (C3)

Sources: `docs/tasks/task-6-roles/retrieval_model_choice.md`, `retrieval_threshold.md`. Test set: 18 hand-labelled decisions (3 Arabic) and 10 contexts, one labeller, seed 42, sentence-transformers 6.3.0. 9 relevant (decision, context) pairs over 8 contexts; Q03 and Q09 have none.

### 3.1 Model comparison

| Metric | `all-MiniLM-L6-v2` | `paraphrase-multilingual-MiniLM-L12-v2` (chosen) |
|---|---|---|
| Recall@3 | 0.875 | 1.0 |
| MRR | 0.7604 | 0.9375 |
| Pairwise ranking accuracy | 0.9078 | 0.9929 |
| Contexts where lowest relevant beats highest wrong | 5 of 8 | 7 of 8 |
| Top-1 score on no-match contexts (Q03, Q09) | 0.201, 0.379 | 0.392, 0.414 |

### 3.2 Threshold sweep, chosen model

| Threshold | Correct returned (of 9) | Wrong returned |
|---|---|---|
| 0.20 | 9 | 54 |
| 0.30 | 9 | 18 |
| 0.35 | 9 | 12 |
| 0.40 | 9 | 5 |
| **0.45 (chosen)** | **8** | **1** |
| 0.50 | 6 | 1 |
| 0.60 | 4 | 0 |
| 0.70 | 2 | 0 |

`MIN_SIMILARITY = 0.45`, the lowest value with at most one wrong match. **Limits:** 18 decisions and 10 contexts; one labeller; the result can move with one or two pairs (Q02 passes by only 0.019); only a 0.05 grid was tested; the threshold belongs to this model. The real-model pytest test was skipped in the section 1 run, so these numbers come from the comparison script, not from pytest.

## 4. Latency (D5, NFR-08)

Source: `docs/design/latency_table.md`, measured 2026-12-12 01:25 UTC with `openai/gpt-oss-120b`, 5 runs per role, Python 3.12.0rc1, retry policy up to 4 attempts. Milliseconds, one full role call including any retry, one machine, one network. The script writes its own sample decision, so no real person's text was sent.

| Role | Ok / failed | min | p50 | p95 | max | mean | Retries |
|---|---|---|---|---|---|---|---|
| `elicitation.next_turn` | 5 / 0 | 3,848.5 | 5,802.9 | 6,960.1 | 6,960.1 | 5,623.8 | 0 |
| `elicitation.consolidate` | 5 / 0 | 4,616.5 | 4,713.2 | 7,186.4 | 7,186.4 | 5,326.1 | 0 |
| `advisor.advise` | 5 / 0 | 8,984.0 | 18,736.8 | 26,159.4 | 26,159.4 | 16,702.0 | 0 |
| `extraction.decision` | 5 / 0 | 2,624.5 | 29,269.7 | 33,718.5 | 33,718.5 | 19,694.9 | 0 |
| Describer | not measured | | | | | | |

**Reading it honestly**

- With 5 runs, p95 equals the maximum. It is not a tail estimate.
- Against the proposed 30 s target in NFR-08: advisor p95 is 26.2 s (under), extraction p50 is 29.3 s (just under) and extraction p95 is 33.7 s (over). The target is **not clearly met** for extraction.
- Extraction ranges from 2.6 s to 33.7 s across five calls. That spread is large and unexplained in the source file.
- A user's "advice" step and the approval step each wait on these calls one after another, so the wait a person feels can be longer than any single row.
- The Describer is missing from the table. It is not measured.
- No real rate limit occurred (0 retries, "Simulated rate limit: no"), so backoff under a real 429 is tested only with simulated limits (`test_rate_limit_data_loss.py`, `test_retry_backoff.py`).

## 5. Not available yet (cells to fill later, never to estimate)

| Result | Needed from | Status |
|---|---|---|
| Elicitation, Advisor, Describer human ratings | F3 (Ahmed, Abdelhakam) | Not done. Report as preliminary. |
| Team trial ratings and bug list | F4 (Esawy, Shams, Roney) | Not done. Report as preliminary. |
| Omar scenario through services and API | F1 (Ahmed) | `test_reference_scenario_omar.py` and `test_omar_api.py` not on `main` at `7664fd2`. `tests/test_cli_demo.py` (10 tests) passes but is not the Omar API test. |
| Gate 2 and Gate 3 test results | Zeyad | `test_gate2_roles_pipeline.py` and `test_gate3_api_journey.py` not on `main` at `7664fd2`. |
| Real-model retrieval test inside pytest | Mohamed Ali or Zeyad (machine with the model) | Skipped in the section 1 run. |
