# C3: retrieval threshold (MIN_SIMILARITY)

Owner: Mohamed Ali · Source: `retrieval_model_comparison_results.json` (seed 42, sentence-transformers 6.3.0)

**Chosen value: `MIN_SIMILARITY = 0.45`**, with `paraphrase-multilingual-MiniLM-L12-v2`.

## Test set and counting
18 decisions and 10 contexts, labels written by hand (`tests/fixtures/retrieval_labels.json`). For every context, every decision is scored by cosine similarity. A decision with a score at or above the threshold counts as returned:
- **correct** if it is labelled relevant for that context (9 in total, over 8 contexts; Q03 and Q09 have none),
- **wrong** if it is neither relevant nor partially relevant (partially relevant decisions are counted as neither),
- no cap on k, so the counts are the most `find_relevant` can return.

## Model comparison
| Metric | all-MiniLM-L6-v2 | paraphrase-multilingual-MiniLM-L12-v2 |
|---|---|---|
| Recall@3 | 0.875 | 1.0 |
| MRR | 0.7604 | 0.9375 |
| Pairwise ranking accuracy | 0.9078 | 0.9929 |
| Mean score: relevant / hard negative / other wrong | 0.427 / 0.223 / 0.082 | 0.589 / 0.324 / 0.148 |
| Contexts where lowest relevant beats highest wrong | 5 of 8 | 7 of 8 |
| Top-1 score on no-match contexts (Q03, Q09) | 0.201, 0.379 | 0.392, 0.414 |

The multilingual model ranks better on every metric above, and the gap is largest on the cross-language case (Q05, an English query whose relevant decision is Arabic: ranked 12th by all-MiniLM-L6-v2, 1st by the multilingual model). Its scores are also higher overall, including on contexts with no match, so it needs a higher threshold than a first guess of 0.35.

## Threshold sweep
Selected model: paraphrase-multilingual-MiniLM-L12-v2. The all-MiniLM-L6-v2 columns are for comparison only.

| Threshold | Correct returned (of 9) | Wrong returned | all-MiniLM correct (of 8) | all-MiniLM wrong |
|---|---|---|---|---|
| 0.20 | 9 | 54 | 8 | 21 |
| 0.25 | 9 | 31 | 8 | 12 |
| 0.30 | 9 | 18 | 8 | 9 |
| 0.35 | 9 | 12 | 8 | 6 |
| 0.40 | 9 | 5 | 4 | 2 |
| **0.45** | **8** | **1** | 4 | 2 |
| 0.50 | 6 | 1 | 3 | 2 |
| 0.55 | 5 | 1 | 2 | 2 |
| 0.60 | 4 | 0 | 2 | 1 |
| 0.65 | 3 | 0 | 1 | 1 |
| 0.70 | 2 | 0 | 0 | 0 |

For all-MiniLM-L6-v2 the lowest threshold with at most one wrong is 0.60, and it returns only 2 correct matches there.

## Why 0.45
The rule: the lowest threshold that gives zero or one wrong match in total. For the selected model that is 0.45 (0.40 still gives 5 wrong). It keeps 8 of the 9 correct matches.
- At 0.35 (the old provisional value) the Advisor would receive 12 wrong matches next to 9 correct ones, so weak matches would be presented as real similarity.
- Going higher costs correct matches fast: 6 at 0.50, 4 at 0.60. Zero wrong needs 0.60, which keeps only 4 of the 9.

What 0.45 gets wrong on this set:
- **One wrong match returned:** Q04 returns D14 (0.585), a labelled hard negative (an English decision about asking for a raise; the Q04 context is an Arabic job-offer question). It stays until 0.60, so a higher threshold would cost 4 more correct matches to remove one.
- **One correct match missed:** Q06 does not return D15 (0.418, lending money to a brother).
- **No-match contexts:** Q03 (top score 0.392) and Q09 (0.414) return nothing at 0.45. Q09 would already return a wrong match at 0.40, and Q03 at 0.35.

## Limits
- 18 decisions, 10 contexts, one labeller: the result can move with one or two pairs. Q02 is returned by only 0.019 (D09 at 0.469).
- Only the 5-point grid was tested. 0.45 is the first grid value that works, not a proven optimum between 0.40 and 0.45.
- The value belongs to this model. If `DM_EMBEDDING_MODEL` is changed, repeat the sweep.
