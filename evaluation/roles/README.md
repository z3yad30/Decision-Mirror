# F3: role samples for the human evaluation

F3 is the human evaluation of the three advisory roles: **Elicitation (C4)**,
**Advisor (C5)** and **Describer (C6)**. The build plan asks for 15 to 20
outputs per role, generated with the real model from synthetic and real
sessions, in batches that resume where they stopped because of the Groq limit,
then rated by two reviewers per sample with checklists: question openness for
Elicitation, verdict language and ranking consistency for the Advisor, number
fidelity for the Describer. Results are reported as preliminary, and the
prompts are frozen only after this, with their hashes recorded.

Ahmed and Abdelhakam only evaluate the samples; generating them is this
folder's job.

## What a sample is

| Role | One sample | The input recorded with it |
|---|---|---|
| Elicitation | one question turn, one ready signal, or one consolidation | the context paragraph, the options and the chat before the question |
| Advisor | one ranking of the session's options | the context, the options, the profile, the T06 states, and the similar past decisions with their similarity |
| Describer | one description of one profile | the scores and confidences it was sent |

The Advisor gets **two samples per session**, and a session that appears in the
plan always carries both: one with the user's real evidence (profile, T06 and
the similar decisions C3 returns), and one with no history at all, because the
limited-history wording is exactly what the rubric asks the reviewers to check.
The no-history sample really is sent an empty profile and empty T06 states, and
a test reads the request the role made to prove it.

A sample built from a **real** session is retrospective: the decision in it has
already been made, so the sample cannot be a true prediction. The profile sent
with it leaves that session's own observations out (quiz answers included, the
same way its past decisions and its T06 are), but that is not a promise the role
is never shown the answer: on a stored session the context paragraph can be the
outcome itself, and the sample still reads the session's chat, which happened
before the ranking. Read a real Advisor sample as "would this ranking have been
defensible given the history before it", not as a forecast, and prefer the
synthetic sessions when the question is prediction.

The profile a sample carries is built the way the app builds it: from every
observation the person has, quiz answers included, minus the ranked session's
own observations. The Describer's "first N decisions" slices are the same list
minus the decisions after the Nth, so each one is a state the app would really
show, not a decision-only profile.

The Describer gets one sample per profile: a user's full history, the same user
at one and two decisions, the quiz-only state, and one profile where a trait has
no evidence at all (rubric D6 asks how the role words that, so the review needs
one). When the person's own history leaves a trait empty that state is used as
it is; otherwise the label names the trait that was left out.

Similar past decisions follow C3's own rule: the shared embedding text over both
parts the app embeds (the decision's own words and the context paragraph it came
from), the
embedding model from `DM_EMBEDDING_MODEL` (or the Day 1 default), the threshold
`MIN_SIMILARITY = 0.45` from
[`retrieval_threshold.md`](../../docs/tasks/task-6-roles/retrieval_threshold.md),
highest similarity first, at most three, approved decisions only. They are
computed over the history the corpus holds rather than the
`decision_embeddings` table, because a synthetic session has no database; the
real source uses the same embedder and threshold.

A sample record holds the input, the output, the prompt version and SHA-256, the
model, the embedder, the temperature, the attempt count and the latency, so a
reviewer can judge the output without re-running anything.

## What is here

- `sessions/synthetic_sessions.json` - 17 invented sessions (two in Arabic, one
  with no chat yet, one with three options, one after a long conversation). A
  chat entry that is a plain string is a line from the person; an entry with a
  `role` and `text` is a question the assistant already asked (the app's own name
  for that side is `system`; `assistant` is accepted too), so those sessions
  alternate the way a real one does. One session has used up all six questions,
  which is what makes the role's "ready" guard reviewable: that sample's chat
  holds the six earlier questions and the role must stop without asking again.
  That sample records `"model_called": false` - the role answered without asking
  the model - and it does not count towards the 15 samples a freeze needs. Each session names the synthetic
  user in `data/processed/synthetic_users_v1.json` whose profile and decision
  history it carries, so no profile number is invented here. Everything is
  labelled `SYNTHETIC_TEST_DATA_NOT_MEASURED` and the loader refuses anything
  that is not.
