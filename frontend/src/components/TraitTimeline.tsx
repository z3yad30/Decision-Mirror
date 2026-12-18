import {
  decisionDayKey,
  formatDecisionDay,
} from "../lib/decisionDay";
import { useCallback, useEffect, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import { api } from "../api/client";
import type { components } from "../api/schema";
import { percent, traitName } from "../lib/traits";
import { Button } from "./ui/button";

export type HistoryEntry = components["schemas"]["HistoryEntry"];
export type HistoryPeriod = components["schemas"]["HistoryResponse"]["period"];
export type TraitId = components["schemas"]["TraitId"];

// T06 is a per-trait state computed from history, not a score per decision, so
// it is not plotted here. See the T06 card on the dashboard.
const ALL_TRAITS: TraitId[] = ["T01", "T02", "T03", "T04", "T05"];
const MIN_DATES_FOR_TREND = 3;

const PERIOD_OPTIONS: Array<{ value: HistoryPeriod; label: string }> = [
  { value: "30d", label: "Monthly (30d)" },
  { value: "90d", label: "Quarterly (90d)" },
  { value: "1y", label: "Yearly (1y)" },
  { value: "all", label: "All time" },
];

const TRAIT_STYLES: Record<
  TraitId,
  { stroke: string; dot: string; pillActive: string }
> = {
  T01: {
    stroke: "#0f172a",
    dot: "bg-[var(--dm-primary)]",
    pillActive: "border-[var(--dm-primary)] bg-[var(--dm-primary)] text-white",
  },
  T02: {
    stroke: "#2563eb",
    dot: "bg-blue-600",
    pillActive: "border-blue-600 bg-blue-600 text-white",
  },
  T03: {
    stroke: "#059669",
    dot: "bg-emerald-600",
    pillActive: "border-emerald-600 bg-emerald-600 text-white",
  },
  T04: {
    stroke: "#d97706",
    dot: "bg-amber-600",
    pillActive: "border-amber-600 bg-amber-600 text-white",
  },
  T05: {
    stroke: "#dc2626",
    dot: "bg-red-600",
    pillActive: "border-red-600 bg-red-600 text-white",
  },
  T06: {
    stroke: "#7c3aed",
    dot: "bg-violet-600",
    pillActive: "border-violet-600 bg-violet-600 text-white",
  },
};

const SYNTHETIC_PREVIEW_ENTRIES: HistoryEntry[] = [
  { decision_id: "SYN-001", observed_local_date: "2026-07-10", observed_at: "2026-07-10T10:00:00Z", trait_id: "T01", score: 0.55, confidence: 0.45 },
  { decision_id: "SYN-001", observed_local_date: "2026-07-10", observed_at: "2026-07-10T10:00:00Z", trait_id: "T02", score: 0.48, confidence: 0.4 },
  { decision_id: "SYN-002", observed_local_date: "2026-08-18", observed_at: "2026-08-18T10:00:00Z", trait_id: "T01", score: 0.61, confidence: 0.55 },
  { decision_id: "SYN-002", observed_local_date: "2026-08-18", observed_at: "2026-08-18T10:00:00Z", trait_id: "T02", score: 0.52, confidence: 0.5 },
  { decision_id: "SYN-002", observed_local_date: "2026-08-18", observed_at: "2026-08-18T10:00:00Z", trait_id: "T04", score: 0.66, confidence: 0.52 },
  { decision_id: "SYN-003", observed_local_date: "2026-10-04", observed_at: "2026-10-04T10:00:00Z", trait_id: "T01", score: 0.65, confidence: 0.64 },
  { decision_id: "SYN-003", observed_local_date: "2026-10-04", observed_at: "2026-10-04T10:00:00Z", trait_id: "T02", score: 0.57, confidence: 0.58 },
  { decision_id: "SYN-003", observed_local_date: "2026-10-04", observed_at: "2026-10-04T10:00:00Z", trait_id: "T04", score: 0.71, confidence: 0.63 },
  { decision_id: "SYN-004", observed_local_date: "2026-11-22", observed_at: "2026-11-22T10:00:00Z", trait_id: "T01", score: 0.68, confidence: 0.7 },
  { decision_id: "SYN-004", observed_local_date: "2026-11-22", observed_at: "2026-11-22T10:00:00Z", trait_id: "T02", score: 0.54, confidence: 0.6 },
  { decision_id: "SYN-004", observed_local_date: "2026-11-22", observed_at: "2026-11-22T10:00:00Z", trait_id: "T04", score: 0.73, confidence: 0.7 },
];

const CHART_WIDTH = 760;
const CHART_HEIGHT = 300;
const PADDING = { top: 20, right: 32, bottom: 44, left: 48 };
const PLOT_WIDTH = CHART_WIDTH - PADDING.left - PADDING.right;
const PLOT_HEIGHT = CHART_HEIGHT - PADDING.top - PADDING.bottom;
const Y_TICKS = [0, 0.25, 0.5, 0.75, 1];

interface PlottedPoint {
  key: string;
  entry: HistoryEntry;
  timestamp: number;
  score: number;
  x: number;
  y: number;
}

export interface TraitTimelineProps {
  entries?: HistoryEntry[];
  initialPeriod?: HistoryPeriod;
  isSynthetic?: boolean;
  allowSyntheticPreview?: boolean;
  flush?: boolean;
}

function getAuthHeaders(): Record<string, string> | undefined {
  const token =
    localStorage.getItem("access_token") ?? localStorage.getItem("token");
  return token ? { Authorization: `Bearer ${token}` } : undefined;
}

function getDecisionDateKey(entry: HistoryEntry): string {
  // The API sends the day the person was in; the UTC date is only the fallback
  // for rows stored before the zone was kept.
  return decisionDayKey(entry.observed_local_date, entry.observed_at);
}

function formatAxisDate(entry: HistoryEntry, period: HistoryPeriod): string {
  return formatDecisionDay(
    entry.observed_local_date,
    entry.observed_at,
    period === "30d"
      ? { month: "short", day: "numeric" }
      : { year: "2-digit", month: "short", day: "numeric" },
  );
}

function formatFullDate(entry: {
  observed_local_date?: string | null;
  observed_at: string;
}): string {
  return formatDecisionDay(entry.observed_local_date, entry.observed_at);
}

function clampUnit(value: number): number {
  return Math.max(0, Math.min(1, value));
}

function filterByPeriod(
  items: HistoryEntry[],
  period: HistoryPeriod,
): HistoryEntry[] {
  if (period === "all") return items;
  const days = period === "30d" ? 30 : period === "90d" ? 90 : 365;
  const cutoff = Date.now() - days * 24 * 60 * 60 * 1000;
  return items.filter((item) => {
    const ts = Date.parse(item.observed_at);
    return !Number.isNaN(ts) && ts >= cutoff;
  });
}

export function TraitTimeline({
  entries: externalEntries,
  initialPeriod = "all",
  isSynthetic = false,
  allowSyntheticPreview = Boolean(import.meta.env.VITE_SHOW_SYNTHETIC_PREVIEW),
  flush = false,
}: TraitTimelineProps) {
  const [period, setPeriod] = useState<HistoryPeriod>(initialPeriod);
  const [fetchedEntries, setFetchedEntries] = useState<HistoryEntry[]>([]);
  // The list of every data point lives behind a button: it grows with every
  // session, so it does not belong on the page by default.
  const [showDataPoints, setShowDataPoints] = useState(false);
  // Decision id to the decision the person would recognise: its name and date.
  const [decisions, setDecisions] = useState<Record<string, { name: string; date: string }>>({});
  const [loading, setLoading] = useState(!externalEntries);
  const [error, setError] = useState<string | null>(null);
  const [previewSynthetic, setPreviewSynthetic] = useState(false);
  const [activePoint, setActivePoint] = useState<PlottedPoint | null>(null);
  const [visibleTraits, setVisibleTraits] = useState<Record<TraitId, boolean>>({
    T01: true,
    T02: true,
    T03: true,
    T04: true,
    T05: true,
    T06: true,
  });

  const loadHistory = useCallback(async (selectedPeriod: HistoryPeriod) => {
    setLoading(true);
    setError(null);

    try {
      const { data, error: apiError } = await api.GET("/profile/history", {
        params: { query: { period: selectedPeriod } },
        headers: getAuthHeaders(),
      });

      if (apiError || !data) {
        setError("Failed to load trait timeline history.");
        return;
      }

      setFetchedEntries(data.entries);
    } catch {
      setError("We could not reach the server. Check your connection.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (externalEntries || previewSynthetic) {
      setLoading(false);
      setError(null);
      return;
    }

    let active = true;

    async function init() {
      setLoading(true);
      setError(null);

      try {
        const { data, error: apiError } = await api.GET("/profile/history", {
          params: { query: { period } },
          headers: getAuthHeaders(),
        });

        if (!active) return;

        if (apiError || !data) {
          setError("Failed to load trait timeline history.");
          return;
        }

        setFetchedEntries(data.entries);
      } catch {
        if (active) {
          setError("We could not reach the server. Check your connection.");
        }
      } finally {
        if (active) setLoading(false);
      }
    }

    init();
    return () => {
      active = false;
    };
  }, [externalEntries, period, previewSynthetic]);

  useEffect(() => {
    let cancelled = false;

    async function loadDecisions() {
      const { data } = await api.GET("/sessions", {});
      if (cancelled || !data) return;

      const byId: Record<string, { name: string; date: string }> = {};
      for (const session of data.sessions) {
        byId[session.decision_id] = {
          name: session.name || "Untitled decision",
          date: session.decision_date,
        };
      }
      setDecisions(byId);
    }

    void loadDecisions();

    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (!showDataPoints) return;

    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") setShowDataPoints(false);
    }

    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [showDataPoints]);

  const rawEntries = useMemo(() => {
    if (previewSynthetic) {
      return filterByPeriod(SYNTHETIC_PREVIEW_ENTRIES, period);
    }
    if (externalEntries) {
      return filterByPeriod(externalEntries, period);
    }
    return fetchedEntries;
  }, [externalEntries, fetchedEntries, period, previewSynthetic]);

  const showingSyntheticData = useMemo(() => {
    if (isSynthetic || previewSynthetic) return true;
    return rawEntries.some((entry) =>
      entry.decision_id?.toLowerCase().startsWith("syn"),
    );
  }, [isSynthetic, previewSynthetic, rawEntries]);

  const validEntries = useMemo(() => {
    return rawEntries
      .filter(
        (entry): entry is HistoryEntry & { score: number } =>
          typeof entry.score === "number" &&
          !Number.isNaN(Date.parse(entry.observed_at)),
      )
      .sort((a, b) => Date.parse(a.observed_at) - Date.parse(b.observed_at));
  }, [rawEntries]);

  /** One row per decision: what it was called, when, and the traits it fed. */
  const decisionRows = useMemo(() => {
    const rows = new Map<
      string,
      {
        id: string;
        observedAt: string;
        observedLocalDate?: string | null;
        traits: Array<{ traitId: TraitId; score: number }>;
      }
    >();

    for (const entry of validEntries) {
      const id = entry.decision_id || entry.observed_at;
      const row = rows.get(id) ?? {
        id,
        observedAt: entry.observed_at,
        observedLocalDate: entry.observed_local_date,
        traits: [],
      };
      row.traits.push({ traitId: entry.trait_id, score: clampUnit(entry.score) });
      rows.set(id, row);
    }

    return [...rows.values()].sort(
      (a, b) => Date.parse(a.observedAt) - Date.parse(b.observedAt),
    );
  }, [validEntries]);

  const distinctDateCount = useMemo(() => {
    const dates = new Set(
      validEntries.map((entry) => getDecisionDateKey(entry)),
    );
    return dates.size;
  }, [validEntries]);

  const presentTraits = useMemo(() => {
    const set = new Set<TraitId>(validEntries.map((entry) => entry.trait_id));
    return ALL_TRAITS.filter((traitId) => set.has(traitId));
  }, [validEntries]);

  const { seriesByTrait, xTicks, visibleDateCount } = useMemo(() => {
    const visibleValid = validEntries.filter(
      (entry) => visibleTraits[entry.trait_id],
    );

    const visibleDates = new Set(
      visibleValid.map((entry) => getDecisionDateKey(entry)),
    );

    if (visibleValid.length === 0) {
      return {
        seriesByTrait: {} as Partial<Record<TraitId, PlottedPoint[]>>,
        xTicks: [] as Array<{ x: number; label: string }>,
        visibleDateCount: 0,
      };
    }

    const timestamps = visibleValid.map((entry) => Date.parse(entry.observed_at));
    const minTs = Math.min(...timestamps);
    const maxTs = Math.max(...timestamps);
    const span = maxTs - minTs;

    const getX = (ts: number): number => {
      if (span === 0) return PADDING.left + PLOT_WIDTH / 2;
      return PADDING.left + ((ts - minTs) / span) * PLOT_WIDTH;
    };

    const getY = (score: number): number => {
      const normalized = clampUnit(score);
      return PADDING.top + (1 - normalized) * PLOT_HEIGHT;
    };

    const grouped: Partial<Record<TraitId, PlottedPoint[]>> = {};

    visibleValid.forEach((entry, idx) => {
      const ts = Date.parse(entry.observed_at);
      const point: PlottedPoint = {
        key: `${entry.trait_id}-${entry.decision_id ?? "none"}-${entry.observed_at}-${idx}`,
        entry,
        timestamp: ts,
        score: entry.score,
        x: getX(ts),
        y: getY(entry.score),
      };

      const existing = grouped[entry.trait_id] ?? [];
      existing.push(point);
      grouped[entry.trait_id] = existing;
    });

    // A tick is labelled with the local day of the decision nearest to it, so
    // the axis says the same day the point's own label says.
    const nearestEntry = (ts: number): HistoryEntry =>
      visibleValid.reduce((best, entry) =>
        Math.abs(Date.parse(entry.observed_at) - ts) <
        Math.abs(Date.parse(best.observed_at) - ts)
          ? entry
          : best,
      );

    const uniqueTicks: Array<{ x: number; label: string }> = [];
    if (span === 0) {
      uniqueTicks.push({
        x: PADDING.left + PLOT_WIDTH / 2,
        label: formatAxisDate(nearestEntry(minTs), period),
      });
    } else {
      const tickCount = 4;
      for (let i = 0; i < tickCount; i += 1) {
        const ts = minTs + (span * i) / (tickCount - 1);
        uniqueTicks.push({
          x: getX(ts),
          label: formatAxisDate(nearestEntry(ts), period),
        });
      }
    }

    return {
      seriesByTrait: grouped,
      xTicks: uniqueTicks,
      visibleDateCount: visibleDates.size,
    };
  }, [period, validEntries, visibleTraits]);

  function toggleTrait(traitId: TraitId) {
    setVisibleTraits((prev) => ({ ...prev, [traitId]: !prev[traitId] }));
  }

  const dataPointsControl = (
    <>
<div className="flex flex-wrap items-center gap-3">
  <Button
    type="button"
    size="sm"
    variant="outline"
    onClick={() => setShowDataPoints(true)}
  >
    {decisionRows.length === 1
      ? "Show the decision behind these numbers"
      : `Show the ${decisionRows.length} decisions behind these numbers`}
  </Button>
  <span className="text-xs text-[var(--dm-ink-2)]">
    One row each, with the traits it fed.
  </span>
</div>

{showDataPoints &&
  createPortal(
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/45 p-4"
    onClick={() => setShowDataPoints(false)}
    role="presentation"
  >
    <div
      aria-label="Trait data points"
      aria-modal="true"
      className="flex max-h-[80vh] w-full max-w-3xl flex-col overflow-hidden rounded-3xl border border-[var(--dm-line)] dm-surface shadow-2xl"
      onClick={(event) => event.stopPropagation()}
      role="dialog"
    >
      <div className="flex items-center justify-between gap-3 border-b border-[var(--dm-line)] px-5 py-4">
        <div>
          <h3 className="text-sm font-semibold text-[var(--dm-ink)]">
            The decisions behind these numbers
          </h3>
          <p className="mt-0.5 text-xs text-[var(--dm-ink-2)]">
            {decisionRows.length}{" "}
            {decisionRows.length === 1 ? "decision" : "decisions"},
            oldest first. Each row is that decision's own reading of
            the traits it spoke to; the score beside a trait in the
            rail averages every decision behind it.
          </p>
        </div>

        <button
          aria-label="Close"
          className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border border-[var(--dm-line)] text-[var(--dm-ink-2)] transition hover:bg-[var(--dm-surface-2)] hover:text-[var(--dm-ink)]"
          onClick={() => setShowDataPoints(false)}
          type="button"
        >
          ✕
        </button>
      </div>

      <div className="overflow-y-auto px-2 py-2">
        <ul className="divide-y divide-[var(--dm-line)]">
  {decisionRows.map((row) => {
    const known = decisions[row.id];

    return (
      <li
        className="px-4 py-3 text-xs text-[var(--dm-ink-2)]"
        key={row.id}
      >
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <span className="text-sm font-semibold text-[var(--dm-ink)]">
            {known?.name ?? "A decision from this period"}
          </span>
          <span>
            {formatFullDate({
              observed_local_date: row.observedLocalDate,
              observed_at: row.observedAt,
            })}
          </span>
        </div>

        <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1">
          {row.traits.map((trait) => (
            <span className="inline-flex items-center gap-1.5" key={trait.traitId}>
              <span
                className={`h-2 w-2 rounded-full ${TRAIT_STYLES[trait.traitId].dot}`}
              />
              <span className="text-[var(--dm-ink)]">
                {traitName(trait.traitId)}
              </span>
              <strong className="text-[var(--dm-ink)]">
                {Math.round(trait.score * 100)}%
              </strong>
            </span>
          ))}
        </div>
      </li>
    );
  })}
        </ul>
        </div>
      </div>
    </div>,
    document.body,
  )}
    </>
  );

  return (
    <section
      aria-label="Trait score timeline"
      className={
        flush
          ? ""
          : "rounded-2xl border border-[var(--dm-line)] dm-surface p-4 shadow-sm sm:p-6"
      }
    >
      <div
        className={
          flush
            ? "flex flex-wrap items-center justify-end gap-2"
            : "flex flex-col gap-4 border-b border-[var(--dm-line)] pb-4 sm:flex-row sm:items-start sm:justify-between"
        }
      >
        <div className={flush ? "hidden" : ""}>
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-lg font-semibold text-[var(--dm-ink)]">
              Trait Timeline
            </h2>
            {showingSyntheticData && (
              <span className="rounded-full border border-amber-300 dark:border-amber-400/40 bg-amber-100 dark:bg-amber-500/20 px-2.5 py-0.5 text-xs font-semibold uppercase tracking-wide text-amber-900 dark:text-amber-100">
                Synthetic Data
              </span>
            )}
          </div>
          <p className="mt-1 text-xs text-[var(--dm-ink-2)]">
            Trait score evolution plotted by decision date (not approval date).
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div
            role="group"
            aria-label="Timeline period"
            className="inline-flex flex-wrap rounded-2xl border border-[var(--dm-line)] bg-[var(--dm-surface-2)] p-0.5"
          >
            {PERIOD_OPTIONS.map((opt) => {
              const isSelected = period === opt.value;
              return (
                <button
                  key={opt.value}
                  type="button"
                  onClick={() => {
                    setPeriod(opt.value);
                    setActivePoint(null);
                  }}
                  className={`rounded-md px-2.5 py-1 text-xs font-medium transition ${
                    isSelected
                      ? "bg-[var(--dm-primary)] text-white shadow-sm"
                      : "text-[var(--dm-ink-2)] hover:text-[var(--dm-ink)]"
                  }`}
                >
                  {opt.label}
                </button>
              );
            })}
          </div>

          {!externalEntries && allowSyntheticPreview && (
            <Button
              type="button"
              size="sm"
              variant="outline"
              onClick={() => {
                setPreviewSynthetic((prev) => !prev);
                setActivePoint(null);
              }}
            >
              {previewSynthetic ? "Use live data" : "Preview synthetic"}
            </Button>
          )}
        </div>
      </div>

      {showingSyntheticData && (
        <div
          role="status"
          className="mt-4 rounded-md border border-amber-300 dark:border-amber-400/40 bg-amber-50 dark:bg-amber-500/15 px-4 py-2.5 text-xs text-amber-950 dark:text-amber-100"
        >
          <strong className="font-semibold">Synthetic data notice:</strong>{" "}
          This timeline displays simulated demonstration entries rather than
          recorded user decisions.
        </div>
      )}

      {loading ? (
        <p className="mt-6 text-sm text-[var(--dm-ink-2)]">Loading trait timeline...</p>
      ) : error ? (
        <div className="mt-6 flex flex-col items-start gap-3 rounded-2xl border border-rose-200 dark:border-rose-400/40 bg-rose-50 dark:bg-rose-500/15 p-4 text-sm text-rose-800 dark:text-rose-200 sm:flex-row sm:items-center sm:justify-between">
          <span>{error}</span>
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={() => loadHistory(period)}
          >
            Try again
          </Button>
        </div>
      ) : validEntries.length === 0 ? (
        <div className="mt-6 rounded-2xl border border-dashed border-[var(--dm-line)] p-8 text-center text-sm text-[var(--dm-ink-2)]">
          No trait history recorded for this period yet.
        </div>
      ) : distinctDateCount < MIN_DATES_FOR_TREND ? (
        <div className="mt-6 space-y-4">
          <div className="rounded-2xl border border-dashed border-[var(--dm-line)] bg-[var(--dm-surface-2)] p-6 text-center">
            <p className="text-sm font-medium text-[var(--dm-ink)]">
              Not enough decisions yet to draw a trend
            </p>
            <p className="mt-1 text-xs text-[var(--dm-ink-2)]">
              Record decisions on at least {MIN_DATES_FOR_TREND} different dates
              to visualize your trait evolution ({distinctDateCount} of{" "}
              {MIN_DATES_FOR_TREND} dates recorded).
            </p>
          </div>

          {dataPointsControl}

          <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-[var(--dm-line)] bg-[var(--dm-surface-2)] px-4 py-2.5 text-xs text-[var(--dm-ink-2)]">
            <span>
              {distinctDateCount} decision{" "}
              {distinctDateCount === 1 ? "date" : "dates"} recorded
            </span>
            <span>
              {validEntries.length}{" "}
              {validEntries.length === 1 ? "data point" : "data points"}
            </span>
          </div>
        </div>
      ) : (
        <div className="mt-5 space-y-4">
          <div className="flex flex-wrap items-center gap-2">
            {ALL_TRAITS.map((traitId) => {
              const hasData = presentTraits.includes(traitId);
              const isVisible = visibleTraits[traitId];
              const style = TRAIT_STYLES[traitId];

              return (
                <button
                  key={traitId}
                  type="button"
                  disabled={!hasData}
                  onClick={() => toggleTrait(traitId)}
                  className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium transition ${
                    !hasData
                      ? "cursor-not-allowed border-dashed border-[var(--dm-line)] bg-[var(--dm-surface-2)] text-[var(--dm-ink-2)]/70"
                      : isVisible
                        ? style.pillActive
                        : "border-[var(--dm-line)] dm-surface text-[var(--dm-ink-2)] hover:bg-[var(--dm-surface-2)]"
                  }`}
                >
                  <span
                    className={`h-2 w-2 rounded-full ${
                      !hasData
                        ? "bg-[var(--dm-surface-2)]"
                        : isVisible
                          ? "dm-surface"
                          : style.dot
                    }`}
                  />
                  {traitName(traitId)}
                </button>
              );
            })}
          </div>

          {visibleDateCount < MIN_DATES_FOR_TREND ? (
            <div className="rounded-2xl border border-dashed border-[var(--dm-line)] bg-[var(--dm-surface-2)] p-6 text-center text-xs text-[var(--dm-ink-2)]">
              Not enough decisions yet to draw a trend for the currently
              selected traits. Enable additional traits above to view the chart.
            </div>
          ) : (
            <div className="w-full">
              <svg
                viewBox={`0 0 ${CHART_WIDTH} ${CHART_HEIGHT}`}
                className="h-auto w-full"
                role="img"
                aria-label="Line chart of trait scores over decision dates"
              >
                <defs>
                  {ALL_TRAITS.map((traitId) => (
                    <linearGradient
                      id={`area-${traitId}`}
                      key={traitId}
                      x1="0"
                      x2="0"
                      y1="0"
                      y2="1"
                    >
                      <stop
                        offset="0%"
                        stopColor={TRAIT_STYLES[traitId].stroke}
                        stopOpacity="0.55"
                      />
                      <stop
                        offset="100%"
                        stopColor={TRAIT_STYLES[traitId].stroke}
                        stopOpacity="0"
                      />
                    </linearGradient>
                  ))}
                </defs>
                {Y_TICKS.map((tick) => {
                  const y = PADDING.top + (1 - tick) * PLOT_HEIGHT;
                  return (
                    <g key={tick}>
                      <line
                        x1={PADDING.left}
                        y1={y}
                        x2={CHART_WIDTH - PADDING.right}
                        y2={y}
                        stroke="var(--dm-line)"
                        strokeDasharray={tick === 0 ? undefined : "4 4"}
                      />
                      <text
                        x={PADDING.left - 10}
                        y={y + 4}
                        textAnchor="end"
                        className="fill-[var(--dm-ink-2)] text-[12px]"
                      >
                        {Math.round(tick * 100)}%
                      </text>
                    </g>
                  );
                })}

                {xTicks.map((tick, idx) => {
                  const anchor =
                    xTicks.length === 1
                      ? "middle"
                      : idx === 0
                        ? "start"
                        : idx === xTicks.length - 1
                          ? "end"
                          : "middle";

                  return (
                    <text
                      key={`${tick.label}-${idx}`}
                      x={tick.x}
                      y={CHART_HEIGHT - 12}
                      textAnchor={anchor}
                      className="fill-[var(--dm-ink-2)] text-[12px]"
                    >
                      {tick.label}
                    </text>
                  );
                })}

                {ALL_TRAITS.map((traitId) => {
                  const points = seriesByTrait[traitId];
                  if (!points || points.length === 0) return null;
                  const stroke = TRAIT_STYLES[traitId].stroke;
                  const polylinePoints = points
                    .map((pt) => `${pt.x},${pt.y}`)
                    .join(" ");

                  const baseY = PADDING.top + PLOT_HEIGHT;
                  const areaPath = `M ${points[0].x},${baseY} ${points
                    .map((pt) => `L ${pt.x},${pt.y}`)
                    .join(" ")} L ${points[points.length - 1].x},${baseY} Z`;

                  return (
                    <g key={traitId}>
                      {points.length > 1 && (
                        <path d={areaPath} fill={`url(#area-${traitId})`} opacity={0.16} />
                      )}
                      {points.length > 1 && (
                        <polyline
                          fill="none"
                          stroke={stroke}
                          strokeWidth={2.25}
                          strokeLinecap="round"
                          strokeLinejoin="round"
                          points={polylinePoints}
                        />
                      )}
                      {points.map((pt) => {
                        const isActive = activePoint?.key === pt.key;
                        return (
                          <circle
                            key={pt.key}
                            cx={pt.x}
                            cy={pt.y}
                            r={isActive ? 6 : 4.5}
                            fill={stroke}
                            stroke="var(--dm-surface-solid)"
                            strokeWidth={2}
                            tabIndex={0}
                            className="cursor-pointer outline-none"
                            onMouseEnter={() => setActivePoint(pt)}
                            onFocus={() => setActivePoint(pt)}
                            onClick={() => setActivePoint(pt)}
                          >
                            <title>
                              {`${traitName(pt.entry.trait_id)}: ${percent(pt.score)} reading on ${formatFullDate(pt.entry)}, ${percent(pt.entry.confidence)} confidence`}
                            </title>
                          </circle>
                        );
                      })}
                    </g>
                  );
                })}
              </svg>
            </div>
          )}

          <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-[var(--dm-line)] bg-[var(--dm-surface-2)] px-4 py-2.5 text-xs text-[var(--dm-ink-2)]">
            {activePoint ? (
              <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
                <span className="font-semibold text-[var(--dm-ink)]">
                  {traitName(activePoint.entry.trait_id)}
                </span>
                <span>
                  This decision's reading:{" "}
                  <strong className="text-[var(--dm-ink)]">
                    {percent(activePoint.score)}
                  </strong>
                </span>
                <span>
                  <strong className="text-[var(--dm-ink)]">
                    {percent(activePoint.entry.confidence)}
                  </strong>{" "}
                  confidence
                </span>
                <span>
                  Decision date:{" "}
                  <strong className="text-[var(--dm-ink)]">
                    {formatFullDate(activePoint.entry)}
                  </strong>
                </span>
                {activePoint.entry.decision_id &&
                  decisions[activePoint.entry.decision_id] && (
                    <span className="text-[var(--dm-ink-2)]">
                      {decisions[activePoint.entry.decision_id].name}
                    </span>
                  )}
              </div>
            ) : (
              <span>
                Hover or click any point on the chart to inspect score,
                confidence, and decision date.
              </span>
            )}
            <span className="text-[var(--dm-ink-2)]">
              {validEntries.length}{" "}
              {validEntries.length === 1 ? "data point" : "data points"}
            </span>
          </div>
          {dataPointsControl}
        </div>
      )}
    </section>
  );
}

export default TraitTimeline;