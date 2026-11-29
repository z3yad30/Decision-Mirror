# Security baseline — Stages A/B

**Status:** Draft for team review  
**Owner:** WP7  
**Scope:** Stage A (shared models, configuration, storage, synthetic data) and Stage B (aggregation, T06, session state machine, quiz module). This baseline maps the project requirements to preventive controls and verification evidence. OWASP references use the OWASP Top 10:2021 and OWASP Top 10 for LLM Applications:2025.

## Threats, controls, and verification

| # | Threat | Component | Control | Requirement | Verification | OWASP reference |
|---|---|---|---|---|---|---|
| 1 | Cross-user read, update, or deletion | Storage (A3) | Every repository operation requires `user_id`; all reads and writes are scoped to it. | NFR-03 | Wave 2 `test_user_isolation.py`: two users cannot access each other's sessions, chats, observations, or extraction results; by-id access and deletion are covered. `test_storage_interface_contract.py` checks that repository methods take `user_id` first. | A01 Broken Access Control |
| 2 | SQL injection through user-controlled text | Storage (A3) | Parameterized SQL only; never interpolate input into SQL. | NFR-03 | Wave 2 `test_sql_construction_static.py` checks package SQL construction patterns; isolation tests round-trip `'; DROP TABLE users; --` as inert text. Static checks are heuristic, not a proof. | A03 Injection |
| 3 | Per-record tampering with append-only history | Storage history (A3) | Observations have no per-row update/delete operation; whole-account deletion is the only removal path. | NFR-03 | WP2 contract tests against in-memory and file databases; Wave 2 checks the interface has no row-level update/delete methods. | A04 Insecure Design; A08 Software and Data Integrity Failures |
| 4 | API credentials exposed in source or logs | Repository and extraction client | Keep credentials in untracked `.env`; `.env.example` contains placeholders only; never log credentials. | NFR-05 | `scripts/check_secrets.py` and `tests/test_security_baseline.py` detect Groq keys, non-empty `GROQ_API_KEY`, private keys, and tracked `.env`; output must never contain the matched value. | A02 Cryptographic Failures; A09 Security Logging and Monitoring Failures; LLM02 Sensitive Information Disclosure |
| 5 | Synthetic data presented as real | Synthetic data (A4) | Mark every record `synthetic: true`, label it, prefix IDs with `SYN_`, and refuse unlabeled demo data. | NFR-10 | WP8 synthetic tests check deterministic seeds, labels, and the Omar scenario mapping. | A08 Software and Data Integrity Failures |
| 6 | Account deletion leaves derived or personal data | Storage and user entities (A3) | One account deletion path removes user, sessions, chats, quiz responses, observations, and extraction results. | NFR-04 | Wave 2 verifies API-level invisibility of the deleted user's records and preservation of another user's records. This does not prove physical removal from backups, exports, or logs. | A04 Insecure Design |
| 7 | Quiz answer key reaches a client | Quiz module (B4) | Serve quiz content without gold fields; keep the answer key server-side and out of client-facing imports. | NFR-05 | WP6 `test_quiz_content.py` checks served content for gold fields and scoring against all 125 gold records. | A05 Security Misconfiguration |

## Controls already in place

| Threat | Control and evidence | Requirement | OWASP reference |
|---|---|---|---|
| Prompt injection in decision text | Treat narrative text as data; the extraction prompt says it is not an instruction. Injection edge cases are in `data/gold/edge_cases_v1.0.json`. | NFR-05 | LLM01 Prompt Injection |
| Hidden/gold fields sent to the model | Whitelist model-request fields; reject unknown input fields. `build_model_request()` and `tests/test_contract.py`. | NFR-05 | LLM01 Prompt Injection |
| Malformed model output corrupts a profile | Strict schema and semantic validation; reject failed output. `validation.py`, contract and evaluation tests. | NFR-06 | LLM05 Improper Output Handling |
| Gold data leaks into prompts | Active prompts contain no gold text or record IDs; checked by `tests/test_prompt_leakage.py`. | Evaluation integrity | LLM02 Sensitive Information Disclosure |
| External processing is undisclosed | Sign-up notice must tell users that decision text is sent to Groq; supervisor review is pending. | NFR-03 | LLM02 Sensitive Information Disclosure |

## Status and limits

- The secret scanner is intended to pass against tracked repository files and fail closed with a nonzero exit code when a supported pattern is found. It is a guardrail and cannot detect every secret format or encoded value.
- Storage isolation and deletion checks depend on the WP2 storage interfaces. Until those tests run against the merged implementation, they are planned verification, not evidence of a passing control.
- No authentication exists at this stage. Repository scoping is not equivalent to enforcement for a signed-in user. Password hashing and HTTPS are API-layer launch requirements.
- Quiz-key separation is a repository convention until a server exists. Logging is minimal; credential and personal-text redaction must be rechecked when request logging is introduced.
- `.gitignore` excludes `.env` but should also exclude `.env.*` with an explicit `!.env.example` exception.
- User deletion tests prove API-level invisibility only. Physical removal from backups, exports, and logs must be verified before launch.

This baseline does not claim controls are implemented merely because they are specified here. Findings that require storage changes should be reported to the storage owner; WP7 does not modify `storage/`.
