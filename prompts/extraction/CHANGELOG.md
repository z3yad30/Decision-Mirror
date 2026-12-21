# Extraction prompt changelog

- **v1.0 — legacy:** Initial extraction prompt. Archived for provenance; it is
  not used for official evaluation.
- **v1.1 — legacy:** Tightened evidence, confidence, status, and null handling
  after review. Archived because it was only a partial summary.
- **v1.2 — legacy:** Expanded the contract and added a calibration exception.
  Archived because the source export is incomplete and block-reversed, and
  contained a gold-specific rule.
- **v1.3 — legacy:** Consolidated a stricter extraction prompt. Archived after
  review identified the gold-specific rule, missing quiz handling, field drift,
  and evidence gates that contradicted the ontology.
- **v2.0 — frozen:** Rebuilt as a system prompt aligned with the ontology and
  Task 4 contracts. Adds injection resistance, four-way context handling,
  distinct quiz guidance, evidence-tier confidence, null rules, exact output
  shape, self-authored illustrations, a registry, and leakage tests.
- **v2.1 — draft:** **Failure category:** `context_confusion` →
  **Evidence:** 5 unique dev items, 5/14 organic items →
  **Change:** require evidence for a factor's causal role and clarify that a
  circumstance or constraint alone is not trait evidence →
  **Expected effect:** reduce unsupported family/social/financial factor tags
  and trait scores derived from constraints while preserving evidence-based
  preference scores. **Decision:** not selected; the dev run scored 66.7%
  organic situational-factor recall against the proposed 80.0% minimum. The
  missed eligible factor was ORG11; ORG05 was also missed but is
  `ambiguous_gold` and excluded from headline recall. Keep v2.1 as a draft;
  v2.0 remains the frozen prompt.
- **v2.1 title discrepancy:** the first heading inside
  `extraction_v2.1.md` still says “System Prompt v2.0”. The filename and
  registry entry identify the prompt as v2.1. The prompt file is intentionally
  unchanged because its byte-level hash is recorded in the registry and the
  v2.1 dev run manifest.

- **v2.2 — frozen (post-evaluation revision):** **Failure category:**
  `trait_null_bias` on T04 → **Evidence:** the team lead's own database (7
  sessions, 6 approved decisions). T04 (Decisiveness Speed) carried a score in
  1 of the 6 decisions, while T01, T02, T03 and T05 carried one in all 6. The
  other five T04 rows came back `score: null`, `confidence: 0.0` with
  `extraction_status: success`, so nothing crashed and the schema stayed
  valid: the model declined to score. With the aggregation's four-decision
  minimum the trait stayed hidden → **Change:** the T04 minimum-evidence rule
  now accepts the person's own description of the deciding process: a stated
  or clearly implied duration, hesitation or deferral ("I kept going back and
  forth", "I put it off for a while"), immediacy or impulse ("I did not think
  twice"), or a comparison with their usual pace. An explicit duration and a
  usual-pace comparison are no longer the only accepted evidence →
  **Unchanged guards:** an external deadline is a situational factor, not pace
  evidence, and a deadline-imposed choice scores only when the narrative also
  describes the person's own pace or process, at lower confidence; the volume
  of analysis is not a measure of speed; with no pace or process information
  the score stays null; the T04 bands, the other five traits, the evidence
  tiers, the null rules and the output contract are identical to v2.0 →
  **Expected effect:** T04 becomes scoreable on decision logs that describe
  the deciding process without naming a duration, without loosening the other
  five traits. **Decision:** kept as an experimental version, **not the
  application default**; the application keeps extracting with v2.0. It is
  frozen so the recorded runs stay reproducible; frozen means hash-locked,
  not validated.
- **v2.2 evaluation (2026-12-21), not adopted.** Two local runs on the frozen
  evaluation set (100 dev, 56 held-out, prompt SHA-256 `743f6de6…`) gave:
  schema validity 100% and evidence grounding 100% on both splits, dev
  exact-band unchanged at 67.1% (MAE 0.0727), held-out exact-band **65.2% →
  59.2%** (MAE 0.0691 → 0.0839, readiness criterion pass → fail). T04 itself
  barely moved: 7/17 → 8/17 dev and 3/10 → 3/10 held-out band hits, 20 → 19 dev
  and 9 → 11 held-out scored items, with the new scores leaning deliberate.
  The published Task 4 numbers (schema compliance 100%, quiz exact-band 67.1%
  dev / 65.2% held-out, evidence grounding 100%) remain v2.0's. The full table
  and the side effects outside T04 are in
  [`08_prompt_v2_2_experiment.md`](../../docs/tasks/task-4-llm-extraction/08_prompt_v2_2_experiment.md).
- **v2.2 base:** v2.0 plus the T04 change only. v2.1's factor-causality
  paragraph is deliberately not carried over: v2.1 was rejected for missing
  the dev organic factor-recall threshold, and building on it would import
  that regression into the default prompt. The file's first heading says
  “System Prompt v2.2”, so the v2.1 title discrepancy is not repeated.
