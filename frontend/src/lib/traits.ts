export const TRAIT_NAMES: Record<string, string> = {
  T01: "Risk tolerance",
  T02: "Time horizon",
  T03: "Self vs others",
  T04: "Decision speed",
  T05: "Emotional vs analytical",
  T06: "Self-consistency",
};

export const TRAIT_COLORS: Record<string, string> = {
  T01: "var(--trait-1)",
  T02: "var(--trait-2)",
  T03: "var(--trait-3)",
  T04: "var(--trait-4)",
  T05: "var(--trait-5)",
  T06: "var(--trait-6)",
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
