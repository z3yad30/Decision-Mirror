# Decision Mirror: PR #54 review of the LLM interaction layer

Reviewed: branch `zeyad-fix-frontend-journey-and-mobile`, head commit `1e834eb5982d14f4d1085fc560841f2f566a44ac` ("Restatement is measured by information and order, not by a phrase list"). Only this snapshot was read (shallow clone, no history, no other commits).

Judged against: Chapter 1 requirements (FR-01..24, NFR-01..11), the Phase 1 design decisions, and the Build Plan. The Chapter 3 paper is not the standard; the requirements are.

Not reviewed in depth: auth, storage, quiz scoring UI, History/Dashboard layout, the frozen extraction prompt v2.0 (evaluated in Task 4), the Describer's person-description validator (skimmed). Not run: the full test suite. Run: two probe scripts against `advisor.py` (results quoted below).

## Verdict

The plumbing around the model is good (retry wrapper, per-request store, grounding check on consolidation, 503 + retry semantics). The three conversational roles are the weak part. The Advisor in particular is over-constrained by validators that were tuned on one test session, and when they reject it the code shows the unvalidated reply anyway. Several requirements are no longer met (FR-12 partly, FR-13, NFR-02, NFR-06).

Decisions only Zeyad can make are in section 5. Everything else can go to the coding agent as is.

---

## 1. P0: breaks a requirement or the product's core promise

