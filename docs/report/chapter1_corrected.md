# Decision Mirror: Chapter 1 Analysis (Corrected draft 3)

**Date:** 12 Dec 2026 · **Owner of this revision:** Abdelhakam (F5) · **Base:** `Decision Mirror Chapter 1 Analysis (Draft)`, 18 Nov 2026
**Status:** DRAFT for team-lead review. Every number marked *measured* comes from the Task 4 evaluation report (`docs/tasks/task-4-llm-extraction/06_evaluation_report.md`, version on `main` after F2 closed). Test and latency statements come from the 12 Dec 2026 run on `main` at `7664fd2` (864 passed, 2 skipped, 0 failed) and from `docs/design/latency_table.md`; the row-by-row status is in `traceability_table.md`. The thresholds were written before the runs and approved by the team lead on 2026-12-09, after the runs (see section 1.2). Every other value is still proposed.

> **What changed from draft 1:** the model is `openai/gpt-oss-120b` on Groq (not 20b); the extraction contract v1.0 and prompt v2.0 are frozen; Task 4 objectives now carry measured values with sample sizes and 95% intervals; FR-03, FR-19 and the language assumption were corrected to match the code; FR-25 (privacy notice at sign-up) was added; the risk list was rewritten. See Appendix A for the full change list.

---

## 1.1 Problem statement

People make important decisions without seeing how they actually decide: how much risk they accept, how far ahead they look, whose interests they weigh, how fast they commit, and whether they reason by feeling or analysis. General-purpose chatbots give advice without any memory of the person's decision pattern, and personality quizzes give a one-time label that is not grounded in real decisions.

Decision Mirror addresses this gap. It builds a per-user decision-style profile from an onboarding quiz and from the user's own approved decisions, then uses that profile to help the user reason through new decisions. It reflects patterns back to the user and does not judge decisions as good or bad.

The central technical risk was whether an LLM can extract trait scores reliably and with grounded evidence from short decision texts. Task 4 evaluated exactly this. The result is a **positive but narrow** feasibility signal (section 1.2): it is strong on short quiz answers, and thin on real narratives (20 organic items, 7 scored pairs held out). It is not validation.

## 1.2 Measurable objectives

Six objectives cover Phase 1. O1 to O4 are the Task 4 readiness criteria. The 13 thresholds were written down before the runs (`04_evaluation_method.md`, marked proposed, with the rule not to change them after seeing results). The runs were on 2026-10-26 (dev) and 2026-10-28 (held-out). The team lead approved the thresholds on 2026-12-09, after the runs, and signed the approval line in §11 of the Task 4 evaluation report (§7 repeats the date). The approval confirms thresholds already written and the readiness decision "Ready with conditions"; it was not given before the runs and it does not turn the results into validation.

| ID | Objective | Measure | Target | Measured (dev, n) | Measured (held-out, n) | Status |
|---|---|---|---|---|---|---|
| O1 | Extract T01–T05 in a valid machine-readable format | Strict schema-valid rate | ≥ 95% | 100.0% (100 responses) | 100.0% (56 responses) | Met |
| O2a | Score quiz traits accurately: exact band | Exact-band accuracy | ≥ 60% | 67.1% [56.2, 78.1] (73 pairs) | 65.2% [52.2, 78.3] (46 pairs) | Met on point estimate; **not met at the 95% lower bound** (see below) |
| O2b | Within one band | Within-one-band rate | ≥ 90% | 100.0% | 100.0% | Met |
| O2c | Mean absolute error | MAE | ≤ 0.150 | 0.073 [0.053, 0.094] | 0.069 [0.044, 0.094] | Met |
| O3 | Ground every score in the user's own words | Evidence-quote grounding | ≥ 98% | 100.0% (168/168 quotes) | 100.0% (93/93 quotes) | Met, with a post-hoc caveat (below) |
| O4 | Separate situational constraints from stable traits | Situational-factor recall, organic set | ≥ 80% | 100.0% (3/3) | 100.0% (1/1) | **Not demonstrated**: 4 positive cases in total |
| O5 | Compute T06 from approved history with honest confidence | Synthetic histories: hidden below 4 usable decisions, moderate 4–7, strong 8+ | All synthetic cases pass | Engine tests on synthetic histories pass (`tests/test_self_consistency.py`, `tests/test_gate1_profile_engine.py`; 12 Dec run) | n/a | Engine verified. `GET /profile` returns one T06 state per trait (`tests/test_get_profile.py::test_nine_decision_profile_carries_one_t06_state_per_trait`, `tests/test_omar_api.py::test_api_t06_follows_the_omar_checkpoints`). **T06 shown in the dashboard is not yet verified**: `TraitCard.tsx` has no test |
| O6 | Run the loop Present, Retrieve, Converse, Advise end to end | Omar reference scenario runs through every module without manual steps | Scenario passes | Gate 2 (Sat 12 Dec) and F1. `scripts/cli_demo.py` is on `main` and `tests/test_cli_demo.py` passes (10 tests); the Gate 2, Omar and Gate 3 tests are not on `main` at `7664fd2` | n/a | Not yet verified |

