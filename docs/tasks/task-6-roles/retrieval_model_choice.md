# C3 Day 1: embedding model choice

Owner: Mohamed Ali  · Status: **real run executed; see results below.**

## Selected model
<!-- SELECTED_START -->
**sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2**

Reason: Best on every ranking metric (recall@3 1.0, MRR 0.9375, pairwise accuracy 0.9929) and supports Arabic. Its scores run higher, so MIN_SIMILARITY will likely need to be above 0.35; to be set in Day 3 tuning.
<!-- SELECTED_END -->

## What was compared
| | Model | Why |
|---|---|---|
| A | `sentence-transformers/all-MiniLM-L6-v2` | Required baseline. Small and fast, 384 numbers per vector, English only. |
| B | `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` | The build plan's suggested model. Local, no API key, 384 numbers per vector, Arabic and English. Chosen as the second candidate because the test set includes Arabic decisions and one Arabic query, and users may write Arabic. |

Both give 384-number vectors, so neither changes the `decision_embeddings` table.

## How the evaluation works
- Test set: `tests/fixtures/retrieval_labels.json`: 18 decisions (3 in Arabic, 2 with an empty `context_paragraph`), 10 contexts (2 with no relevant decision, 1 in Arabic, 1 English query that should match an Arabic decision, several keyword traps), and hand-written labels with a reason for each. The labels come from reasoning about the content, not from model scores.
- Each decision is turned into one text with `build_embedding_text` (decision text, blank line, context paragraph). The script uses the shared function if it can be imported and otherwise an identical local copy.
- Vectors are normalised, so cosine similarity is a dot product. Every context is scored against every decision and ranked.
- "Partially relevant" decisions are left out of the ranking and counted neither as hits nor as errors. Every other non-relevant decision is a wrong match if returned.
- Metrics: Precision@3, Recall@3, MRR, pairwise ranking accuracy (relevant ranked above wrong), mean score of relevant vs hard-negative vs other wrong decisions, the number of contexts where the lowest relevant score beats the highest wrong score, and the top-1 score on the two no-match contexts. A threshold table (0.20 to 0.70) is saved for information; the real tuning is Day 3.
- Fixed seed 42.

## Results
Real run, seed 42, text builder: local copy (shared function not importable yet).

<!-- RESULTS_START -->
| Metric | all-MiniLM-L6-v2 | paraphrase-multilingual-MiniLM-L12-v2 |
|---|---|---|
| precision@3 | 0.3333 | 0.375 |
| recall@3 | 0.875 | 1.0 |
| MRR | 0.7604 | 0.9375 |
| pairwise_ranking_accuracy | 0.9078 | 0.9929 |
| mean_score_relevant | 0.4274 | 0.5887 |
| mean_score_hard_negative | 0.2234 | 0.324 |
| mean_score_other_wrong | 0.0815 | 0.1483 |
| contexts_where_lowest_relevant_beats_highest_wrong | 5 | 7 |
| contexts_with_relevant | 8 | 8 |
| top-1 score on no-match contexts | Q03=0.201, Q09=0.379 | Q03=0.392, Q09=0.414 |
| wrong matches returned at 0.35 (info only) | 6 | 12 |
| library version (sentence-transformers) | 6.3.0 | 6.3.0 |
<!-- RESULTS_END -->

## Reading the results
- The multilingual model ranks better: recall@3 is 1.0 (every relevant decision was in the top 3), MRR is 0.9375, and a relevant decision was ranked above a wrong one in 99.3% of pairs.
- Precision@3 of 0.375 is the highest possible on this test set, because most contexts have only one relevant decision (maximum = (2/3 + 7 x 1/3) / 8).
- Its scores are higher overall, including on the two no-match contexts (0.392 and 0.414). At 0.35 it returned 12 wrong matches against 6. It ranks better but scores higher, so a higher `MIN_SIMILARITY` is expected; this is untested and is the Day 3 job. The full threshold table is saved in `retrieval_model_comparison_results.json`.
- Per-context results (including the Arabic contexts Q04 and Q05) are in the same JSON file and were not analysed here.

## How to decide (from the build plan)
Keep the model whose matching scores are clearly higher than the non-matching ones, with few false positives on the hard negatives and on the two no-match contexts. If the first model already separates them well, do not spend more time comparing. Arabic and cross-language contexts (Q04, Q05) count, because the app may receive Arabic.

## How to reproduce
```
pip install -r requirements.txt        # numpy and sentence-transformers are pinned by Zeyad in Day 0b
python scripts/compare_embedding_models.py --validate-only
python scripts/compare_embedding_models.py
```
The first run downloads both models (several hundred MB) and loads PyTorch. The script writes `docs/tasks/task-6-roles/retrieval_model_comparison_results.json`.

## Known limits
- 18 decisions and 10 contexts is small (8 contexts have a relevant decision), so a difference such as 5 vs 7 contexts is two contexts. The direction is the same on every ranking metric, but treat the exact numbers with care.
- The test set is generic, not built on the Omar scenario (`omar_reference_scenario.md` was not available when this was prepared). Replace or add decisions from it if you want it closer to the demo.
- Labels were written by one person.