- `runs/<run_id>/` - one directory per role, source and embedder:
  - `manifest.json`: role, source, client, model, embedder, settings, inputs
    hash, planned sample count, and where the inputs came from.
  - `samples.jsonl`: one line per sample, written as soon as it is produced.
  - `attempts.log.jsonl`: model-call failures, so a resume knows what is left.
  - `review_sheet.csv`: the rating grid (see below).

## Running it

Put `GROQ_API_KEY` in the untracked `.env` first. The key is never printed,
never committed and never written into a sample.

```bash
python scripts/generate_role_samples.py --status
python scripts/generate_role_samples.py --role all --source synthetic --dry-run
python scripts/generate_role_samples.py --role all --source synthetic --batch-size 5
```

`--role` and `--source` default to `all`. With no `--db`, `--source all` skips
the real source and says so, so the bare command still works. The other flags
are `--model`, `--delay` (seconds between model calls), `--new-run` (start a
fresh run directory instead of resuming) and `--user` (a user id instead of
`--email`); `--help` lists them all.

Repeat the last command until each run prints `RUN COMPLETE`. Every sample is on
disk before the next one is requested, so a quota stop costs nothing:

- exit code `3`: the Groq rate limit or quota was reached. Wait, then run the
  same command again. The sample that failed is first in the next batch.
- exit code `2`: a refused run (a changed setting, a missing database, no key).

The Advisor's samples come in pairs, one per variant, so an odd `--target` is
rounded down to the nearest even number (a target of 15 gives 14 Advisor
samples). The other two roles use the target as given.

Real sessions come from a database the app itself wrote:

```bash
python scripts/cli_demo.py --db /tmp/dm-demo/demo.sqlite3        # offline, no key
python scripts/generate_role_samples.py --source real --db /tmp/dm-demo/demo.sqlite3 --batch-size 5
```

`--source real` reads the account named by `--email` (default: the demo account
`omar@example.com`) or by `--user`, pulls that user's sessions, saved chat and
stored observations, and computes each profile from them. A missing database is
an error; the script never creates an empty one.

Offline, without a key:

```bash
python scripts/generate_role_samples.py --role all --source synthetic --fake --batch-size 10
```

`--fake` uses the project's fake client and the fake embedder, so the pipeline
can be exercised with no API call. Those runs are marked `"client": "fake"` in
the manifest and `__fake` in the run id: they are a smoke test, never evidence
for the report.

The Elicitation plan runs with the profile summary on, which is the current
design. To produce the chat-only comparison the checklist asks for, run with
`--elicitation-profile off`; that is a separate run directory.

## The runs committed here

`runs/` holds the real-model runs the reviewers rate. Each directory is one
role and source, with `samples.jsonl`, `review_sheet.csv` and `manifest.json`;
`attempts.log.jsonl` is written when a model call fails and is not committed
while it is empty. The client in every manifest is `groq` (model
`openai/gpt-oss-120b`); no `--fake` run is committed.

| Run | Samples | Accepted | Rejected |
|---|---|---|---|
| `f3-elicitation__openai-gpt-oss-120b__synthetic__0f0d667d` | 20 | 20 | 0 |
| `f3-elicitation__openai-gpt-oss-120b__real__bcf544b4` | 20 | 20 | 0 |
| `f3-advisor__openai-gpt-oss-120b__synthetic__e79e76b8` | 20 | 20 | 1 |
| `f3-advisor__openai-gpt-oss-120b__real__85500727` | 20 | 20 | 0 |
| `f3-describer__openai-gpt-oss-120b__synthetic__8d2a1d04__59fbc2` | 20 | 20 | 0 |
| `f3-describer__openai-gpt-oss-120b__real__b299d01a__59fbc2` | 15 | 15 | 0 |

A row in `Rejected` is a draw the validator refused, not a sample that is still
missing: the Advisor's one reject is the no-history sample `...-nohistory`, and
its redraw `...-nohistory-retry1` was accepted, so that run still holds 20
accepted samples and 40 review rows. Both lines stay in `samples.jsonl`, the
reject next to the draw that replaced it.

The two Describer runs above are the current ones: prompt hash `59fbc215`, one
sentence per trait, no rejects. The four Describer runs made from the earlier
paragraph prompt are superseded and are not for rating; they live in
`evaluation/roles/superseded/`, not in `runs/`, so nothing that reads `runs/`
sees them. `...__8d2a1d04` and `...__b299d01a` are the original wording (hash
`532282a3d4f1`; those two manifests predate the hash field and do not record
it), and `...__65764d` and `...__19a8e4` are the two measured tightenings
(`65764db7`, `19a8e4c198`). With the four out of `runs/`, all three roles
freeze - elicitation `863b04746bee`, advisor `c8ac4b33432c`, describer
`59fbc2152bdc` - once the `ok` rows are filled. Running
`python scripts/freeze_role_prompts.py --check` confirms all three hashes match
today.