**Caveats that must stay next to these numbers:**

1. *O2a is fragile.* The quiz has 5 answer options per question, so items are not independent. A question-level cluster bootstrap (15 dev clusters, 10 held-out clusters) gives exact-band 67.1% [57.7, 76.0] on dev and 65.2% [51.2, 77.1] on held-out. In both splits the lower bound is under the 60% threshold. With 10 to 15 clusters the intervals are themselves unstable. The honest statement is: "the point estimate passes; the evidence does not rule out a true value under 60%."
2. *O3 relied on a normalizer fix made after dev results were seen.* The original normalizer grounded 164/168 dev quotes (97.6%, below the 98% threshold). The corrected normalizer (strips balanced surrounding quote marks) gives 168/168. The fix has a regression test and the four affected quotes are all ORG14. A reader will ask whether the criterion was adjusted to pass, so the report states this.
3. *O4 rests on 4 positive items.* Situational-factor precision is 60.0% (3/5) on dev and 50.0% (1/2) on held-out, and category agreement is 0/3 on dev. Recall of "100%" here means "no false negatives in 4 cases". It must not be presented as an estimated rate.
4. *Quiz results overstate real-world accuracy.* Quiz answers are short and templated, quiz gold confidence is uniformly 0.70 (with a documented 0.70/0.90 inconsistency), and one model on one provider was tested.
5. *Organic results are small.* 20 organic gold items (14 dev, 6 held-out); 15 dev and 7 held-out paired scores. Organic exact-band is 46.7% [20.0, 73.3] dev and 57.1% [14.3, 85.7] held-out. Both are under the 60% quiz threshold, and neither has a threshold of its own.
6. *Dev data was visible during prompt work.* v2.0 was chosen over v2.1 using dev results; held-out was used only to evaluate v2.0.

## 1.3 Scope

Phase 1 is the version the team builds, tests with team members, and presents in Grad 1 and Grad 2. Phase 2 is documented as future work.

**In scope (Phase 1)**

- Onboarding quiz (25 scenarios) that sets initial trait values, graded by a fixed lookup with no LLM
- Context-gathering chat, trait extraction, retrieval by meaning of relevant past decisions, and a ranked-options advisor
- Decision approval with pending, approved and rejected states, plus a 7-day reminder
- Append-only history, with current trait scores computed from it
- T06 Self-Consistency, computed numerically from approved history
- Dashboard with trait descriptions, trait-over-time plot and evidence highlighting; named session history
- Accounts with password login, per-user data isolation, account deletion, and a privacy notice

**Out of scope (Phase 2)**

- User facts and preferences store
- Regret and outcome check-in
- Import of past decisions
- "Most influential decisions" dashboard section

**Out of scope entirely**

- Commercial deployment, and any clinical or diagnostic claim about the user
- Making the decision for the user: the system describes and ranks, and the user decides

## 1.4 Users and stakeholders

| Role | Description | Interaction with the system |
|---|---|---|
| Decision maker (primary user) | An individual, such as a student or young professional, facing a personal decision | Takes the quiz, chats about decisions, approves them, views the dashboard |
| Evaluator (team member) | A team member trialling the system after Phase 1 | Uses the system as a primary user and records feedback (F4) |
| Developer / administrator | Team member who maintains the system | Configures thresholds, prompt versions and model; can read the database file, which the privacy notice discloses |
| Supervisor and examiners | Academic reviewers | Review the report, demo and evaluation evidence |

*Correction:* draft 1 said the administrator "has no access to a user's profile content beyond what operation requires". The system does not encrypt the SQLite file and anyone who runs the server can read it (`docs/design/privacy_notice_draft.md`). The report must not claim otherwise.

