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
- **v0.1 tightened again (still draft):** the first tightening was not enough - 8 of 20 synthetic samples were still rejected - so the two edge rules now give the sentence shape literally: "<trait name>: not enough information yet." for a trait with no score, and "<trait name> tentatively <what the score suggests>." for a low-confidence trait. SHA-256 19a8e4c198045c22883daad8c0847efa660359b15ce3bbbc0a44acb67acceb73.
- **v0.1 restored (still draft):** two tightenings were tried and measured on the same 20 synthetic samples: the original wording gave 6 rejects, the first tightening 8, the second (which gave the sentence shapes literally) 9. Tightening made it worse, so the text is back to the original and the problem is left where the evidence points: the validator's two edge rules against a model that writes one paragraph. SHA-256 532282a3d4f182e274c330fea1b08c1ff7f8931acfe2402e6ed655511a5d5f8c.
- **v0.1 shape fixed (still draft):** the wording was measured twice and made things worse, so the shape
  was changed instead: one sentence per trait, in the order the traits arrive, id first, nothing before or
  after. A scored trait gets `T0N <label> sits at <score>, towards the <nearer pole> end.` (or `appears at`
  when confidence is low), and a trait with no score gets `T0N has no score yet, so there is not enough
  information to describe it.` with no name and no pole. The label for T05 spells out "versus": the
  abbreviation's full stop was splitting the paragraph into six sentences and the validator refused it.
  Before spending a model call, the shape was rendered for all 35 planned profiles and validated: 0 rejects
  on both sources. SHA-256 59fbc2152bdc38225cf0ffb585e185a72bd3f4f37b202b4cd7f7c1e6660eb210.
- **v0.2 — draft (C6):** The dashboard summary now describes how the person
  decides rather than reading the numbers back: two or three plain sentences in
  the second person, written from the person's own answers and approved
  decisions, with no trait ids, trait names, scores, percentages or "towards the
  X end" wording. The score-facing prompt stays as v0.1 and is pinned by
  version in the code, so the two never mix.