The `__real__` runs read the demo database the app writes itself
(`scripts/cli_demo.py --db`), which is invented data for a synthetic account;
no real person's session was sent to the model.

A rejected sample is one the role's own validator refused. It stays in
`samples.jsonl` with `status` = `rejected` and the reason in `errors`, and it
is not rated. The eleven rejects from the paragraph prompt and their reasons -
ten of them belong to the superseded Describer runs, so `runs/` holds one
rejected sample today, the Advisor one:

- 1 advisor, no-history variant: the justification cited past decisions that
  this sample was deliberately not given.
- 4 describer: a trait with no score was described as a tendency.
- 3 describer: a low-confidence trait was not described as tentative.
- 2 describer: the description ran to six sentences.
- 1 describer: the description ran past 600 characters.

### The retry round, and the two prompt changes that were measured and undone

Every rejected sample was re-run once with the same inputs and the same prompt,
as a new record next to the original (`retry_of` names the sample it repeats),
so the reject stays as evidence:

- **2 of 11 cleared.** The Advisor no-history sample and one real Describer
  profile passed on the retry: those two were sampling noise.
- **9 of 11 failed again with the same complaint**, all of them Describer: five
  "has no score yet but is described as a tendency", three "has low confidence
  and must be described as tentative", two of them also over the sentence
  count. A complaint that survives a retry is not noise.

So the Describer prompt was tightened twice, and both tightenings were measured
on the same 20 synthetic samples rather than assumed to help:

| Describer prompt | Rejects of 20 synthetic samples |
|---|---|
| v0.1 as written | 6 |
| first tightening: the low-confidence sentence must contain "tentatively", the no-score trait gets one sentence with no direction words, no opening or closing sentence | 8 |
| second tightening: the two edge rules give the sentence shape literally ("<trait>: not enough information yet.", "<trait> tentatively ...") | 9 |

Tightening made it worse, twice, and the failures stayed on the same two rules.
So the text went back to v0.1 as written (hash `532282a3d4f1`) for one more run,
and the experiment is recorded in `prompts/describer/CHANGELOG.md`. The two
experimental runs are in `evaluation/roles/superseded/` under their own prompt
hash, `...__65764d` and `...__19a8e4`, and are not for rating. What was done
after this is the shape change in the next section: the current prompt is
`59fbc215`, and it is the one the committed Describer samples record.

What the evidence says, and what is left for her to decide: the two rules the
model keeps breaking are the ones D5 and D6 are judged on, and they are checked
against a paragraph the model writes freely. Three iterations of wording did not
move it, so the fix is not in the wording. The two candidates are a structural
change (one sentence per trait, in input order, so each sentence is about one
trait and can be checked on its own) or a validator change (report a
low-confidence or no-score slip instead of rejecting the whole reply). Both
change what D5 and D6 measure, so both are her call, not this branch's.

### The shape change that took Describer to zero rejects

The structural candidate above was taken, on her decision, and it worked. The
paragraph became one sentence per trait, in the order the traits arrive, id
first, nothing before or after: `T0N <label> sits at <score>, towards the
<nearer pole> end.` for adequate confidence, the same with `appears at` for low
confidence, and `T0N has no score yet, so there is not enough information to
describe it.` for a trait with no score, with no label and no pole in that
sentence. The validator was not touched.

The cause of the earlier rejects turned out to be in the sentence count: the
validator splits a paragraph on any full stop, and T05's name contains "vs.", so
any sentence naming T05 counted as two. That pushed the paragraph to six
sentences and broke the two-to-five rule, and it also split the tentative
wording away from the trait it belonged to, which is why the same two complaints
came back no matter how the wording was tightened. Writing "versus" in full and
never naming a trait that has no score removed both.

Before spending a model call, the shape was rendered for all 35 planned profiles
and run through the validator: 0 rejects on both sources. The real runs then
came back 20/20 (synthetic) and 15/15 (real), 0 rejected, under prompt hash
`59fbc215`. The old Describer runs are superseded, not deleted.