**Language assumption (corrected).** Extraction was evaluated on English only. The retrieval embedding model (`paraphrase-multilingual-MiniLM-L12-v2`) is multilingual and its test set contains 3 Arabic decisions out of 18, and the Elicitation tests accept Arabic questions. None of this validates Arabic extraction, scoring, advising or describing. Phase 1 therefore **supports English input only**. If a user writes Arabic, the system will still run, and the results are untested. This is a limitation and also a product risk (section 1.8).

## 1.5 Functional requirements

The 25 Phase 1 requirements below are numbered for the traceability table (`traceability_table.md`). The last column links each to the feature list agreed for Phase 1 (F1–F12). Rows marked **changed** or **new** differ from draft 1.

| ID | Requirement | Module | Feature |
|---|---|---|---|
| FR-01 | The system shall let a user register and sign in | Accounts | F1 |
| FR-02 | The system shall present the onboarding quiz (25 scenarios) during sign-up | Quiz | F1 |
| FR-03 **(changed)** | The system shall store quiz-derived trait values as initial observations with source = quiz and a fixed low confidence (0.30), at half the weight of a decision observation (`quiz_weight` 0.5), graded by lookup with no LLM | Quiz, Aggregation | F1 |
| FR-04 | The system shall let a user open a session by describing a decision and listing the options | Elicitation | F2 |
| FR-05 | The Elicitation role shall ask open, non-leading questions and may use the profile and relevant past decisions to choose what to ask | Elicitation | F2 |
| FR-06 | The system shall consolidate the chat into one decision text plus options, built from the user's own words only | Elicitation | F3 |
| FR-07 | The system shall save each session as a named session with its context paragraph and full chat | Sessions | F11 |
| FR-08 | The system shall extract T01–T05 as score or null, confidence, evidence quotes and situational factor, following extraction contract v1.0 | Extraction | F4 |
| FR-09 | The system shall validate every extraction against the schema and semantic rules and shall reject malformed output without silently correcting it | Extraction | F4 |
| FR-10 | The system shall run extraction only for approved decisions | Extraction, Sessions | F4, F7 |
| FR-11 | The system shall retrieve relevant approved past decisions of the same user for the current context, by embedding similarity above a tuned minimum | Retrieval | F5 |
| FR-12 | The Advisor shall describe the pattern and any tension between the profile and the current context | Advisor | F6 |
| FR-13 | The Advisor shall rank the user's options with a justification drawn from the profile, and shall leave the final choice to the user | Advisor | F6 |
| FR-14 | The Advisor shall not label decisions or the user as good, bad, irrational or inconsistent | Advisor | F6 |
| FR-15 | The system shall let the user approve or reject a decision; a closed session without a response stays pending | Sessions | F7 |
| FR-16 | The system shall let the user approve or reject a pending decision at any later time from the decision history | Sessions, Dashboard | F7 |
| FR-17 | The system shall remind the user of a pending decision after 7 days (configurable, `reminder_days`) | Sessions | F7 |
| FR-18 | The system shall keep approved decisions in an append-only history that records decision date, approval date, context, traits observed with score and confidence, evidence and situational factor | Storage | F8 |
| FR-19 **(changed)** | The system shall compute current trait scores from the history as a weighted mean, with weight = confidence × source weight × situational weight, and shall compute confidence as W / (W + k) with k = 1.0. Recency weighting is **not** part of Phase 1 (`recency_half_life_days` is unset) | Aggregation | F8 |
| FR-20 | The system shall compute T06 per trait from approved, scored, non-situational decisions: hidden below 4 usable decisions, moderate at 4–7, strong at 8 or more, with a shift flag (last 3 usable decisions against all earlier ones, difference ≥ 0.15) | Aggregation | F12 |
| FR-21 | The dashboard shall show each trait's score with confidence and a constrained LLM description that restates the numbers without judging the user; where a trait has no decisions behind it, it shall say "Not enough decisions yet" | Dashboard | F10 |
| FR-22 | The dashboard shall plot each trait's value over time by decision date, with selectable period (monthly or yearly) | Dashboard | F10 |
| FR-23 | The dashboard shall highlight evidence in each decision in the colour of its trait and show score and confidence on selection | Dashboard | F10 |
| FR-24 | The system shall show a scrollable history of sessions, each with its name, context paragraph, decision and saved chat | Sessions, Dashboard | F11 |
| FR-25 **(new)** | The system shall show a privacy notice at sign-up, requiring acceptance before an account is created, stating that decision text is sent to an external LLM provider | Accounts | F1 |

