import { useCallback, useEffect, useMemo, useState } from "react";
import { BarChart3, Layers, Quote } from "lucide-react";

import { api } from "../api/client";
import type { components } from "../api/schema";
import { EvidenceHighlight } from "../components/EvidenceHighlight";
import { TraitTimeline } from "../components/TraitTimeline";
import type { ProfileTrait as TraitUnion, T06Profile } from "../components/TraitCard";
import { Button } from "../components/ui/button";
import { percent, traitColor, traitName } from "../lib/traits";

type ProfileResponse = components["schemas"]["ProfileResponse"];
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
    return profile.evidence_sources.filter((source) =>
      source.observations.some((observation) => observation.trait_id === selectedTrait),
    );
  }, [profile, selectedTrait]);

  const decisionCount = useMemo(
    () => profile?.evidence_sources.filter((s) => s.source === "decision").length ?? 0,
    [profile],
  );

  if (loading) {
    return <p className="text-sm text-[var(--dm-ink-2)]">Loading profile...</p>;
  }

  if (error) {
    return (
      <div className="dm-card flex flex-col items-start gap-3 rounded-2xl p-5 text-sm text-[var(--dm-ink)] sm:flex-row sm:items-center sm:justify-between">
        <span>{error}</span>
        <Button onClick={loadProfile} size="sm" type="button" variant="outline">
          Try again
        </Button>
      </div>
    );
  }

  if (!profile) {
    return (
      <div className="rounded-2xl border border-dashed border-[var(--dm-line)] p-10 text-center text-sm text-[var(--dm-ink-2)]">
        No profile data yet.
      </div>
    );
  }

  const traitList = (onPick?: () => void) => (
    <ul className="space-y-1.5">
      {profile.traits.map((trait) => {
        const active = selectedTrait === trait.trait_id;
        const color = traitColor(trait.trait_id);

        return (
          <li key={trait.trait_id}>
            <button
              className={`w-full rounded-xl border px-3 py-2.5 text-left transition ${
                active
                  ? "border-[var(--dm-accent)] bg-[var(--dm-chip)]"
                  : "border-transparent hover:border-[var(--dm-line)] hover:bg-[var(--dm-surface-2)]"
              }`}
              onClick={() => {
                setSelectedTrait(trait.trait_id);
                onPick?.();
              }}
              type="button"
            >
              <div className="flex items-baseline justify-between gap-2">
                <span className="text-sm font-semibold text-[var(--dm-ink)]">
                  {traitName(trait.trait_id)}
                </span>
                <span className="text-xs font-semibold" style={{ color }}>
                  {isT06(trait) ? "per trait" : percent(scoreOf(trait))}
                </span>
              </div>

              {isT06(trait) ? (
                <p className="mt-1 text-[11px] text-[var(--dm-ink-2)]">
                  {trait.states.length} traits compared
                </p>
              ) : (
                <>
                  <div className="mt-2 h-1 overflow-hidden rounded-full bg-[var(--dm-line)]">
                    <div
                      className="h-full rounded-full"
                      style={{
                        width: `${Math.round((scoreOf(trait) ?? 0) * 100)}%`,
                        backgroundColor: color,
                      }}
                    />
                  </div>
                  <p className="mt-1 text-[11px] text-[var(--dm-ink-2)]">
                    {confidenceOf(trait) === null
                      ? "not enough decisions yet"
                      : `${percent(confidenceOf(trait))} confidence`}
                  </p>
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
          Nothing recorded for {traitName(selectedTrait)} yet.
        </p>
      ) : (
        evidenceFor.map((source, index) => (
          <article
            className="rounded-xl border border-[var(--dm-line)] dm-surface-2 p-4"
            key={`${source.source}-${index}`}
          >
            <p className="mb-2 text-[11px] font-semibold uppercase tracking-wide text-[var(--dm-ink-2)]">
              {source.source === "quiz" ? "Reflection" : `Decision ${index + 1}`}
            </p>
            <EvidenceHighlight evidence={source.observations} text={source.text} />
          </article>
        ))
      )}
    </div>
  );

  return (
    <div className="space-y-4">
      {/* Status strip */}
      <section className="dm-card rounded-2xl px-4 py-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-lg font-semibold tracking-tight text-[var(--dm-ink)]">
              Profile workspace
            </h1>
            <p className="text-xs text-[var(--dm-ink-2)]">
              {profile.traits.length} traits · {decisionCount} decision
              {decisionCount === 1 ? "" : "s"} · {profile.description}
            </p>
          </div>

          <div className="flex items-center gap-1.5 rounded-xl border border-[var(--dm-line)] p-1 lg:hidden">
            {TABS.map((item) => {
              const Icon = item.icon;

              return (
                <button
                  className={`flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                    tab === item.id
                      ? "bg-[var(--dm-chip)] text-[var(--dm-ink)]"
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
        </div>
      </section>

      {/* Desktop: rail + panels. Phone: one tab at a time */}
      <div className="grid gap-4 lg:grid-cols-[300px_1fr]">
        <section
          className={`dm-card rounded-2xl p-4 ${tab === "traits" ? "" : "hidden lg:block"}`}
        >
          <h2 className="mb-3 text-[11px] font-semibold uppercase tracking-[0.18em] text-[var(--dm-ink-2)]">
            Traits
          </h2>
          {traitList()}
        </section>

        <div className="space-y-4">
          <section
            className={`dm-card rounded-2xl p-4 ${tab === "timeline" ? "" : "hidden lg:block"}`}
          >
            <h2 className="mb-3 text-[11px] font-semibold uppercase tracking-[0.18em] text-[var(--dm-ink-2)]">
              Trait history
            </h2>
            <TraitTimeline />
          </section>

          <section
            className={`dm-card rounded-2xl p-4 ${tab === "evidence" ? "" : "hidden lg:block"}`}
          >
            <div className="mb-3 flex items-baseline justify-between gap-2">
              <h2 className="text-[11px] font-semibold uppercase tracking-[0.18em] text-[var(--dm-ink-2)]">
                Evidence
              </h2>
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

          {/* Phone-only trait picker inside the evidence tab */}
          {tab === "evidence" && (
            <section className="dm-card rounded-2xl p-4 lg:hidden">
              <h2 className="mb-3 text-[11px] font-semibold uppercase tracking-[0.18em] text-[var(--dm-ink-2)]">
                Switch trait
              </h2>
              {traitList()}
            </section>
          )}
        </div>
      </div>
    </div>
  );
}

export default Dashboard;
