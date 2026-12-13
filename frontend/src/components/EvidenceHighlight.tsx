import { useId, useMemo, useState } from "react";

import {
  buildEvidenceLayout,
  type EvidenceItem,
  type EvidenceMatch,
} from "../lib/evidenceSegments";

const traitColors: Record<string, string> = {
  T01: "#2563eb",
  T02: "#7c3aed",
  T03: "#0891b2",
  T04: "#d97706",
  T05: "#db2777",
  T06: "#059669",
};

type Props = {
  text: string;
  evidence: EvidenceItem[];
};

const fallbackColor = "#64748b";

function colorFor(traitId: string): string {
  return traitColors[traitId] ?? fallbackColor;
}

function traitIdsOf(matches: EvidenceMatch[]): string[] {
  const seen: string[] = [];
  for (const match of matches) {
    if (!seen.includes(match.trait_id)) seen.push(match.trait_id);
  }
  return seen;
}

function gradientOf(colors: string[]): string {
  const step = 100 / colors.length;
  return colors
    .map(
      (color, index) =>
        `${color}55 ${index * step}%, ${color}55 ${(index + 1) * step}%`,
    )
    .join(", ");
}

/** One trait paints the segment; several traits show a stripe for each. */
function segmentStyle(colors: string[]): React.CSSProperties {
  if (colors.length === 1) {
    return {
      backgroundColor: `${colors[0]}33`,
      borderBottom: `2px solid ${colors[0]}`,
    };
  }
  const stops = gradientOf(colors);
  return {
    backgroundImage: `linear-gradient(to right, ${stops})`,
    borderBottom: "2px solid transparent",
    borderImage: `linear-gradient(to right, ${stops}) 1`,
  };
}

function formatNumber(value: number | null | undefined): string {
  return typeof value === "number" ? value.toFixed(2) : "N/A";
}

export function EvidenceHighlight({ text, evidence }: Props) {
  const detailsId = `evidence-details-${useId()}`;
  const [selectedKey, setSelectedKey] = useState<string | null>(null);
  const layout = useMemo(
    () => buildEvidenceLayout(text, evidence),
    [text, evidence],
  );

  const selected =
    layout.segments.find((segment) => segment.key === selectedKey) ?? null;

  return (
    <div>
      <p className="whitespace-pre-wrap">
        {layout.prefix}
        {layout.segments.map((segment) => {
          if (segment.matches.length === 0) {
            return <span key={segment.key}>{segment.text}</span>;
          }
          const traitIds = traitIdsOf(segment.matches);
          return (
            <button
              aria-controls={detailsId}
              aria-expanded={selectedKey === segment.key}
              aria-label={`Show evidence details for ${traitIds.join(", ")}`}
              className="rounded-sm text-left focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2"
              key={segment.key}
              onClick={() =>
                setSelectedKey(selectedKey === segment.key ? null : segment.key)
              }
              style={segmentStyle(traitIds.map(colorFor))}
              type="button"
            >
              {segment.text}
            </button>
          );
        })}
        {layout.suffix}
      </p>
      <p
        aria-live="polite"
        className={selected ? "mt-1 text-sm" : "sr-only"}
        id={detailsId}
        role="status"
      >
        {selected && (
          <span className="block space-y-0.5">
            {selected.matches.map((match) => (
              <span className="block" key={match.key}>
                <span
                  className="font-semibold"
                  style={{ color: colorFor(match.trait_id) }}
                >
                  {match.trait_id}
                </span>
                {" · Observation score: "}
                {formatNumber(match.score)}
                {" · Observation confidence: "}
                {formatNumber(match.confidence)}
              </span>
            ))}
          </span>
        )}
      </p>
      {layout.unmatched.length > 0 && (
        <ul
          aria-label="Evidence not found in decision text"
          className="mt-2 list-disc pl-5"
        >
          {layout.unmatched.map((item) => (
            <li key={item.key}>
              <span style={{ color: colorFor(item.trait_id) }}>
                {item.trait_id}
              </span>
              {": "}
              {item.quote.trim() ? item.quote : "(empty evidence quote)"}
              {item.reason === "not-found" && " (not found in decision text)"}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
