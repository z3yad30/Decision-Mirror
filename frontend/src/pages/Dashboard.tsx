import { useCallback, useEffect, useState } from "react";
import { api } from "../api/client";
import type { components } from "../api/schema";
import { EvidenceHighlight } from "../components/EvidenceHighlight";
import { TraitCard } from "../components/TraitCard";
import { TraitTimeline } from "../components/TraitTimeline";
import { Button } from "../components/ui/button";

type ProfileResponse = components["schemas"]["ProfileResponse"];

function getAuthHeaders(): Record<string, string> | undefined {
  const token =
    localStorage.getItem("access_token") ?? localStorage.getItem("token");
  return token ? { Authorization: `Bearer ${token}` } : undefined;
}

export function Dashboard() {
  const [profile, setProfile] = useState<ProfileResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadProfile = useCallback(async () => {
    setLoading(true);
    setError(null);

    try {
      const { data, error: apiError } = await api.GET("/profile", {
        headers: getAuthHeaders(),
      });

      if (apiError || !data) {
        setError("We could not load your profile.");
        return;
      }

      setProfile(data);
    } catch {
      setError("We could not reach the server. Check your connection.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadProfile();
  }, [loadProfile]);

  return (
    <div className="space-y-8">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-[var(--dm-ink)]">
          Profile Dashboard
        </h1>
        <p className="mt-1 text-sm text-[var(--dm-ink-2)]">
          Overview of your decision-making traits, confidence levels, and
          profile summary.
        </p>
      </div>

      {loading ? (
        <p className="text-sm text-[var(--dm-ink-2)]">Loading profile...</p>
      ) : error ? (
        <div className="flex flex-col items-start gap-3 rounded-2xl border border-rose-200 dark:border-rose-400/40 bg-rose-50 dark:bg-rose-500/15 p-4 text-sm text-rose-800 dark:text-rose-200 sm:flex-row sm:items-center sm:justify-between">
          <span>{error}</span>
          <Button
            onClick={loadProfile}
            size="sm"
            type="button"
            variant="outline"
          >
            Try again
          </Button>
        </div>
      ) : !profile ? (
        <div className="rounded-2xl border border-dashed border-[var(--dm-line)] p-8 text-center text-sm text-[var(--dm-ink-2)]">
          No profile data available yet.
        </div>
      ) : (
        <div className="space-y-8">
          <section className="rounded-2xl border border-[var(--dm-line)] dm-surface p-6 shadow-[0_12px_35px_rgba(50,40,70,0.04)]">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-[var(--dm-ink-2)]">
              Profile Summary
            </h2>
            <p className="mt-2 text-sm leading-relaxed text-[var(--dm-ink-2)]">
              {profile.description || "Not enough decisions yet."}
            </p>
          </section>

          <section>
            <h2 className="mb-3 text-xs font-semibold uppercase tracking-wider text-[var(--dm-ink-2)]">
              Traits ({profile.traits.length})
            </h2>
            {profile.traits.length === 0 ? (
              <div className="rounded-2xl border border-dashed border-[var(--dm-line)] p-8 text-center text-sm text-[var(--dm-ink-2)]">
                Not enough decisions yet.
              </div>
            ) : (
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
                {profile.traits.map((trait) => (
                  <TraitCard key={trait.trait_id} trait={trait} />
                ))}
              </div>
            )}
          </section>

          <section>
            <h2 className="mb-3 text-xs font-semibold uppercase tracking-wider text-[var(--dm-ink-2)]">
              Trait History
            </h2>
            <TraitTimeline />
          </section>

          <section aria-labelledby="evidence-heading">
            <div className="mb-3">
              <h2
                className="text-xs font-semibold uppercase tracking-wider text-[var(--dm-ink-2)]"
                id="evidence-heading"
              >
                Evidence
              </h2>
              <p className="mt-1 text-sm text-[var(--dm-ink-2)]">
                Select a highlighted quote to see its trait, score, and
                confidence.
              </p>
            </div>
            {profile.evidence_sources.length === 0 ? (
              <div className="rounded-2xl border border-dashed border-[var(--dm-line)] p-6 text-center text-sm text-[var(--dm-ink-2)]">
                No evidence available yet.
              </div>
            ) : (
              <div className="space-y-4">
                {profile.evidence_sources.map((source, index) => (
                  <article
                    className="rounded-2xl border border-[var(--dm-line)] dm-surface p-5 shadow-[0_12px_35px_rgba(50,40,70,0.04)]"
                    key={`${source.source}-${index}`}
                  >
                    <h3 className="mb-3 text-sm font-semibold text-[var(--dm-ink)]">
                      {source.source === "quiz"
                        ? "Initial quiz responses"
                        : `Decision ${index + 1}`}
                    </h3>
                    <EvidenceHighlight
                      evidence={source.observations}
                      text={source.text}
                    />
                  </article>
                ))}
              </div>
            )}
          </section>
        </div>
      )}
    </div>
  );
}

export default Dashboard;
