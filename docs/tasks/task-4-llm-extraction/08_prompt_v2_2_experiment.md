# Extraction prompt v2.2: post-evaluation T04 experiment

**Status:** experimental. The application is not using it.
**Date:** 20–21 December 2026.
**Branch:** `zeyad-t04-extraction-v2-2` (PR #61, unmerged).
**Prompt:** [`extraction_v2.2.md`](../../../prompts/extraction/extraction_v2.2.md), registered as `v2.2`, SHA-256 `743f6de6fcd2ad95055942abea06586d8c70857a4ec2026767a4db8ee4eeba0c`, parent `v2.0`.
**Application default:** unchanged, `v2.0` (`DEFAULT_EXTRACTION_PROMPT` in `src/decision_mirror/app/runtime.py`).

## 1. What changed, and why

In the application's own database T04 (Decisiveness Speed) carried a score in 1 of 6 approved decisions, while T01, T02, T03 and T05 carried one in all 6. The other five T04 rows came back `score: null` with `confidence: 0.0` and a successful extraction status: the model declined to score rather than failing. The v2.0 T04 rule asked for an explicit duration, a deliberation action, or a comparison with the person's usual pace.

v2.2 changes that rule and nothing else. A stated or clearly implied duration, hesitation or deferral in the person's own words, immediacy or impulse in their own words, or a usual-pace comparison all support a score. Unchanged:

- an external deadline is a situational factor, not pace evidence; a deadline-driven choice scores only when the narrative also describes the person's own pace or process, at lower confidence
- the volume of analysis is not a measure of speed
- with no pace or process information the score stays null
- the T04 bands, the other five traits, the evidence tiers, the null rules and the output contract

One T04 example was added to §8 of the prompt. v2.1's factor-causality paragraph is deliberately not carried over.

## 2. Runs

Both prompts ran on the frozen evaluation set `5825600d…` (the same 100 dev and 56 held-out items as the Task 4 evaluation), model `openai/gpt-oss-120b`, temperature 0, reasoning effort medium, 4096 maximum completion tokens. Every item completed on its first attempt; no item was missing from either split.

| Run | Split | Items | Prompt SHA-256 |
|---|---|---:|---|
| `v2.0__openai-gpt-oss-120b__all-dev__5825600d` | dev | 100 | `6f93b33d…` |
| `v2.2__openai-gpt-oss-120b__all-dev__5825600d` | dev | 100 | `743f6de6…` |
| `v2.0__openai-gpt-oss-120b__all-heldout__5825600d` | held-out | 56 | `6f93b33d…` |
| `v2.2__openai-gpt-oss-120b__all-heldout__5825600d` | held-out | 56 | `743f6de6…` |

## 3. Results

| Metric | dev v2.0 | dev v2.2 | held-out v2.0 | held-out v2.2 |
|---|---:|---:|---:|---:|
| Items evaluated | 100 | 100 | 56 | 56 |
| Schema valid | 1.000 | 1.000 | 1.000 | 1.000 |
| Evidence grounding | 1.000 | 1.000 | 1.000 | 1.000 |
| Quiz exact-band (overall) | 0.6712 | 0.6712 | 0.6522 | **0.5918** |
| Quiz MAE (overall) | 0.0727 | 0.0727 | 0.0691 | **0.0839** |
| Target non-null rate | 0.973 | 0.973 | 0.920 | 0.980 |
| Readiness criterion (exact-band) | pass | pass | pass | **fail** |
| T04 exact-band, items with a gold T04 | 7/17 | 8/17 | 3/10 | 3/10 |
| T04 scored items, all item types | 20 | 19 | 9 | 11 |
| T04 scored, organic narratives only | 2/14 | 2/14 | 0/6 | 0/6 |

Where the two versions disagree on a T04 band, the change is small and cuts both ways. Gained: `Q20_B` "I would compare several options carefully" (0.30, the gold value), `Q08_B` "I would hesitate unless the benefit is fairly near" (0.25), `Q24_C` "I would investigate both before choosing" (0.25). Lost: `Q09_B` "I would usually take the quick fix" (0.70 → null) and `Q20_C` "I would check the basics and decide" (0.70 → null). On the held-out split the mean T04 score of the scored items moved from 0.517 to 0.414, with quick readings (≥ 0.6) going from 5 to 4 and deliberate readings (< 0.4) from 4 to 7: the widened rule leans deliberate.

## 4. Side effects outside T04

The edit is confined to the T04 section, but the model's output on other traits moved with it:

- T05 held-out exact-band 0.80 → 0.60 (MAE 0.042 → 0.085); T02 held-out 0.67 → 0.50; T01 held-out 0.67 → 0.60; T03 improved 0.78 → 0.90.
- Off-target extraction rose: 36 → 47 scored non-target trait values on dev (rate 0.096 → 0.125); T04 off-target 0 → 2 on held-out.
- Unsupported inferences rose: 6 → 8 on dev, 1 → 4 on held-out.
- Confidence calibration on held-out weakened: mean confidence on band-wrong items 0.705 → 0.781.

The organic score metrics improved on both splits (dev exact-band 0.467 → 0.643, held-out 0.571 → 0.667), but not through T04: the organic narratives that stayed null describe no pace at all ("I chose option A", "I rejected a startup position because I couldn't risk losing my current income"), and the model's `context_notes` say so.

## 5. Conclusion

v2.2 is not an improvement on the measured evaluation. Dev is unchanged at 67.1% exact-band; held-out drops from 65.2% to 59.2% and its readiness criterion flips from pass to fail; T04 itself moves by one item on dev and not at all on held-out. It is therefore **not the application default** and was not merged. `v2.0` remains the prompt every published number belongs to.

The experiment also does not show that the original problem is fixed: the five null T04 rows came from decision texts that describe a deadline rather than the person's own pace, and both versions exclude a deadline as pace evidence. If T04 must be scored on that kind of text, the alternatives are a narrower rule that still refuses deadline-only narratives (likely the same result), or computing T04 from session timing, which is a documented deviation from the ontology rather than a prompt change.

## 6. Reproducing the runs

```bat
python scripts\run_extraction.py --prompt v2.2 --model openai/gpt-oss-120b --set all --split dev
python scripts\run_extraction.py --prompt v2.2 --model openai/gpt-oss-120b --set all --split heldout
python scripts\evaluate_run.py --run-id v2.2__openai-gpt-oss-120b__all-dev__5825600d
python scripts\evaluate_run.py --run-id v2.2__openai-gpt-oss-120b__all-heldout__5825600d
python scripts\compare_runs.py v2.0__openai-gpt-oss-120b__all-dev__5825600d v2.2__openai-gpt-oss-120b__all-dev__5825600d
```

The first two commands need a configured provider key in `.env`; the evaluator and the comparison are offline. `run-eval.bat` at the repository root runs the same sequence in a clean clone under `%TEMP%` and zips the results.
