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

    const { data, error: apiError } = await api.GET("/profile", {
      headers: getAuthHeaders(),
    });

    if (apiError || !data) {
      setError("Failed to load your decision profile.");
      setLoading(false);
      return;
    }

    setProfile(data);
    setLoading(false);
  }, []);

  useEffect(() => {
    let active = true;

    async function init() {
      setLoading(true);
      setError(null);

      const { data, error: apiError } = await api.GET("/profile", {
        headers: getAuthHeaders(),
      });

      if (!active) return;

      if (apiError || !data) {
        setError("Failed to load your decision profile.");
        setLoading(false);
        return;
      }

      setProfile(data);
      setLoading(false);
    }

    init();
    return () => {
      active = false;
    };
  }, []);

  return (
    <div className="mx-auto max-w-6xl px-4 py-8">
      <div className="mb-6">
        <h1 className="text-2xl font-bold tracking-tight text-slate-900">
          Profile Dashboard
        </h1>
        <p className="mt-1 text-sm text-slate-600">
          Overview of your decision-making traits, confidence levels, and
          profile summary.
        </p>
      </div>

      {loading ? (
        <p className="text-sm text-slate-500">Loading profile...</p>
      ) : error ? (
        <div className="flex flex-col items-start gap-3 rounded-lg border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800 sm:flex-row sm:items-center sm:justify-between">
          <span>{error}</span>
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={loadProfile}
          >
            Try again
          </Button>
        </div>
      ) : !profile ? (
        <div className="rounded-lg border border-dashed border-slate-300 p-8 text-center text-sm text-slate-500">
          No profile data available yet.
        </div>
      ) : (
        <div className="space-y-8">
          <section className="rounded-lg border border-slate-200 bg-white p-6 shadow-sm">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
              Profile Summary
            </h2>
            <p className="mt-2 text-sm leading-relaxed text-slate-700">
              {profile.description || "Not enough decisions yet."}
            </p>
          </section>

          <section>
            <h2 className="mb-3 text-xs font-semibold uppercase tracking-wider text-slate-500">
              Traits ({profile.traits.length})
            </h2>
            {profile.traits.length === 0 ? (
              <div className="rounded-lg border border-dashed border-slate-300 p-8 text-center text-sm text-slate-500">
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
            <h2 className="mb-3 text-xs font-semibold uppercase tracking-wider text-slate-500">
              Trait History
            </h2>
            <TraitTimeline />
          </section>

          <section aria-labelledby="evidence-heading">
            <div className="mb-3">
              <h2
                className="text-xs font-semibold uppercase tracking-wider text-slate-500"
                id="evidence-heading"
              >
                Evidence
              </h2>
              <p className="mt-1 text-sm text-slate-600">
                Select a highlighted quote to see its trait, score, and confidence.
              </p>
            </div>
            {profile.evidence_sources.length === 0 ? (
              <div className="rounded-lg border border-dashed border-slate-300 p-6 text-center text-sm text-slate-500">
                No evidence available yet.
              </div>
            ) : (
              <div className="space-y-4">
                {profile.evidence_sources.map((source, index) => (
                  <article
                    className="rounded-lg border border-slate-200 bg-white p-5 shadow-sm"
                    key={`${source.source}-${index}`}
                  >
                    <h3 className="mb-3 text-sm font-semibold text-slate-800">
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
