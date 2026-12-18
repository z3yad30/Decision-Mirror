import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { BarChart3, Layers, Quote } from "lucide-react";

import { api } from "../api/client";
import type { components } from "../api/schema";
import { EvidenceHighlight } from "../components/EvidenceHighlight";
import { TraitRing } from "../components/TraitRing";
import { TraitTimeline } from "../components/TraitTimeline";
import type { ProfileTrait as TraitUnion, T06Profile } from "../components/TraitCard";
import { Button } from "../components/ui/button";
import { percent, traitColor, traitName } from "../lib/traits";

type ProfileResponse = components["schemas"]["ProfileResponse"];
type SessionSummary = components["schemas"]["SessionSummary"];
type ProfileTrait = TraitUnion;
type Tab = "traits" | "timeline" | "evidence";

const TABS: { id: Tab; label: string; icon: typeof Layers }[] = [
  { id: "traits", label: "Traits", icon: Layers },
  { id: "timeline", label: "Timeline", icon: BarChart3 },
  { id: "evidence", label: "Evidence", icon: Quote },
];

function getAuthHeaders(): Record<string, string> | undefined {
  const token =
    localStorage.getItem("access_token") ?? localStorage.getItem("token");
  return token ? { Authorization: `Bearer ${token}` } : undefined;
}

function isT06(trait: ProfileTrait): trait is T06Profile {
  return trait.trait_id === "T06";
}

function scoreOf(trait: ProfileTrait): number | null {
  return "score" in trait ? trait.score ?? null : null;
}

function confidenceOf(trait: ProfileTrait): number | null {
  return "confidence" in trait ? trait.confidence ?? null : null;
}