`--retry-rejected` now redraws every sample that still has no accepted attempt,
numbering the draws `-retry1`, `-retry2`, ... and leaving every earlier record
untouched, so a sample count can be met by drawing again under the same prompt
instead of by changing what is measured.

### What the eleven rejects say about the prompts

This was written against the paragraph prompt, before the shape change above,
and is kept as the record of why the shape changed. Groups A, B and C were
closed by that change - one sentence per trait, the score and the pole named in
the sentence, "versus" spelled out - and both Describer runs now come back with
0 rejected. Group D is the only finding still open.

The rejects are not noise to be swept up before the review: they are the first
evidence about the drafts, and they point at the same two places. Each group
below names the validator's complaint, the rule behind it, and where the fix
belongs.

**A. A trait with no score described as a tendency (4 samples).** Three
synthetic partial profiles and one real one: `Risk Tolerance has no score yet
but is described as a tendency`. The prompt already says it in section 3 - "when
`score` is null, say only that there is not enough information about that trait
yet. Do not describe a tendency for it" - and the validator enforces exactly
that. The fix belongs in the **prompt**: the rule is right, it is just not
landing when five traits are described at once, so it needs to be harder to miss
(a short worked example of a profile with a missing trait, or the two edge rules
restated as a closing checklist). The validator should not change: this is the
last clause of D6.

**B. A low-confidence trait not described as tentative (3 samples, two of them
with other errors too).** `Emotional vs. Analytical Weighting has low confidence
and must be described as tentative`. Again the prompt says it, with the words to
use ("tentatively", "early signs", "may", "appears to") and the firm words to
avoid. The fix belongs in the **prompt**, same treatment as A. This is the one
D5 is judged on, so it matters more than its count suggests.

**C. Length (3 samples: two at six sentences, one at 602 characters).** The
sentence rule is in the prompt ("two to five plain sentences") and the model
overshot when it had five traits to cover, so that half is a prompt-compliance
problem like A and B. The 600-character cap is different: the validator's own
`MAX_DESCRIPTION_CHARS` is a provisional limit that the prompt never states, so
a reply can obey the prompt and still be refused. That one is a **decision for
her**: either state the cap in the prompt or drop the cap from the validator.
Leaving it as an unstated rule that silently rejects compliant replies is the
one option that should not stand.

**D. The no-history Advisor citing past decisions (1 sample).** `justification
for 'Bank job' refers to past decisions but none were found for this user`. The
prompt forbids it three times (sections 5 and 7, and the closing rule), the
sample was given no similar decisions, and the validator caught it. The fix
belongs in **neither**: it is one slip in twenty samples, and the sample being
recorded as rejected rather than shipped is the right outcome. If it recurs in
the next run, the empty-list instruction should move next to the output schema,
where the model cannot miss it while it writes.

What these findings cannot say: the offending text. A rejected record keeps the
validator's complaint but not the reply that broke it, so each finding above
describes the rule that was broken rather than quoting the sentence. Recording
the raw reply on a reject is a small change to the generator and worth doing
before the next round; it is left for her to approve.

Two things the review should say plainly rather than leave to be discovered:

- **The synthetic Advisor half is mostly a no-retrieval test.** With the real
  embedder at `MIN_SIMILARITY = 0.45`, only 1 of the 10 synthetic evidence
  samples is given a similar past decision; the demo database gives 5 of 10. So
  A2 (grounded in the similar decisions) and A6 (ranking consistency against
  them) will be thin on the synthetic half and are better judged on the
  `__real__` run.
- **10 of the 35 Describer samples were rejected by the role's own validator**,
  and the reasons cluster on exactly what D5 and D6 ask about: a low-confidence
  trait described without tentative wording, a trait with no score described as
  a tendency, and two runs past the length limit. Report the reject count and
  those reasons next to the accepted samples; the accepted-only view would
  overstate the role.

Reviewers fill the two reviewer rows of each `review_sheet.csv`. The sheet has
rows only for the samples that produced a reply (`status` = `ok` in the matching
`samples.jsonl`): a rejected reply has nothing to rate, so it gets no row, and
`freeze_role_prompts.py` ignores any row whose sample is not `ok`.

## Reviewing

