import { normalizeQuote, normalizeQuoteWithOffsets } from "./normalize";

export type EvidenceItem = {
  trait_id: string;
  evidence: string[];
  score?: number | null;
  confidence: number;
};

export type EvidenceMatch = EvidenceItem & {
  quote: string;
  key: string;
};

export type EvidenceSegment = {
  key: string;
  /** Original slice of the source text, character for character. */
  text: string;
  /** Every evidence quote that covers this segment. */
  matches: EvidenceMatch[];
};

export type UnmatchedQuote = EvidenceItem & {
  quote: string;
  key: string;
  reason: "empty" | "not-found";
};

export type EvidenceLayout = {
  prefix: string;
  segments: EvidenceSegment[];
  suffix: string;
  unmatched: UnmatchedQuote[];
};

type Span = {
  start: number;
  end: number;
  match: EvidenceMatch;
};

/**
 * Cut the text into segments at every quote start and end, so identical,
 * nested and partially overlapping quotes all stay highlighted. Each segment
 * carries every quote that covers it, and the segments plus the prefix and
 * suffix reassemble the source text exactly.
 */
export function buildEvidenceLayout(
  text: string,
  evidence: EvidenceItem[],
): EvidenceLayout {
  const normalized = normalizeQuoteWithOffsets(text);
  const spans: Span[] = [];
  const unmatched: UnmatchedQuote[] = [];

  evidence.forEach((item, itemIndex) => {
    item.evidence.forEach((quote, quoteIndex) => {
      const key = `${itemIndex}-${quoteIndex}-${item.trait_id}`;
      const normalizedQuote = normalizeQuote(quote);
      if (!normalizedQuote) {
        unmatched.push({ ...item, quote, key, reason: "empty" });
        return;
      }

      let found = false;
      let from = 0;
      for (;;) {
        const start = normalized.value.indexOf(normalizedQuote, from);
        if (start === -1) break;
        found = true;
        spans.push({
          start,
          end: start + normalizedQuote.length,
          match: { ...item, quote, key },
        });
        // Step one unit so repeated occurrences of the same quote are all kept.
        from = start + 1;
      }

      if (!found) {
        unmatched.push({ ...item, quote, key, reason: "not-found" });
      }
    });
  });

  const boundaries = new Set<number>([0, normalized.value.length]);
  for (const span of spans) {
    boundaries.add(span.start);
    boundaries.add(span.end);
  }
  const cuts = [...boundaries].sort((left, right) => left - right);

  const segments: EvidenceSegment[] = [];
  for (let index = 0; index < cuts.length - 1; index += 1) {
    const from = cuts[index];
    const to = cuts[index + 1];
    if (from >= to) continue;
    const covering = spans.filter(
      (span) => span.start <= from && span.end >= to,
    );
    segments.push({
      key: `segment-${from}-${to}`,
      text: text.slice(normalized.starts[from], normalized.ends[to - 1]),
      matches: covering.map((span) => span.match),
    });
  }

  const firstStart = segments.length
    ? normalized.starts[cuts[0]]
    : text.length;
  const lastEnd = segments.length
    ? normalized.ends[normalized.value.length - 1]
    : text.length;

  return {
    prefix: text.slice(0, firstStart),
    segments,
    suffix: text.slice(lastEnd),
    unmatched,
  };
}