export function Dashboard() {
  const [profile, setProfile] = useState<ProfileResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selectedTrait, setSelectedTrait] = useState<string | null>(null);
  const [tab, setTab] = useState<Tab>("traits");
  const [sessions, setSessions] = useState<SessionSummary[]>([]);

  const loadProfile = useCallback(async () => {
    setLoading(true);
    setError(null);

    try {
      const { data, error: apiError } = await api.GET("/profile", {
        headers: getAuthHeaders(),
      });

      if (!data || apiError) {
        setError("We could not load your profile.");
        return;
      }

      setProfile(data);
      const first = data.traits.find((trait) => !isT06(trait));
      setSelectedTrait((current) => current ?? first?.trait_id ?? null);

      // The decisions themselves, so the screen shows what produced the
      // numbers instead of only the numbers.
      const decisions = await api.GET("/sessions", {
        headers: getAuthHeaders(),
      });

      if (decisions.data) {
        setSessions(decisions.data.sessions);
      }
    } catch {
      setError("We could not reach the server. Check your connection.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadProfile();
  }, [loadProfile]);

  const evidenceFor = useMemo(() => {
    if (!profile || !selectedTrait) return [];

    // Only the evidence that supports the selected trait, from both groups. A
    // decision or a reflection answer with nothing for this trait is dropped
    // rather than listed under it, and the reflection shows only the answers
    // quoted for this trait instead of every answer.
    return profile.evidence_sources
      .map((source) => {
        const observations = source.observations.filter(
          (observation) => observation.trait_id === selectedTrait,
        );

        if (observations.length === 0) return null;

        const text =
          source.source === "quiz"
            ? Array.from(new Set(observations.flatMap((item) => item.evidence))).join(
                "\n",
              )
            : source.text;

        return { ...source, observations, text };
      })
      .filter((source): source is NonNullable<typeof source> => source !== null)
      .sort((a, b) => {
        if (a.source === b.source) return 0;
        return a.source === "decision" ? -1 : 1;
      });
  }, [profile, selectedTrait]);

  /**
   * How many approved decisions stand behind each trait: the same attribution
   * the evidence panel uses, so the number and the quotes cannot disagree.
   */
  const decisionsByTrait = useMemo(() => {
    const counts: Record<string, Set<string>> = {};

    for (const source of profile?.evidence_sources ?? []) {
      if (source.source !== "decision") continue;

      const key = source.session_id ?? source.decision_id ?? source.name ?? "";
      for (const observation of source.observations) {
        counts[observation.trait_id] ??= new Set<string>();
        counts[observation.trait_id].add(key);
      }
    }

    const result: Record<string, number> = {};
    for (const [traitId, keys] of Object.entries(counts)) {
      result[traitId] = keys.size;
    }
    return result;
  }, [profile]);

  const approvedCount = useMemo(
    () => sessions.filter((session) => session.status === "approved").length,
    [sessions],
  );

  if (loading) {
    return <p className="text-sm text-[var(--dm-ink-2)]">Loading profile...</p>;
  }

  if (error) {
    return (
      <div className="dm-card flex flex-col items-start gap-3 rounded-3xl p-6 text-sm text-[var(--dm-ink)] sm:flex-row sm:items-center sm:justify-between">
        <span>{error}</span>
        <Button onClick={loadProfile} size="sm" type="button" variant="outline">
          Try again
        </Button>
      </div>
    );
  }

  if (!profile) {
    return (
      <div className="rounded-3xl border border-dashed border-[var(--dm-line)] p-10 text-center text-sm text-[var(--dm-ink-2)]">
        No profile data yet.
      </div>
    );
  }

  const traitRail = (onPick?: () => void) => (
    <ul className="space-y-2">
      {profile.traits.map((trait, index) => {
        const active = selectedTrait === trait.trait_id;
        const color = traitColor(trait.trait_id);

        return (
          <li
            className="dm-rise"
            key={trait.trait_id}
            style={{ "--delay": `${0.05 * index}s` } as React.CSSProperties}
          >
            <button
              className={`dm-lift group flex w-full items-center gap-3 rounded-2xl border px-3 py-2.5 text-left ${
                active
                  ? "border-transparent bg-[var(--dm-surface)] shadow-[var(--dm-shadow-soft)]"
                  : "border-transparent hover:bg-[var(--dm-surface-2)]"
              }`}
              onClick={() => {
                setSelectedTrait(trait.trait_id);
                onPick?.();
              }}
              style={
                active
                  ? { boxShadow: `inset 0 0 0 1px ${color}, 0 18px 40px -24px ${color}` }
                  : undefined
              }
              type="button"
            >
              {isT06(trait) ? (
                // Self-consistency has no single score: it is one state per
                // trait, so the row shows all five instead of an empty ring.
                <span className="flex w-full flex-col gap-1.5">
                  <span className="flex flex-wrap items-baseline justify-between gap-x-2">
                    <span className="text-sm font-semibold text-[var(--dm-ink)]">
                      {traitName(trait.trait_id)}
                    </span>
                    <span className="text-[11px] text-[var(--dm-ink-2)]">
                      {(() => {
                        const counted = trait.states.filter(
                          (state) => typeof state.value === "number",
                        ).length;
                        if (counted === 0) {
                          return `none of ${trait.states.length} traits has enough decisions yet`;
                        }
                        return `${counted} of ${trait.states.length} traits have a value`;
                      })()}
                    </span>
                  </span>

                  <span className="grid grid-cols-5 gap-1">
                    {trait.states.map((state) => (
                      <span
                        className="flex min-w-0 flex-col items-center rounded-lg bg-[var(--dm-surface-2)] px-1 py-1"
                        key={state.trait_id}
                        title={`${traitName(state.trait_id)}: ${
                          typeof state.value === "number"
                            ? `${state.value.toFixed(2)} (${state.tier}, ${state.usable_count} usable)`
                            : "not enough decisions yet"
                        }`}
                      >
                        <span className="text-[9px] leading-none text-[var(--dm-ink-2)]">
                          {state.trait_id}
                        </span>
                        <span
                          className={`text-[11px] font-semibold leading-tight tabular-nums ${
                            typeof state.value === "number"
                              ? "text-[var(--dm-ink)]"
                              : "text-[var(--dm-ink-2)]"
                          }`}
                        >
                          {typeof state.value === "number"
                            ? state.value.toFixed(2)
                            : "—"}
                        </span>
                      </span>
                    ))}
                  </span>
                </span>
              ) : (
                <>
                  <TraitRing
                    color={color}
                    delay={0.08 * index}
                    size={58}
                    stroke={5}
                    value={scoreOf(trait)}
                  />

                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-sm font-semibold text-[var(--dm-ink)]">
                      {traitName(trait.trait_id)}
                    </span>
                    <span className="mt-0.5 flex flex-wrap items-baseline gap-x-1.5 text-[11px] text-[var(--dm-ink-2)]">
                      <span className="font-semibold text-[var(--dm-ink)]">
                        {(() => {
                          const count = decisionsByTrait[trait.trait_id] ?? 0;

                          // What this measures is decision evidence with a
                          // quote behind it, not "no decisions at all": a
                          // decision can exist and score this trait with no
                          // quote, and then the count is still zero.
                          if (count === 0) return "no decision evidence yet";
                          return `${count} ${count === 1 ? "decision" : "decisions"}`;
                        })()}
                      </span>

                      {confidenceOf(trait) !== null && (
                        <span>{percent(confidenceOf(trait))} confidence</span>
                      )}
                    </span>
                  </span>
                </>
              )}
            </button>
          </li>
        );
      })}
    </ul>
  );

  const evidencePanel = (
    <div className="space-y-3">
      {!selectedTrait ? (
        <p className="text-sm text-[var(--dm-ink-2)]">
          Pick a trait to read the quotes behind it.
        </p>
      ) : evidenceFor.length === 0 ? (
        <p className="text-sm text-[var(--dm-ink-2)]">
          No quotes for this trait yet.
        </p>
      ) : (
        evidenceFor.map((source, index) => (
          <article
            className="dm-fade-in rounded-2xl border p-4"
            key={`${source.source}-${index}`}
            style={{
              borderColor: `color-mix(in srgb, ${traitColor(selectedTrait)} 35%, transparent)`,
              background: "var(--dm-surface-2)",
              boxShadow: `0 20px 50px -34px ${traitColor(selectedTrait)}`,
            }}
          >
            <p className="dm-eyebrow mb-2">
              {source.source === "quiz"
                ? "From the reflection"
                : source.name
                  ? `Decision · ${source.name}`
                  : "Decision"}
            </p>
            <EvidenceHighlight evidence={source.observations} text={source.text} />
          </article>
        ))
      )}
    </div>
  );

  const hero = (
    <section className="dm-card dm-rise relative overflow-hidden rounded-[30px] p-6 md:p-9">
      <div
        aria-hidden="true"
        className="pointer-events-none absolute -right-24 -top-28 h-64 w-64 rounded-full opacity-60 blur-3xl"
        style={{ background: `radial-gradient(circle, ${traitColor(selectedTrait ?? "T02")}, transparent 70%)` }}
      />

      <div className="flex flex-col gap-6 md:flex-row md:items-center md:justify-between">
        <div className="max-w-2xl pr-24 md:pr-0">
          <p className="dm-eyebrow">Decision profile</p>

          <h1 className="dm-display dm-display-xl mt-3 text-[var(--dm-ink)]">
            The shape of how you decide.
          </h1>

          <p className="mt-4 text-sm leading-7 text-[var(--dm-ink-2)]">
            {profile.description || "Not enough decisions yet."}
          </p>
        </div>

        {selectedTrait && (
          <div className="pointer-events-none absolute right-4 top-4 origin-top-right scale-[0.62] md:pointer-events-auto md:static md:scale-100">
            <div className="flex flex-col items-center gap-2">
            <TraitRing
              color={traitColor(selectedTrait)}
              delay={0.25}
              size={132}
              stroke={9}
              value={scoreOf(
                profile.traits.find((t) => t.trait_id === selectedTrait) as ProfileTrait,
              )}
            />
              <p className="text-xs font-semibold uppercase tracking-[0.2em] text-[var(--dm-ink-2)]">
                {traitName(selectedTrait)}
              </p>
            </div>
          </div>
        )}
      </div>

      <div className="mt-6 flex flex-wrap items-center gap-2">
        <span className="dm-chip rounded-full px-3 py-1.5 text-xs font-semibold">
          {profile.traits.length} traits
        </span>
        <span className="dm-chip rounded-full px-3 py-1.5 text-xs font-semibold">
          {sessions.length} session{sessions.length === 1 ? "" : "s"}
        </span>
        <span className="dm-chip rounded-full px-3 py-1.5 text-xs font-semibold">
          {approvedCount} approved
        </span>
      </div>
    </section>
  );

  return (
    <div className="space-y-4">
      {hero}

      <div className="flex items-center gap-1 rounded-2xl border border-[var(--dm-line)] dm-surface-2 p-1 lg:hidden">
        {TABS.map((item) => {
          const Icon = item.icon;

          return (
            <button
              className={`flex flex-1 items-center justify-center gap-1.5 rounded-xl px-3 py-2 text-xs font-semibold transition ${
                tab === item.id
                  ? "bg-[var(--dm-surface)] text-[var(--dm-ink)] shadow-[var(--dm-shadow-soft)]"
                  : "text-[var(--dm-ink-2)]"
              }`}
              key={item.id}
              onClick={() => setTab(item.id)}
              type="button"
            >
              <Icon size={14} />
              {item.label}
            </button>
          );
        })}
      </div>

      <div className="grid gap-4 lg:grid-cols-[320px_1fr]">
        <section
          className={`dm-card dm-rise rounded-[26px] p-4 ${tab === "traits" ? "" : "hidden lg:block"}`}
          style={{ "--delay": "0.1s" } as React.CSSProperties}
        >
          <h2 className="dm-eyebrow mb-3">Traits</h2>
          {traitRail()}
        </section>

        <div className="space-y-4">
          <section
            className={`dm-card dm-rise rounded-[26px] p-5 ${tab === "timeline" ? "" : "hidden lg:block"}`}
            style={{ "--delay": "0.2s" } as React.CSSProperties}
          >
            <h2 className="dm-eyebrow mb-4">Trait history</h2>
            <TraitTimeline flush />
          </section>

          <section
            className={`dm-card dm-rise rounded-[26px] p-5 ${tab === "evidence" ? "" : "hidden lg:block"}`}
            style={{ "--delay": "0.3s" } as React.CSSProperties}
          >
            <div className="mb-3 flex items-baseline justify-between gap-2">
              <h2 className="dm-eyebrow">Evidence</h2>
              {selectedTrait && (
                <span
                  className="text-xs font-semibold"
                  style={{ color: traitColor(selectedTrait) }}
                >
                  {traitName(selectedTrait)}
                </span>
              )}
            </div>
            {evidencePanel}
          </section>

          {tab === "evidence" && (
            <section className="dm-card rounded-[26px] p-4 lg:hidden">
              <h2 className="dm-eyebrow mb-3">Switch trait</h2>
              {traitRail()}
            </section>
          )}

          <section className="dm-card dm-rise rounded-[26px] p-5">
            <div className="mb-3 flex items-baseline justify-between gap-2">
              <h2 className="dm-eyebrow">Decisions</h2>
              <Link
                className="text-xs font-semibold text-[var(--dm-accent)] hover:underline"
                to="/sessions/new"
              >
                Start one
              </Link>
            </div>

            {sessions.length === 0 ? (
              <p className="text-sm text-[var(--dm-ink-2)]">
                No decision evidence yet. The profile is built from the
                reflection until the first decision is approved and analysed.
              </p>
            ) : (
              <ul className="space-y-2">
                {sessions.map((session) => (
                  <li key={session.session_id}>
                    <Link
                      className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-xl border border-[var(--dm-line)] bg-[var(--dm-surface-2)] px-4 py-3 transition hover:border-[var(--dm-accent)]"
                      to={`/sessions/${session.session_id}`}
                    >
                      <span className="text-sm font-semibold text-[var(--dm-ink)]">
                        {session.name || "Untitled decision"}
                      </span>

                      <span
                        className={`rounded-full px-2.5 py-0.5 text-[11px] font-bold uppercase tracking-wide ${
                          session.status === "approved"
                            ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-500/20 dark:text-emerald-200"
                            : session.status === "rejected"
                              ? "bg-rose-100 text-rose-800 dark:bg-rose-500/20 dark:text-rose-200"
                              : "bg-amber-100 text-amber-900 dark:bg-amber-500/20 dark:text-amber-100"
                        }`}
                      >
                        {session.status}
                      </span>

                      <span className="ml-auto text-xs text-[var(--dm-ink-2)]">
                        {session.options?.length ?? 0} options
                      </span>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      </div>
    </div>
  );
}

export default Dashboard;
