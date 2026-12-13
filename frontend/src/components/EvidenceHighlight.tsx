import { useId, useMemo, useState } from "react";

import { normalizeQuote, normalizeQuoteWithOffsets } from "../lib/normalize";

const traitColors: Record<string, string> = {
  T01: "#2563eb",
  T02: "#7c3aed",
  T03: "#0891b2",
  T04: "#d97706",
  T05: "#db2777",
  T06: "#059669",
};

type EvidenceItem = {
  trait_id: string;
  evidence: string[];
  score?: number | null;
  confidence: number;
};

type Props = {
  text: string;
  evidence: EvidenceItem[];
};

type Match = EvidenceItem & {
  quote: string;
  start: number;
  end: number;
  sourceStart: number;
  sourceEnd: number;
  key: string;
};

type Unmatched = EvidenceItem & {
  quote: string;
  key: string;
  reason: "empty" | "not-found" | "overlap";
};

const fallbackColor = "#64748b";

function colorFor(traitId: string): string {
  return traitColors[traitId] ?? fallbackColor;
}

export function EvidenceHighlight({ text, evidence }: Props) {
  const detailsId = `evidence-details-${useId()}`;
  const [selectedKey, setSelectedKey] = useState<string | null>(null);
  const normalized = useMemo(() => normalizeQuoteWithOffsets(text), [text]);
  const { matches, unmatched } = useMemo(() => {
    const accepted: Match[] = [];
    const unavailable: Unmatched[] = [];

    evidence.forEach((item, itemIndex) => {
      item.evidence.forEach((quote, quoteIndex) => {
        const key = `${itemIndex}-${quoteIndex}-${item.trait_id}`;
        const normalizedQuote = normalizeQuote(quote);
        if (!normalizedQuote) {
          unavailable.push({ ...item, quote, key, reason: "empty" });
          return;
        }

        let start = normalized.value.indexOf(normalizedQuote);
        let foundStart = -1;
        while (start !== -1) {
          const end = start + normalizedQuote.length;
          const overlaps = accepted.some((match) => start < match.end && end > match.start);
          if (!overlaps) {
            foundStart = start;
            break;
          }
          start = normalized.value.indexOf(normalizedQuote, start + 1);
        }

        if (foundStart === -1) {
          const exists = normalized.value.includes(normalizedQuote);
          unavailable.push({ ...item, quote, key, reason: exists ? "overlap" : "not-found" });
          return;
        }

        const end = foundStart + normalizedQuote.length;
        accepted.push({
          ...item,
          quote,
          start: foundStart,
          end,
          sourceStart: normalized.starts[foundStart],
          sourceEnd: normalized.ends[end - 1],
          key,
        });
      });
    });

    accepted.sort((left, right) => left.start - right.start || left.end - right.end);
    return { matches: accepted, unmatched: unavailable };
  }, [evidence, normalized]);

  const parts: React.ReactNode[] = [];
  let cursor = 0;
  for (const match of matches) {
    parts.push(text.slice(cursor, match.sourceStart));
    const color = colorFor(match.trait_id);
    parts.push(
      <button
        aria-controls={detailsId}
        aria-expanded={selectedKey === match.key}
        aria-label={`Show ${match.trait_id} evidence details`}
        className="rounded-sm text-left focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2"
        key={match.key}
        onClick={() => setSelectedKey(selectedKey === match.key ? null : match.key)}
        style={{ backgroundColor: `${color}33`, borderBottom: `2px solid ${color}` }}
        type="button"
      >
        {text.slice(match.sourceStart, match.sourceEnd)}
      </button>,
    );
    cursor = match.sourceEnd;
  }
  parts.push(text.slice(cursor));

  const selected = matches.find((match) => match.key === selectedKey);
  return (
    <div>
      <p className="whitespace-pre-wrap">{parts}</p>
      <p
        aria-live="polite"
        className={selected ? "mt-1 text-sm" : "sr-only"}
        id={detailsId}
        role="status"
      >
        {selected && (
          <>
            <span style={{ color: colorFor(selected.trait_id) }}>
              {selected.trait_id}
            </span>
            {" · Score: "}
            {selected.score ?? "N/A"}
            {" · Confidence: "}
            {selected.confidence}
          </>
        )}
      </p>
      {unmatched.length > 0 && (
        <ul aria-label="Evidence not found in decision text" className="mt-2 list-disc pl-5">
          {unmatched.map((item) => (
            <li key={item.key}>
              <span style={{ color: colorFor(item.trait_id) }}>{item.trait_id}</span>
              {": "}
              {item.quote || "(empty evidence quote)"}
              {item.reason === "overlap" && " (overlaps another evidence quote)"}
              {item.reason === "not-found" && " (not found in decision text)"}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
