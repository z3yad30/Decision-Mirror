/**
 * The day a decision belongs to, as the person lived it.
 *
 * The API sends the day the person was in (`local_date`, `observed_local_date`)
 * as `YYYY-MM-DD`, computed once from the zone they opened the session in. It
 * sends the instant separately (`observed_at`) for anything that plots time.
 *
 * A `YYYY-MM-DD` string is built from its parts, never through
 * `new Date("2026-12-01")`: that form is read as UTC midnight, which is the
 * previous day for everyone west of UTC.
 */

export function parseDecisionDay(day: string | null | undefined): Date | null {
  if (!day) return null;
  const parts = /^(\d{4})-(\d{2})-(\d{2})$/.exec(day.trim());
  if (!parts) return null;
  return new Date(Number(parts[1]), Number(parts[2]) - 1, Number(parts[3]));
}

/** The UTC date of an instant, used only when the API sent no local day. */
function utcDayOf(isoString: string | null | undefined): string | null {
  if (!isoString) return null;
  const parsed = new Date(isoString);
  if (Number.isNaN(parsed.getTime())) return null;
  return parsed.toISOString().slice(0, 10);
}

/** The key a day is grouped by: the local day, else the UTC one. */
export function decisionDayKey(
  localDate: string | null | undefined,
  observedAt: string | null | undefined,
): string {
  if (localDate) return localDate;
  return utcDayOf(observedAt) ?? "";
}

/** The day a decision belongs to, ready to show. */
export function formatDecisionDay(
  localDate: string | null | undefined,
  observedAt: string | null | undefined,
  options: Intl.DateTimeFormatOptions = {
    year: "numeric",
    month: "short",
    day: "numeric",
  },
): string {
  const day = parseDecisionDay(localDate);
  if (day) return day.toLocaleDateString(undefined, options);
  const parsed = observedAt ? new Date(observedAt) : null;
  if (parsed && !Number.isNaN(parsed.getTime())) {
    return parsed.toLocaleDateString(undefined, options);
  }
  return "";
}
