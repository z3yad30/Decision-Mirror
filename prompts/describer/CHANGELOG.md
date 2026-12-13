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
- **v0.1 tightened (still draft):** from the F3 rejects. Three rules were already here and the model kept missing them, so each now says what the sentence must literally look like: a low-confidence trait's sentence must contain "tentatively" and no firm words; a trait with no score gets one sentence saying there is not enough information, with no direction words; and no opening or closing sentence. The role, the input and the output shape are unchanged. SHA-256 65764db7c7e7fe5d3bc0d74e4a60aa4ff5095809d61f3b4cc6a462d69d1d8002.