### P0-1. The Advisor rejects almost every normal session
- `advisor.py` rule 5a (line ~792): every sentence containing "you/your" must share 2 content words with a "computed part" (P1..P4) or contain a quote. The parts only exist when the code's regexes find an `if/unless/as long as` sentence (`_CONDITION`, line 579) and an `I could / another way / what if I` sentence (`_RAISED_OPTION`, line 580). Most sessions have neither, so `reading.parts()` is empty and every "you" sentence fails.
- Probe: a plain session (stable job, feels stuck, family worries about money) with a reasonable reading gave 5 rejections, all "no computed part or quote supports this sentence", on sentences such as "Your family's worry pulls the other way."
- Effect: attempt 1 and 2 fail, then P0-2 below shows the reply anyway.
- Fix: rule 5a applies only when parts exist; when none exist, ground against `reading_inputs.evidence` (the person's own sentences) instead.

### P0-2. A rejected reading is still shown to the user, with no safety rule applied
- `advisor.py` lines 1069-1079 (`best` fallback): after 2 failed attempts the unvalidated reply goes to the user "so the session still has a reading".
- Probe: a reply with "irrational", "reckless", a score ("0.8"), a quote the person never wrote, and "This is a bad plan" was rejected twice (8 problems) and then **shown**.
- Violates NFR-02 (non-judgment), NFR-01 (evidence is the person's own words), NFR-06 (a bad LLM response never reaches the user), FR-14.
- Fix: split the rules in two tiers.
  - Hard (never shown if broken): judgment words, invented quotes, numbers/scores/trait ids, claims of past decisions that were not sent, third person, any extra keys. If these fail after the retry: no reading, 503 with retry.
  - Soft (style, may degrade): 18-word sentence cap, restatement tests, paragraph counts, "must name the raised option".
- Also make the hard judgment check ignore text inside quotation marks that is verbatim from the person (today a person who wrote "bad" can never be quoted).

### P0-3. The profile is effectively not used by the Advisor
- The prompt (v0.9 section 4) says a score is not evidence, bans the words profile/trait/score/data, and rule 5a only allows claims supported by the session's own sentences. So the profile and the similar past decisions cannot shape a sentence. FR-12 ("describe the pattern and any tension between the profile and the current context") is met in name only, and the project's core promise (what *you* would choose, from *your* history) is not delivered: the reading is a rephrase of the current session.
- Fix direction: do for the Advisor what the Describer already does. Send plain-language tendencies per trait ("leans toward the long term, thin evidence") plus the quotes behind them and the 3 similar decisions' text, and allow a sentence if it rests on any of those. Numbers stay out of the output, evidence stays in.

### P0-4. Ranking (FR-13) was removed, but requirements, docs and UI still assume it
- FR-13 and the 17 Nov decision: the Advisor ranks the options with a justification from the profile; the user decides. Today `ranked: list = []` (`advisor.py:666`), the schema rejects `ranked_options`, prompt v0.9 says "you do not rank the options", `advise()` returns `ranked_options=[]` always.
- Still claiming ranking: `traceability_table.md` (FR-13 "Partly", cites ranking tests), `AdviceCard.tsx` line 58 ("the ones the ranking was built from"), the dead "The options it weighed" block, SENTENCE_* constants ("this ranking relies on..."), `advise()` docstring.
- Needs a decision (section 5, D1). Either restore ranking as a separate step, or change FR-13/F6 formally and clean all of the above.

### P0-5. Approval hides a failed extraction
- `services.approve` (line ~756) discards the `ApprovalOutcome`. If extraction fails, the session is already APPROVED, `retry_flag=True` is set in the DB, and the UI says "Your decision has been approved successfully" while the profile did not change.
- `retry_flag` and `extraction_ok` are never exposed (only reference in the app layer is `retry_flag=False` at services.py:481). The Approve/Reject buttons only render for `pending`, so the user has no way to retry.
- Re-calling approve on an approved session does re-run extraction (`ApprovalPipeline.approve` skips the status change and extracts if there is no stored result), so the backend retry path exists; only the surface is missing.
- Fix: return `extraction_ok`/`needs_retry` in `SessionActionResponse` and in the session detail; show "Saved, but the profile was not updated" with a Retry button that calls approve again. Satisfies NFR-06 ("user is told the step failed and can retry").

---

## 2. P1: wrong behaviour, fix before the team trials the system

1. **Assistant turns sent to the Advisor as role `system`** (`advisor.py:344`, store keeps `user|system`). The prompt describes `assistant` turns and tells the model to detect an earlier reading in an `assistant` turn that starts "Here's what I'm noticing". With `system` the model never sees a previous reading as one, so the "answer the reply, never repeat the old reading" logic (prompt section 3b) cannot trigger. Probe confirmed the payload carries `['system']`. Map `system` to `assistant` like Elicitation does. The prompt's "never reuse a sentence from an earlier reading" is not enforced in code either; add a check against previous readings.
2. **The "computed parts" are heuristics presented to the model as facts.** `_CONDITION` matches any "if": the probe turned "I don't know if I am ready to leave my job" into the person's open condition. `P3` ("X makes this unnecessary: <condition>") is a template string asserted by code (`advisor.py:202`), not a finding, and `P4` is a copy of `P1`. Both regexes are English-only. The model is told to use them "instead of working it out again", so a wrong heuristic becomes a confident wrong sentence. Keep `evidence` (the person's sentences). Drop P3/P4, or let the model propose condition/raised option in a structured field and verify them with a verbatim check.
3. **Stored reading is split wrongly.** `services._stored_reading` (line 718) and `Chat.tsx:69` do `partition("\n\n")`, but `pattern` itself has two paragraphs. After a reload, `pattern` is paragraph 1 and `tension` is paragraph 2 + the real tension. Live response and reloaded response render differently. Store pattern and tension as separate fields (or with an unambiguous separator).
4. **`advice.basis` does not describe what the Advisor used.** `_advice_basis` (services.py:606) lists up to 8 approved decisions plus the quiz selected-option texts, regardless of the 3 similar decisions the model got and regardless of the session. The card says these are "the words the ranking was built from". There is no ranking, and the quiz "quotes" are the team-written text of the option the person selected, not their words. Fix: basis = exactly what was sent to the model (similar decisions, evidence quotes), labelled honestly ("the option you chose in the reflection").
5. **Elicitation never receives the profile or the similar decisions.** `ChatElicitation.next_turn` (`roles.py:141`) passes neither `profile_summary` nor `similar_past_decisions`, although the role and prompt section 4 support both. Result: questions cannot target the areas with little evidence, which is the reason FR-05 allows the profile. Wire `compute_profile` (status, n_decision) and `find_relevant` into the call.
6. **Elicitation validator rejects normal open questions.** `_CLOSED_START` (`elicitation.py:70`) bans any question starting with can/could/would/will/should... "Could you walk me through how you decided last time?" is open, but is rejected; after one retry the user gets a 503 "assistant unavailable". Restrict the ban to genuine yes/no starters (is/are/do/does/did/have/has + no wh-word) and allow polite openers ("Can you tell me..", "Could you describe.."). Add the rule to the prompt so the model knows it.
7. **Global lock around every request, including model calls.** `api.py:97` `with _service_lock:` wraps the whole service call. While one person approves (consolidate p95 ~7s + extraction p95 ~34s + describer, measured 12 Dec), every other user's request, even a GET, waits. The measured advisor p95 (26s) is for the old ranking prompt; the current prompt with 2 validated attempts is not measured. Cause: module-level globals in `services.py`. Move the store/roles into a per-request context (contextvars or an explicit context object) and drop the lock, or at minimum never hold it during a model call.
8. **Language.** Elicitation accepts and validates Arabic; the Advisor prompt says "Write in English" and its validators are `[a-z']+` and English regexes, so an Arabic answer silently degrades the checks. Chapter 1 says English-only for Phase 1, but the UI never says so. Team trial users are Egyptian students. Either state "English only" on the NewSession and Chat screens, or detect the language and refuse politely.
9. **Advisor JSON strictness.** `_strict_json_loads` rejects a fenced reply (` ```json `) that Elicitation would accept (`_parse_json_object` strips fences). `GroqChatClient` supports `response_format` but `runtime.py:134` builds it with none, so format failures cost a retry. Use JSON mode for all roles (check the Groq support for `openai/gpt-oss-120b`) and use one tolerant parser.

---

## 3. P2: smaller items

- `advisor.py:724-745`: `session_text` is reassigned to a string and then star-unpacked into single characters, so the context paragraph and options never enter `person_sequence`/`person_vocabulary`. The restatement test therefore compares only against chat answers, and a reading that restates the context passes. Keep a separate variable.
- Elicitation budget: `asked` counts every non-user turn, including readings and closing lines, so each reading eats into the next round's question budget (`elicitation.py`, `max_questions = MAX_QUESTIONS * (readings + 1)` in services).
- `ChatElicitation.consolidate` drops the `options` the model returns (`roles.py:161`); FR-06 says decision text plus options.
- No prompt version, hash or model is stored for Elicitation/Advisor/Describer outputs; NFR-07 is met only for extraction.
- The approved decision does not record which option the person chose; Approve takes an empty body and `advisor_top_choice` is never set. Copy on the Approve card says "Choose the option that feels right for you". Decide whether Phase 1 needs the chosen option (D3).
- Retrieval uses only the first context paragraph (`services.py:658`), not what the conversation added.
- Describer v0.2 writes one narrative paragraph with no trait names or numbers. FR-21 says per-trait score plus a constrained description. Either update FR-21 or restore the per-trait text.
- Prompt churn without evaluation: Advisor v0.3 to v0.9 in two days (16-17 Dec), all `draft`, the changelog says "tested on the promotion session". The 18-word cap, "one quote", the banned phrase list and the information test all come from one session. Chapter 1 already lists "Elicitation, Advisor and T06 have no evaluation yet" as a risk; this is still true.

---

## 4. Screen and flow issues (Chat.tsx, AdviceCard.tsx)

1. The reading appears twice: once as a chat bubble, once again in AdviceCard, split differently (see P1-3).
2. AdviceCard: "What this rests on" is mislabelled (P1-4); "The options it weighed" never renders (no ranking); the stub badge is detected by regexing the reading text (`/stub advisor|no model call/`), which should be a flag from the API.
3. Errors: send, advice, approve and reject all throw fixed strings ("Unable to generate advice.") and ignore the server's `detail`, although `errorDetail` exists and the API sends 503 with `Retry-After` and "retry". The person cannot tell "model busy, try again" from "broken".
4. Approve success banner is unconditional (P0-5). No retry control for an approved-but-not-extracted decision.
5. "Get Advice" is enabled before the person has answered anything; the reading is then built from the context alone. Disable it until at least one answer, or label it.
6. The Approve/Reject card only appears once a reading exists; if the Advisor fails repeatedly the person cannot approve or reject at all.
7. After a person replies to a reading, the old AdviceCard stays on screen until the next reading arrives.
8. Copy contradicts the product: "Choose the option that feels right for you" and "Ready to make your decision?" next to a button that approves a conversation, not a choice.

---

## 5. Decisions needed from Zeyad before the coding agent starts on P0-3/P0-4

- **D1. Ranking.** Recommended: restore it as a separate second call that returns `ranked_options` (each justification citing the evidence ids that were sent), while the reading (pattern + tension) stays free prose. That matches FR-13 and the 17 Nov decision, keeps the descriptive reading simple, and lets the validators be strict only where they matter (ids, completeness). The alternative is to drop FR-13/F6 formally in Chapters 1 and 3 and the traceability table and say so in the report.
- **D2. How may the Advisor speak about the profile?** Recommended: plain-language tendencies plus supporting quotes, no numbers, no trait names (the Describer's rules).
- **D3. Chosen option.** Record the option the person actually chose at approval, or keep "approval = the chat reached a decision".
- **D4. English only?** Say so in the UI, or support Arabic end to end.

## 6. Suggested order for the coding agent (one prompt each)

1. Small bug batch: role mapping `system` to `assistant`; `session_text` shadowing; stored reading split; surface extraction failure plus Retry on approve; error `detail` in the UI.
2. Validator tiers (hard/soft) and rule 5a only when parts exist; no unvalidated fallback for hard rules; tolerant JSON parser, JSON mode.
3. Elicitation: wire profile summary and similar decisions; fix `_CLOSED_START`; add the rule to the prompt.
4. Advisor prompt v1.0 after D1-D2: new input (tendencies, quotes, similar decisions), drop P3/P4, truthful `basis`, ranking step if D1 says so.
5. Evaluation harness: run all roles on `evaluation/roles/sessions/synthetic_sessions.json` plus 10 more sessions without if/unless sentences; report first-attempt pass rate, rejection reasons, hard-rule violations shown to user (must be 0). Freeze the prompts after that.
6. Remove the global lock (context object instead of module globals); re-measure latency with the current prompts.
7. UI copy and screen fixes from section 4; update `traceability_table.md`, Chapter 1/3 text for whatever D1-D4 decided.

## 7. Probe evidence (reproducible)

- `reading_inputs()` on a session with no conditional sentence returns `parts() == ()`; `validate_advice()` on a clean 5-sentence reading returns `semantic_violation` with 5 "no computed part or quote supports" errors.
- `advise()` with a fake client that returns the same judgmental, invented-quote reply twice returns that reply to the caller after two rejections ("the reply is used so the session still has a reading").
- `build_payload(chat=[{"role": "system", ...}])` sends `"role": "system"` to the model.
- `reading_inputs(context="I don't know if I am ready to leave my job. I could lose my savings.")` sets `open_condition` to the first sentence.
