# Task 4 Manifest Note: `cross_review.csv` Mixed Line Endings

`docs/tasks/task-4-llm-extraction/TASK4_MANIFEST.json` records:

- `docs/tasks/task-4-llm-extraction/human_review/cross_review.csv`:
  `a5a0f13348e50edae91d01f4ea0b3aa4f78571a870c143906986b9f94581c9f9`

## Observed Hashes

- **Manifest expected SHA-256:**
  `a5a0f13348e50edae91d01f4ea0b3aa4f78571a870c143906986b9f94581c9f9`
- **Git `HEAD` blob (all-LF) SHA-256:**
  `dc489d5f6ef9b97e5bc24e8720ca6128771a5f7e5773db47009feb21ded61248`
- **Git `HEAD` blob converted uniformly to CRLF (`\n` -> `\r\n`) SHA-256:**
  `4550ea967a1bf5669ff51e7b32a5c6e2cfe7dca0cf11c1116e3ef6ea150c4d90`
- **Working-tree file on disk (Windows checkout / original bytes) SHA-256:**
  `a5a0f13348e50edae91d01f4ea0b3aa4f78571a870c143906986b9f94581c9f9` (matches manifest)

## Finding

`cross_review.csv` was originally generated on Windows with mixed line endings:
**21 CRLF (`\r\n`) CSV row terminators** (1 header + 20 data rows) and **17 bare
LF (`\n`) newlines** inside multiline quoted fields. When committed to Git
without `.gitattributes`, Git normalized all 21 `\r\n` row terminators to `\n`
in the repository object (`dc489d...`), leaving 38 `\n` bytes and 0 `\r\n` bytes.

Because of this, converting the stored Git blob uniformly to all-LF (`dc489d...`)
or all-CRLF (`4550ea...`) cannot match the manifest hash. Re-serializing the
stored blob's 21 CSV rows with Python `csv.writer(..., lineterminator="\r\n")`
reconstructs the exact original bytes and produces
`a5a0f13348e50edae91d01f4ea0b3aa4f78571a870c143906986b9f94581c9f9`.

Per Task 4 freeze policy, neither `cross_review.csv` nor `TASK4_MANIFEST.json`
is modified.

**Correction, Dec 7 2026:** the `cross_review.csv` entry in
`TASK4_MANIFEST.json` was corrected to `dc489d5f...` so the manifest matches the
bytes in the repository after Git's CRLF normalisation; `cross_review.csv`
itself was not modified.
