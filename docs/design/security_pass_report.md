# D4 Security Pass Report

**Date:** 2026-12-09
**Branch:** `MohamedEsawy1/d4-security-pass`
**Scope:** D4 security checks and the API wiring needed to exercise them. No files under `storage/` were edited.

## Results

- **Authenticated user isolation:** all non-auth routes declare the shared `get_current_user` dependency. HTTP-level tests register two accounts, verify missing-token rejection, isolate profiles and session lists, and confirm cross-owner read, message, advice, approve, and reject requests return 404. Both accounts store the same SQL-like decision text (`'; DROP TABLE users; --`) verbatim; the users table remains intact.
- **Session store safety:** API service calls configure the current thread's SQLite store and execute under a lock because the services module keeps one global store reference while SQLite connections are thread-bound.
- **Account deletion:** service and store tests cover memory and file-backed SQLite. Deleting an account removes its rows from users, sessions, chat, quiz answers, observations, extraction results, embeddings, and auth sessions while leaving a second user's rows intact. The API handler also verifies deletion revokes the bearer token.
- **Injection replay:** `EDGE10` and `EDGE11` are replayed with fake clients through extraction and chat boundaries. The service-level chat replay verifies user input stays inside the user-data payload, system instructions stay separate, no external API is called, and the stored decision is unchanged. Prompt text is not returned to the caller.
- **Secrets:** `scripts/check_secrets.py` checks tracked environment files and supported Groq, GitHub, AWS, and private-key patterns without printing secret values. Regression tests cover `.env`, `.env.example`, and `.gitignore`; no `.env` file is tracked.
- **SQL construction:** the static test inspects SQL calls under `storage/` and rejects interpolated or dynamically built SQL. It passed; storage code was not changed.

## Verification

- D4-focused suite: **31 passed** (including HTTP-level isolation and cross-owner checks for every session-specific handler).
- Full suite: **592 passed, 2 skipped**.
- `scripts/check_secrets.py`: passed; `scripts/export_openapi.py --check`: passed.
- Static SQL-construction test: passed as part of the focused suite.
- No live model/API call is made by these security tests.
- One installed Starlette/AnyIO deprecation warning appears in the full suite; no test fails because of it.

## Privacy notice review

- The draft correctly discloses that decision text can be sent to an external LLM provider, but its claim that data is "visible only to you" conflicts with the stated project staff and provider access. It also does not name the provider or specify its retention/use of submitted text. Keep this notice in draft and resolve those disclosures with its owner before collecting real participant data; this review did not modify the owner's notice.

## Handoff

- The D4 branch is pushed and the changes are submitted for review; they have not been merged.
