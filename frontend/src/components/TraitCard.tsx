import type { ReactNode } from "react";
import type { components } from "../api/schema";

export type TraitProfile = components["schemas"]["TraitProfile"];
export type T06Profile = components["schemas"]["T06Profile"];
export type ProfileTrait = TraitProfile | T06Profile;

function isT06(trait: ProfileTrait): trait is T06Profile {
  return trait.trait_id === "T06";
}

function clampPercent(value: number): number {
  return Math.max(0, Math.min(100, Math.round(value * 100)));
}

function tierBadgeClasses(tier: T06Profile["tier"]): string {
  switch (tier) {
    case "strong":
      return "border-indigo-200 bg-indigo-100 text-indigo-800";
    case "moderate":
      return "border-sky-200 bg-sky-100 text-sky-800";
    default:
      return "border-slate-200 bg-slate-100 text-slate-600";
  }
}

interface TraitCardProps {
  trait: ProfileTrait;
  children?: ReactNode;
}

export function TraitCard({ trait, children }: TraitCardProps) {
  if (isT06(trait)) {
    const isHiddenOrInsufficient =
      trait.tier === "hidden" || trait.confidence === null;
    const scorePct =
      typeof trait.score === "number" ? clampPercent(trait.score) : null;
    const confidencePct =
      trait.confidence !== null ? clampPercent(trait.confidence) : null;

    return (
      <article
        data-trait-id={trait.trait_id}
        className="flex flex-col justify-between rounded-lg border border-slate-200 bg-white p-5 shadow-sm"
      >
        <div>
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-base font-semibold text-slate-900">
              {trait.trait_id}
            </h3>
            <div className="flex items-center gap-1.5">
              {!isHiddenOrInsufficient && (
                <span
                  className={`rounded-full border px-2.5 py-0.5 text-xs font-medium capitalize ${tierBadgeClasses(trait.tier)}`}
                >
                  {trait.tier}
                </span>
              )}
              {trait.shift_flag && (
                <span className="rounded-full border border-amber-200 bg-amber-100 px-2 py-0.5 text-xs font-medium text-amber-800">
                  Shift detected
                </span>
              )}
            </div>
          </div>

          {isHiddenOrInsufficient ? (
            <div className="mt-4 rounded-md border border-dashed border-slate-200 bg-slate-50 px-3 py-4 text-center">
              <p className="text-sm font-medium text-slate-600">
                Not enough decisions yet
              </p>
              <p className="mt-1 text-xs text-slate-400">
                {trait.usable_count} usable{" "}
                {trait.usable_count === 1 ? "observation" : "observations"}
              </p>
            </div>
          ) : (
            <div className="mt-4 space-y-3">
              <div>
                <div className="flex items-baseline justify-between">
                  <span className="text-xs font-medium uppercase tracking-wider text-slate-500">
                    Score
                  </span>
                  <span className="text-lg font-bold text-slate-900">
                    {scorePct !== null ? `${scorePct}%` : "—"}
                    {typeof trait.score === "number" && (
                      <span className="ml-1.5 text-xs font-normal text-slate-400">
                        ({trait.score.toFixed(2)})
                      </span>
                    )}
                  </span>
                </div>
                <div className="mt-1.5 h-2 w-full overflow-hidden rounded-full bg-slate-100">
                  <div
                    className="h-full rounded-full bg-indigo-600 transition-all"
                    style={{ width: `${scorePct ?? 0}%` }}
                  />
                </div>
              </div>

              <div className="flex items-center justify-between border-t border-slate-100 pt-3 text-xs text-slate-600">
                <span>
                  Confidence:{" "}
                  <strong className="font-semibold text-slate-900">
                    {confidencePct !== null ? `${confidencePct}%` : "—"}
                  </strong>
                </span>
                <span className="text-slate-400">
                  {trait.usable_count} usable{" "}
                  {trait.usable_count === 1 ? "decision" : "decisions"}
                </span>
              </div>
            </div>
          )}
        </div>

        {children && <div className="mt-4 border-t border-slate-100 pt-3">{children}</div>}
      </article>
    );
  }

  const isInsufficient =
    trait.confidence === null || trait.status === "insufficient";
  const scorePct =
    typeof trait.score === "number" ? clampPercent(trait.score) : null;
  const confidencePct =
    trait.confidence !== null ? clampPercent(trait.confidence) : null;
  const obsCount =
    typeof trait.n_observations_used === "number"
      ? trait.n_observations_used
      : null;

  return (
    <article
      data-trait-id={trait.trait_id}
      className="flex flex-col justify-between rounded-lg border border-slate-200 bg-white p-5 shadow-sm"
    >
      <div>
        <div className="flex items-center justify-between gap-2">
          <h3 className="text-base font-semibold text-slate-900">
            {trait.trait_id}
          </h3>
          {trait.status && (
            <span
              className={`rounded-full border px-2.5 py-0.5 text-xs font-medium capitalize ${
                trait.status === "sufficient" && trait.confidence !== null
                  ? "border-emerald-200 bg-emerald-50 text-emerald-700"
                  : "border-slate-200 bg-slate-100 text-slate-600"
              }`}
            >
              {trait.status}
            </span>
          )}
        </div>

        {isInsufficient ? (
          <div className="mt-4 rounded-md border border-dashed border-slate-200 bg-slate-50 px-3 py-4 text-center">
            <p className="text-sm font-medium text-slate-600">
              Not enough decisions yet
            </p>
            {obsCount !== null && (
              <p className="mt-1 text-xs text-slate-400">
                {obsCount} {obsCount === 1 ? "observation" : "observations"}{" "}
                recorded
              </p>
            )}
          </div>
        ) : (
          <div className="mt-4 space-y-3">
            <div>
              <div className="flex items-baseline justify-between">
                <span className="text-xs font-medium uppercase tracking-wider text-slate-500">
                  Score
                </span>
                <span className="text-lg font-bold text-slate-900">
                  {scorePct !== null ? `${scorePct}%` : "—"}
                  {typeof trait.score === "number" && (
                    <span className="ml-1.5 text-xs font-normal text-slate-400">
                      ({trait.score.toFixed(2)})
                    </span>
                  )}
                </span>
              </div>
              <div className="mt-1.5 h-2 w-full overflow-hidden rounded-full bg-slate-100">
                <div
                  className="h-full rounded-full bg-slate-900 transition-all"
                  style={{ width: `${scorePct ?? 0}%` }}
                />
              </div>
            </div>

            <div className="flex items-center justify-between border-t border-slate-100 pt-3 text-xs text-slate-600">
              <span>
                Confidence:{" "}
                <strong className="font-semibold text-slate-900">
                  {confidencePct !== null ? `${confidencePct}%` : "—"}
                </strong>
              </span>
              {obsCount !== null && (
                <span className="text-slate-400">
                  {obsCount} {obsCount === 1 ? "observation" : "observations"}
                </span>
              )}
            </div>
          </div>
        )}
      </div>

      {children && <div className="mt-4 border-t border-slate-100 pt-3">{children}</div>}
    </article>
  );
}

export default TraitCard;