*Why FR-19 and FR-25 changed.* `docs/design/aggregation_policy.md` states recency is unused in v1, so draft 1's "weighting by confidence and recency" is false for the delivered system. FR-25 exists in the code (`accepted_privacy_notice` on register, tested in `tests/test_auth.py`) and had no requirement behind it. Both are implemented and traced in `traceability_table.md` (FR-19: verified; FR-25: partly, notice screen and final notice text not yet verified).

## 1.6 Non-functional requirements

Targets marked proposed are confirmed by measurement only where the table says so.

| ID | Category | Requirement | Verification | Status |
|---|---|---|---|---|
| NFR-01 | Explainability | Every trait score shown to the user shall link to at least one evidence quote from that user's own text | Grounding rate from Task 4 (100% dev and held-out after normalizer fix) | Measured for extraction; UI link tested only with E7 |
| NFR-02 | Non-judgment | System output shall describe patterns and shall not judge the user or the decision | Validators (Advisor, Describer), prompt review checklist, F3 sampled review | F3 not done yet |
| NFR-03 | Privacy | Each user's profile, history and chats shall be visible only to that user; data in transit shall be encrypted; stored with access control | Access-control tests, isolation tests, security pass | Isolation tested. **Encryption in transit is not delivered locally** (HTTP, section 3.10). Stored data is not encrypted at rest |
| NFR-04 | Data control | A user shall be able to delete their profile, history, chats and vectors | `tests/test_account_deletion.py` and four more | Verified (automated), 12 Dec run |
| NFR-05 | Security | The system shall resist prompt injection in user text, shall not send non-whitelisted fields to the LLM, and API keys shall never be stored in the repository | Edge-case replay, leakage tests, secrets scan, OWASP LLM Top 10 review | Replay and scan tests exist; OWASP review not done |
| NFR-06 | Reliability | A malformed or failed LLM response shall never reach the profile; the user is told the step failed and can retry | Contract tests with malformed examples; approval retry tests | Verified (automated), 12 Dec run |
| NFR-07 | Reproducibility | Every stored extraction shall record the prompt version, prompt hash and model version, added by the pipeline and not by the model | Registry and envelope checks | Verified (automated), 12 Dec run |
| NFR-08 | Performance | Extraction and advisor responses should complete within a time acceptable for interactive chat (proposed: under 30 seconds) | Latency measured with the real model (D5), 5 runs per role, 12 Dec 2026 | **Partly met.** Advisor p95 26.2 s; extraction p50 29.3 s, p95 33.7 s (over 30 s; with 5 runs p95 equals the maximum); elicitation p95 7.0 s and 7.2 s. **Describer not measured** |
| NFR-09 | Modularity | Each module shall be replaceable behind a documented contract | Architecture review; module tests | Review not done |
| NFR-10 | Honest uncertainty | Where evidence is insufficient the system shall say so instead of showing a default value; synthetic or demo data shall be labelled as such | Null-handling tests; demo review | Engine and validator tests pass; the screen text and the chart label are not yet verified |
| NFR-11 | Cost and limits | The system shall tolerate provider rate limits without losing user data | Retry/backoff test with simulated rate limit (D5) | Verified (automated) for simulated limits; the real-model run saw 0 retries |

## 1.7 System models

**Core workflow.** Every Phase 1 session follows Present, Retrieve, Converse, Advise. What happens after the advice depends on the user's response. A decision with no response stays pending and can be approved later; a rejected decision is not saved to the profile, though its chat stays in history. Only an approved decision triggers extraction and changes the profile. If extraction fails after approval, nothing is written and the decision stays approved and flagged for retry.

**Use cases.** The user has seven use cases; getting advice, approving a decision and viewing the dashboard each include an internal step (three included use cases), and the administrator configures thresholds and prompt versions (one). That gives 11 use cases and 2 actors, matching the diagram.

> **Figures.** The two figures (decision lifecycle, use-case diagram) exist only inside the draft PDF. Export both as images from the source tool and place them at `docs/report/figures/`. A second activity diagram for the quiz flow is still to be drawn. **Not done in this draft.**

## 1.8 Assumptions, risks and open decisions

**Risks**

