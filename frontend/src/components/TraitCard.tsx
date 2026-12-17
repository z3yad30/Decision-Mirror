import type { ReactNode } from "react";
import type { components } from "../api/schema";

export type TraitProfile = components["schemas"]["TraitProfile"];
export type T06Profile = components["schemas"]["T06Profile"];
export type T06State = components["schemas"]["T06State"];
export type ProfileTrait = TraitProfile | T06Profile;

function isT06(trait: ProfileTrait): trait is T06Profile {
  return trait.trait_id === "T06";
}

function clampPercent(value: number): number {
  return Math.max(0, Math.min(100, Math.round(value * 100)));
}

function tierBadgeClasses(tier: T06State["tier"]): string {
  switch (tier) {
    case "strong":
      return "border-indigo-200 bg-indigo-100 text-indigo-800";
    case "moderate":
      return "border-sky-200 bg-sky-100 text-sky-800";
    default:
      return "border-[var(--dm-line)] bg-[var(--dm-surface-2)] text-[var(--dm-ink-2)]";
  }
}

interface TraitCardProps {
  trait: ProfileTrait;
  children?: ReactNode;
}

export function TraitCard({ trait, children }: TraitCardProps) {
  if (isT06(trait)) {
    return (
      <article
        data-trait-id={trait.trait_id}
        className="flex flex-col justify-between rounded-2xl border border-[var(--dm-line)] dm-surface p-5 shadow-sm"
      >
        <div>
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-base font-semibold text-[var(--dm-ink)]">
              {trait.trait_id}
            </h3>
            <span className="text-xs text-[var(--dm-ink-2)]">
              Self-consistency per trait
            </span>
          </div>

          <ul className="mt-4 divide-y divide-[var(--dm-line)]">
            {trait.states.map((state) => (
              <li
                key={state.trait_id}
                data-t06-trait={state.trait_id}
                className="flex flex-wrap items-center justify-between gap-x-2 gap-y-1 py-2"
              >
                <span className="text-sm font-medium text-[var(--dm-ink-2)]">
                  {state.trait_id}
                </span>
                <span className="flex flex-wrap items-center justify-end gap-1.5">
                  {typeof state.value === "number" && (
                    <span className="text-sm font-semibold text-[var(--dm-ink)]">
                      {state.value.toFixed(2)}
                    </span>
                  )}
                  {state.tier === "hidden" ? (
                    <span className="whitespace-nowrap text-xs text-[var(--dm-ink-2)]">
                      Not enough decisions yet
                    </span>
                  ) : (
                    <span
                      className={`rounded-full border px-2.5 py-0.5 text-xs font-medium capitalize ${tierBadgeClasses(state.tier)}`}
                    >
                      {state.tier}
                    </span>
                  )}
                  <span className="whitespace-nowrap text-xs text-[var(--dm-ink-2)]">
                    {state.usable_count} usable
                  </span>
                  {state.shift_flag && (
                    <span className="whitespace-nowrap rounded-full border border-amber-200 dark:border-amber-400/40 bg-amber-100 dark:bg-amber-500/20 px-2 py-0.5 text-xs font-medium text-amber-800 dark:text-amber-200">
                      Shift
                    </span>
                  )}
                </span>
              </li>
            ))}
          </ul>
        </div>

        {children && <div className="mt-4 border-t border-[var(--dm-line)] pt-3">{children}</div>}
      </article>
    );
  }

  // The card decides from the score and the confidence only. A quiz-only trait
  // has a score and no confidence: it is shown as an initial value.
  const hasScore = typeof trait.score === "number";
  const hasConfidence = typeof trait.confidence === "number";
  const isQuizOnly = hasScore && !hasConfidence;
  const scorePct =
    typeof trait.score === "number" ? clampPercent(trait.score) : null;
  const confidencePct =
    typeof trait.confidence === "number"
      ? clampPercent(trait.confidence)
      : null;
  const obsCount =
    typeof trait.n_observations_used === "number"
      ? trait.n_observations_used
      : null;

  return (
    <article
      data-trait-id={trait.trait_id}
      className="flex flex-col justify-between rounded-2xl border border-[var(--dm-line)] dm-surface p-5 shadow-sm"
    >
      <div>
        <div className="flex items-center justify-between gap-2">
          <h3 className="text-base font-semibold text-[var(--dm-ink)]">
            {trait.trait_id}
          </h3>
          {trait.status && (
            <span
              className={`rounded-full border px-2.5 py-0.5 text-xs font-medium capitalize ${
                trait.status === "sufficient" && trait.confidence !== null
                  ? "border-emerald-200 dark:border-emerald-400/40 bg-emerald-50 dark:bg-emerald-500/15 text-emerald-700"
                  : "border-[var(--dm-line)] bg-[var(--dm-surface-2)] text-[var(--dm-ink-2)]"
              }`}
            >
              {trait.status}
            </span>
          )}
        </div>

        {!hasScore ? (
          <div className="mt-4 rounded-md border border-dashed border-[var(--dm-line)] bg-[var(--dm-surface-2)] px-3 py-4 text-center">
            <p className="text-sm font-medium text-[var(--dm-ink-2)]">
              Not enough decisions yet
            </p>
            {obsCount !== null && (
              <p className="mt-1 text-xs text-[var(--dm-ink-2)]">
                {obsCount} {obsCount === 1 ? "observation" : "observations"}{" "}
                recorded
              </p>
            )}
          </div>
        ) : (
          <div className="mt-4 space-y-3">
            <div>
              <div className="flex items-baseline justify-between">
                <span className="text-xs font-medium uppercase tracking-wider text-[var(--dm-ink-2)]">
                  Score
                </span>
                <span className="text-lg font-bold text-[var(--dm-ink)]">
                  {scorePct !== null ? `${scorePct}%` : "—"}
                  {typeof trait.score === "number" && (
                    <span className="ml-1.5 text-xs font-normal text-[var(--dm-ink-2)]">
                      ({trait.score.toFixed(2)})
                    </span>
                  )}
                </span>
              </div>
              <div className="mt-1.5 h-2 w-full overflow-hidden rounded-full bg-[var(--dm-surface-2)]">
                <div
                  className="h-full rounded-full bg-[var(--dm-primary)] transition-all"
                  style={{ width: `${scorePct ?? 0}%` }}
                />
              </div>
              {isQuizOnly && (
                <p className="mt-2 text-xs text-[var(--dm-ink-2)]">
                  Initial value from the quiz
                </p>
              )}
            </div>

            <div className="flex items-center justify-between border-t border-[var(--dm-line)] pt-3 text-xs text-[var(--dm-ink-2)]">
              <span>
                Confidence:{" "}
                <strong className="font-semibold text-[var(--dm-ink)]">
                  {confidencePct !== null
                    ? `${confidencePct}%`
                    : "Not enough decisions yet"}
                </strong>
              </span>
              {obsCount !== null && (
                <span className="text-[var(--dm-ink-2)]">
                  {obsCount} {obsCount === 1 ? "observation" : "observations"}
                </span>
              )}
            </div>
          </div>
        )}
      </div>

      {children && <div className="mt-4 border-t border-[var(--dm-line)] pt-3">{children}</div>}
    </article>
  );
}

export default TraitCard;