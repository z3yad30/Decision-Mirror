# JSON mode for the chat roles (PR #54, Stage 2 item 6)

Every chat role answers in JSON: Elicitation returns one question or the ready
signal, the Advisor returns a reading, the Describer returns one description.
From Stage 2 the clients built in `runtime.runtime_from_env` ask the provider
for a JSON object on every call:

```python
GroqChatClient(response_format={"type": "json_object"})
```

## What was verified, and what is still owed

* **Documented.** Groq's API reference for chat completions documents
  `response_format={"type": "json_object"}` as the setting that enables JSON
  mode ("ensures the message the model generates is valid JSON"), and the
  structured-outputs page lists `openai/gpt-oss-120b` among the models that
  accept structured output.
  Sources: <https://console.groq.com/docs/api-reference> and
  <https://console.groq.com/docs/structured-outputs>, read on 2026-12-17.
* **Not verified live.** There is no Groq key on this machine (the keys were
  deleted), so no real call has been made with `openai/gpt-oss-120b` and this
  mode. That check is still owed, and it must be done before the mode is relied
  on: one real call, and if the model rejects the parameter the mode is dropped
  and the reason recorded here.

## Why the tolerant parser stays

The mode is an optimisation, not a guarantee we control: a provider can ignore
it, or a model can wrap its answer anyway. `common/json_reply.py` therefore
still strips a code fence, takes the outermost object, and refuses duplicate
keys and non-standard numbers for every role. If JSON mode is dropped later,
nothing else has to change.

## Retry

`RetryingChatClient` still wraps every chat client with the policy from
`retry_policy_from_env()`, unchanged by this stage: one retry wrapper around
every client, as the review asks.