| Risk | Effect | Mitigation / status |
|---|---|---|
| Leading questions in the Elicitation role | Answers shaped by the system contaminate the evidence | Open-question rules in the prompt; validator; Extraction sees only the user's words; F3 sampled review (not yet done) |
| Confirmation bias loop: advise, user approves, profile updates | The profile drifts toward confirming itself | The system records whether the approved option was the Advisor's first choice (`advisor_top_choice`), but **applies no down-weighting**. This is unresolved, not mitigated |
| Demo relies on synthetic history | Plots and T06 look richer than real usage supports | Label all synthetic data; team trial (F4) with real decisions |
| Elicitation, Advisor and Describer have no evaluation yet | Only extraction has measured evidence | F3 human evaluation (two raters, preliminary results) |
| Quiz gold has uniform confidence 0.70 and template evidence | Confidence cannot be validated on the quiz set | Judge evidence by grounding; do not claim calibrated confidence |
| Ontology inconsistency on T06 (computed, yet annotated on single narratives) | Ambiguous gold | T06 stays computed; those annotations are excluded |
| Single model on a single provider (Groq, gpt-oss-120b) | Results may not transfer; provider outage or rate limit stops the app | State as limitation; model kept behind the client interface; free-tier limits constrained evaluation runs |
| **Limited independence of the Task 4 human evidence review (new)** | Two reviewers checked 20 flagged items and agreed on 18 (90.0%). As documented in `wp5_human_review_summary.md`, one reviewer's decisions equal the AI-suggested decision on 20 of 20 rows, and the other reviewer completed the review after inspecting existing review files, so it was not blind. The summary concludes the 90.0% cannot be treated as independent inter-rater reliability | Cite the 90.0% only together with these limits. A blind re-review would remove the limit, if time allows |
| **Arabic input accepted but unvalidated (new)** | A user writing Arabic gets untested extraction and advice with no warning | Show an English-only notice in the UI, or block non-English input. Decision for the team lead |
| **Privacy disclosures (new)** | The notice says the team and reviewers can read data, and names Groq; the D4 review found an earlier draft's "visible only to you" claim conflicted with this | Resolve before any real participant uses the system (F4) |
| **Default model mismatch (new)** | `scripts/run_extraction.py` falls back to `openai/gpt-oss-20b` when `GROQ_MODEL` is unset, but all evaluated results are for `gpt-oss-120b` | Set the model explicitly when re-running; ask the file owner to align the default |

**Open decisions for the team lead**

Closed since draft 1: the Task 4 thresholds, written before the runs, were approved by the team lead on 2026-12-09, after the runs (F2). Also closed (from the Phase 1 Finalize plan): frontend is React; SQLite only; retrieval by embeddings in SQLite; quiz graded by lookup; Elicitation sees the profile, and the team returns to chat-only only if the F3 review of questions fails; failed extraction leaves the decision approved and flagged.

Still open:

- Decide how O2a should be stated given the cluster intervals.
- Decide how much weight approved Advisor suggestions carry (currently none).
- Confirm English-only for Phase 1 and decide what the UI does with non-English input.
- Confirm that Phase 1 trials need no ethics or supervisor sign-off beyond the privacy notice.

---

## Appendix A: change list from draft 1

| Section | Change | Evidence |
|---|---|---|
| Header | Model is `openai/gpt-oss-120b`; contracts v1.0 and prompt v2.0 frozen | `06_evaluation_report.md` §3 |
| 1.1 | Task 4 result stated as measured and narrow | §6, §10 of the report |
| 1.2 | Added measured values, n, 95% intervals, cluster-bootstrap caveat, normalizer caveat; approval statement aligned to the report on `main` (thresholds written before the runs; approved 2026-12-09, after the runs) | §6, §7, §11, post-freeze addendum |
| 1.4 | Corrected administrator access statement; rewrote language assumption | `privacy_notice_draft.md`; `retrieval_model_choice.md` |
| 1.5 | FR-03, FR-19 changed; FR-11, FR-17, FR-20, FR-21, FR-22 clarified; FR-25 added | `aggregation_policy.md`, `config.py`, `tests/test_auth.py` |
| 1.6 | Added verification status per NFR; NFR-03 and NFR-08 flagged; 12 Dec update: NFR-08 now carries the measured latency, NFR-11 and the "test exists" rows carry the 12 Dec run | section 3.10, `latency_table.md`, `traceability_table.md` |
| 1.8 | Risks rewritten; four new risks; open decisions updated | `wp5_human_review_summary.md`; `run_extraction.py` |
