export const TRAIT_NAMES: Record<string, string> = {
  T01: "Risk tolerance",
  T02: "Time horizon",
  T03: "Self vs others",
  T04: "Decision speed",
  T05: "Emotional vs analytical",
  T06: "Self-consistency",
};

export const TRAIT_COLORS: Record<string, string> = {
  T01: "#2563eb",
  T02: "#7c3aed",
  T03: "#0891b2",
  T04: "#d97706",
  T05: "#db2777",
  T06: "#059669",
};

export function traitName(id: string): string {
  return TRAIT_NAMES[id] ?? id;
}

export function traitColor(id: string): string {
  return TRAIT_COLORS[id] ?? "#7b6aa8";
}

export function percent(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  return `${Math.round(value * 100)}%`;
}