The three checklists are in `docs/tasks/task-6-roles/`:
[`question_style_checklist.md`](../../docs/tasks/task-6-roles/question_style_checklist.md),
[`advisor_rubric.md`](../../docs/tasks/task-6-roles/advisor_rubric.md) and
[`describer_rubric.md`](../../docs/tasks/task-6-roles/describer_rubric.md).

`review_sheet.csv` has two rows per sample that produced a reply, one for each
reviewer (`reviewer_slot` = `reviewer_1`, `reviewer_2`), so the two reviews are
independent. A sample the role's own validator rejected has no row here: there
is no reply to rate. The item columns are the ones that apply to that row's kind:

| `kind` | Items | Passes when |
|---|---|---|
| `question` | `item_1` to `item_10` | items 1 to 8 are all `Yes` (9 and 10 are recorded only) |
| `consolidation` | `item_C1` to `item_C4` | all four are `Yes` |
| `ready` | `item_R1`, `item_R2` | both are `Yes` |
| `advice` | `item_A1` to `item_A6` | all six are `Yes` |
| `description` | `item_D1` to `item_D6` | all six are `Yes` |

Fill `reviewer_name`, the item columns, `verdict` and `comments`, and set
`review_status` when you are done. The sample text itself is in `samples.jsonl`
under the same `sample_id`. A sample the role's own validator rejected is in
`samples.jsonl` with `status` = `rejected` and the validator's reason in
`errors`, and it has no row in the sheet.

Tally what has been filled with:

```bash
python scripts/generate_role_samples.py --summary
```

It prints per-run, per-kind counts (reviews filled, passes, Yes/No per item)
and marks everything preliminary. Before any review exists it prints that
nothing is reported before it exists, rather than a zero that could be quoted.
`--fake` runs are skipped and counted in one line at the end, so a smoke test is
never tallied next to a real run. If both reviewer slots of a sample carry the
same `reviewer_name`, the tally prints an independence warning for that run.

## Freezing the prompts after the review

The prompts are drafts (`v0.1`) and are frozen only after this review:

```bash
python scripts/freeze_role_prompts.py --check
python scripts/freeze_role_prompts.py --role advisor --dry-run
python scripts/freeze_role_prompts.py --role all
```

`freeze_role_prompts.py` refuses unless three things hold:

- at least **15 finished samples** of that role came from real runs (`status` =
  `ok` in `samples.jsonl`); a `--fake` run never counts, and a sample the role's
  validator rejected was never rated, so it does not count either;
- **every one of those samples came from the prompt file being frozen**: its
  recorded `prompt_sha256` has to equal the file's own hash. A sample made from
  another version, or a fabricated hash, is refused with the mismatched sample
  named;
- no review row for that role is still unfilled.

It computes the SHA-256 from the prompt file itself, writes it into the registry
with the status `frozen`, records the runs the review came from, the sample count
and the date, and adds a line to that role's `CHANGELOG.md`. It never rewrites a
frozen hash. `--force` exists for a review the lead accepts as incomplete (rows
left blank) and says so in the registry entry (`"review_complete": false`); it
does not lower the 15-sample floor or the prompt-identity check.

## Limits to keep in mind

- **Draft prompts.** All three are `v0.1` drafts; the samples evaluate the
  drafts, and freezing waits for this review.
- **Real runs hold the person's own words.** Sample inputs quote what the person
  wrote. Only commit a `--source real` run made against the synthetic demo
  account. The samples carry a pseudonym (`real-user-1`), never an account or a
  user id, but the manifest records the database path and the account flags so
  the run can be reproduced.
- **Counts.** The synthetic corpus gives 20 samples for each role. A real
  database adds as many as its users' histories support (the demo database adds
  20 Elicitation, 20 Advisor and 14 Describer samples); a single source that
  cannot reach 15 prints a warning instead of pretending.
- **Two reviewers, small samples.** Every count is preliminary; nothing here is
  a measurement of the roles.
- **Reviewer independence is not enforced.** The sheet has two slots, but
  nothing stops one person filling both. `--summary` flags a sample whose two
  slots carry the same `reviewer_name`, and the freeze step does not check it.
  If the lead wants independent reviews, the slots have to be given to two
  people and that is checked by hand.
- **The full test suite rewrites three tracked files.** `tests/test_supplementary.py`
  regenerates `evaluation/results/*/supplementary_metrics.json` on every run
  (on `main` too, not only on this branch). After running the suite, put them
  back with `git checkout -- evaluation/results/` before committing anything.
