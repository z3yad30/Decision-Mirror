# Describer prompt changelog

- **v0.1 — draft:** Registry entry created in C2 with a placeholder file. The prompt text has not been written yet; the owner (Mohamed Ali, C6) provides it.
- **v0.1 — draft (C6):** The placeholder file was replaced with the first
  prompt text: describe only the supplied scores and confidences in two to five
  neutral sentences, describe low-confidence traits as tentative, say "not
  enough information" for null scores, add no numbers, traits or judgment
  language, and reply as a JSON object with one `description` key. The registry
  entry is no longer marked as a placeholder and its hash was updated. The code
  reads the prompt through `prompt_registry.load_prompt`. Still a draft;
  freezing waits for the F3 human evaluation.
