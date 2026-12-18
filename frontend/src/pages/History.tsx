import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { components } from "../api/schema";
import { ReminderCard, type SessionSummary } from "../components/ReminderCard";
import { formatDecisionDay } from "../lib/decisionDay";
import { Button } from "../components/ui/button";

type SessionDetailResponse = components["schemas"]["SessionDetailResponse"];

function getAuthHeaders(): Record<string, string> | undefined {
  const token =
    localStorage.getItem("access_token") ?? localStorage.getItem("token");
  return token ? { Authorization: `Bearer ${token}` } : undefined;
}

function formatDate(isoString: string): string {
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) return isoString;
  return date.toLocaleDateString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
  });
}

const CITATION = /\[([A-Z]{1,2}\d{1,2})\]/g;

/** A justification split into its words and the ids it cites, as chips. */
function withCitationChips(text: string) {
  const parts = text.split(CITATION);
  return parts.map((part, index) =>
    index % 2 === 1 ? (
      <span
        key={`cite-${part}-${index}`}
        className="mx-0.5 inline-flex items-center rounded-md border border-[var(--dm-line)] bg-[var(--dm-chip)] px-1.5 py-0.5 text-[10px] font-bold text-[var(--dm-accent)]"
      >
        {part}
      </span>
    ) : (
      <span key={`text-${index}`}>{part}</span>
    ),
  );
}

function ordinal(rank: number): string {
  const names = ["first", "second", "third", "fourth", "fifth"];
  return names[rank - 1] ?? `${rank}th`;
}

function statusBadgeClasses(status: string): string {
  switch (status) {
    case "approved":
      return "bg-emerald-100 dark:bg-emerald-500/20 text-emerald-800 dark:text-emerald-200 border-emerald-200 dark:border-emerald-400/40";
    case "rejected":
      return "bg-rose-100 dark:bg-rose-500/20 text-rose-800 dark:text-rose-200 border-rose-200 dark:border-rose-400/40";
    default:
      return "bg-amber-100 dark:bg-amber-500/20 text-amber-800 dark:text-amber-200 border-amber-200 dark:border-amber-400/40";
  }
}

export function History() {
  const [sessions, setSessions] = useState<SessionSummary[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [selectedDetail, setSelectedDetail] =
    useState<SessionDetailResponse | null>(null);
  const [loadingList, setLoadingList] = useState(true);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [approving, setApproving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;

    async function loadSessions() {
      setLoadingList(true);
      setError(null);

      try {
        const { data, error: apiError } = await api.GET("/sessions", {
          headers: getAuthHeaders(),
        });

        if (!active) return;

        if (apiError || !data) {
          setError("Failed to load decision sessions.");
          return;
        }

        setSessions(data.sessions);
        if (
          data.sessions.length > 0 &&
          window.matchMedia("(min-width: 768px)").matches
        ) {
          setSelectedId((prev) => prev ?? data.sessions[0].session_id);
        }
      } catch {
        if (active) {
          setError("We could not reach the server. Check your connection.");
        }
      } finally {
        if (active) setLoadingList(false);
      }
    }

    loadSessions();
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (!selectedId) {
      setSelectedDetail(null);
      return;
    }

    let active = true;

    async function loadSessionDetail(sessionId: string) {
      setLoadingDetail(true);

      try {
        const { data, error: apiError } = await api.GET(
          "/sessions/{session_id}",
          {
            params: { path: { session_id: sessionId } },
            headers: getAuthHeaders(),
          },
        );

        if (!active) return;

        if (apiError || !data) {
          setError("Failed to load session details.");
          return;
        }

        setSelectedDetail(data);
      } catch {
        if (active) {
          setError("We could not reach the server. Check your connection.");
        }
      } finally {
        if (active) setLoadingDetail(false);
      }
    }

    loadSessionDetail(selectedId);
    return () => {
      active = false;
    };
  }, [selectedId]);

  async function handleApprove(sessionId: string) {
    setApproving(true);
    setError(null);

    try {
      const { data, error: apiError } = await api.POST(
        "/sessions/{session_id}/approve",
        {
          params: { path: { session_id: sessionId } },
          body: {},
          headers: getAuthHeaders(),
        },
      );

      if (apiError || !data) {
        setError("Could not approve this decision. Please try again.");
        return;
      }

      setSessions((prev) =>
        prev.map((s) =>
          s.session_id === sessionId
            ? { ...s, status: data.status, reminder_due: false }
            : s,
        ),
      );

      // The list comes back from the server, so history and the session agree.
      const refreshed = await api.GET("/sessions", { headers: getAuthHeaders() });

      if (refreshed.data) {
        setSessions(refreshed.data.sessions);
      }

      setSelectedDetail((prev) =>
        prev && prev.session_id === sessionId
          ? { ...prev, status: data.status, reminder_due: false }
          : prev,
      );
    } catch {
      setError("We could not reach the server. Check your connection.");
    } finally {
      setApproving(false);
    }
  }

  const detailOptions = selectedDetail?.options ?? [];

  return (
    <div>
      <div className="mb-6">
        <h1 className="dm-display text-3xl text-[var(--dm-ink)]">
          Decision History
        </h1>
        <p className="mt-1 text-sm text-[var(--dm-ink-2)]">
          Review past sessions, inspect saved conversations, and approve pending
          decisions.
        </p>
      </div>

      <ReminderCard sessions={sessions} onSelectSession={setSelectedId} />

      {error && (
        <div className="mb-4 rounded-md border border-rose-200 dark:border-rose-400/40 bg-rose-50 dark:bg-rose-500/15 px-4 py-3 text-sm text-rose-800 dark:text-rose-200">
          {error}
        </div>
      )}

      {loadingList ? (
        <p className="text-sm text-[var(--dm-ink-2)]">Loading sessions...</p>
      ) : sessions.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-[var(--dm-line)] p-8 text-center text-sm text-[var(--dm-ink-2)]">
          No decision sessions recorded yet.
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-6 md:grid-cols-3">
          <div className="space-y-2 md:col-span-1">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-[var(--dm-ink-2)]">
              Sessions ({sessions.length})
            </h2>
            <ul className="space-y-2">
              {sessions.map((session) => {
                const isSelected = session.session_id === selectedId;
                return (
                  <li key={session.session_id}>
                    <button
                      type="button"
                      onClick={() => setSelectedId(session.session_id)}
                      className={`w-full rounded-2xl border p-3 text-left transition ${
                        isSelected
                          ? "border-[var(--dm-primary)] bg-[var(--dm-primary)] text-white shadow-sm"
                          : "border-[var(--dm-line)] dm-surface text-[var(--dm-ink)] hover:border-[var(--dm-line)] hover:bg-[var(--dm-surface-2)]"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="truncate font-medium">
                          {session.name || "Untitled session"}
                        </span>
                        <span
                          className={`shrink-0 rounded-full border px-2 py-0.5 text-xs font-medium capitalize ${
                            isSelected
                              ? "border-white/40 bg-transparent text-white"
                              : statusBadgeClasses(session.status)
                          }`}
                        >
                          {session.status}
                        </span>
                      </div>
                      <p
                        className={`mt-1 truncate text-xs ${
                          isSelected ? "text-white/70" : "text-[var(--dm-ink-2)]"
                        }`}
                      >
                        {session.decision_text}
                      </p>
                      <p className="mt-1 text-[11px] text-[var(--dm-ink-2)]">
                        {formatDecisionDay(session.local_date, session.decision_date)}
                      </p>
                    </button>
                  </li>
                );
              })}
            </ul>
          </div>

          <div className="md:col-span-2">
            {loadingDetail ? (
              <div className="rounded-2xl border border-[var(--dm-line)] dm-surface p-6 text-sm text-[var(--dm-ink-2)]">
                Loading session details...
              </div>
            ) : !selectedDetail ? (
              <div className="rounded-2xl border border-[var(--dm-line)] dm-surface p-6 text-sm text-[var(--dm-ink-2)]">
                Select a session from the list to view its details.
              </div>
            ) : (
              <div className="space-y-6 rounded-2xl border border-[var(--dm-line)] dm-surface p-6 shadow-sm">
                <div className="flex flex-col gap-3 border-b border-[var(--dm-line)] pb-4 sm:flex-row sm:items-start sm:justify-between">
                  <div>
                    <div className="flex items-center gap-2">
                      <h2 className="text-xl font-semibold text-[var(--dm-ink)]">
                        {selectedDetail.name || "Untitled session"}
                      </h2>
                      <span
                        className={`rounded-full border px-2.5 py-0.5 text-xs font-medium capitalize ${statusBadgeClasses(selectedDetail.status)}`}
                      >
                        {selectedDetail.status}
                      </span>
                    </div>
                    <p className="mt-1 text-xs text-[var(--dm-ink-2)]">
                      Decision date:{" "}
                      {formatDecisionDay(
                        selectedDetail.local_date,
                        selectedDetail.decision_date,
                      )}
                    </p>
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    <Button asChild variant="outline">
                      <Link to={`/sessions/${selectedDetail.session_id}`}>
                        {selectedDetail.status === "pending"
                          ? "Continue this session"
                          : "Open the conversation"}
                      </Link>
                    </Button>

                    {selectedDetail.status === "pending" && (
                      <Button
                        type="button"
                        disabled={approving}
                        onClick={() => handleApprove(selectedDetail.session_id)}
                      >
                        {approving ? "Approving..." : "Approve Decision"}
                      </Button>
                    )}
                  </div>
                </div>

                <div>
                  <h3 className="text-xs font-semibold uppercase tracking-wider text-[var(--dm-ink-2)]">
                    Context
                  </h3>
                  <p className="mt-1 text-sm leading-relaxed text-[var(--dm-ink-2)]">
                    {selectedDetail.context_paragraph ||
                      "No context provided."}
                  </p>
                </div>

                {(() => {
                  const readings = selectedDetail.readings ?? [];
                  const reading = readings[readings.length - 1];

                  if (!reading) return null;

                  const ranked = [...(reading.ranked_options ?? [])].sort(
                    (a, b) => a.rank - b.rank,
                  );
                  const chosen = selectedDetail.chosen_option;

                  return (
                    <div>
                      <h3 className="text-xs font-semibold uppercase tracking-wider text-[var(--dm-ink-2)]">
                        The reading
                      </h3>

                      <div className="mt-2 space-y-3">
                        <div className="rounded-2xl border border-[var(--dm-line)] bg-[var(--dm-surface)] p-4">
                          <p className="text-[11px] font-semibold uppercase tracking-wider text-[var(--dm-ink-2)]">
                            What I noticed
                          </p>
                          <p className="mt-1 whitespace-pre-wrap text-sm leading-relaxed text-[var(--dm-ink)]">
                            {reading.pattern}
                          </p>
                        </div>

                        <div className="rounded-2xl border border-[var(--dm-line)] bg-[var(--dm-surface)] p-4">
                          <p className="text-[11px] font-semibold uppercase tracking-wider text-[var(--dm-ink-2)]">
                            The tension
                          </p>
                          <p className="mt-1 whitespace-pre-wrap text-sm leading-relaxed text-[var(--dm-ink)]">
                            {reading.tension}
                          </p>
                        </div>

                        {ranked.length > 0 && (
                          <div className="rounded-2xl border border-[var(--dm-line)] bg-[var(--dm-surface)] p-4">
                            <p className="text-[11px] font-semibold uppercase tracking-wider text-[var(--dm-ink-2)]">
                              The options it weighed
                            </p>
                            <ul className="mt-2 space-y-2">
                              {ranked.map((item, index) => {
                                const isChosen = chosen === item.option;
                                return (
                                  <li
                                    key={`${item.option}-${index}`}
                                    className={`rounded-xl border p-3 ${
                                      isChosen
                                        ? "border-[var(--dm-accent)] bg-[var(--dm-chip)]"
                                        : "border-[var(--dm-line)] bg-[var(--dm-surface-2)]"
                                    }`}
                                  >
                                    <div className="flex flex-wrap items-center gap-2">
                                      <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-lg bg-[var(--dm-chip)] text-[11px] font-bold text-[var(--dm-accent)]">
                                        {item.rank}
                                      </span>
                                      <span className="text-sm font-semibold text-[var(--dm-ink)]">
                                        {item.option}
                                      </span>
                                      {isChosen && (
                                        <span className="rounded-full border border-[var(--dm-accent)] px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide text-[var(--dm-accent)]">
                                          You chose this
                                        </span>
                                      )}
                                    </div>
                                    <p className="mt-1 text-sm leading-6 text-[var(--dm-ink-2)]">
                                      {withCitationChips(item.justification)}
                                    </p>
                                  </li>
                                );
                              })}
                            </ul>
                          </div>
                        )}
                      </div>
                    </div>
                  );
                })()}

                {selectedDetail.status !== "pending" && (
                <div>
                  <h3 className="text-xs font-semibold uppercase tracking-wider text-[var(--dm-ink-2)]">
                    Decision
                  </h3>
                  <p className="mt-1 text-sm font-medium text-[var(--dm-ink)]">
                    {selectedDetail.decision_text}
                  </p>
                  {detailOptions.length > 0 && (
                    <div className="mt-3">
                      <span className="text-xs font-medium text-[var(--dm-ink-2)]">
                        Options considered:
                      </span>
                      <ul className="mt-1.5 flex flex-wrap gap-2">
                        {detailOptions.map((opt) => (
                          <li
                            key={opt}
                            className="rounded-md border border-[var(--dm-line)] bg-[var(--dm-surface-2)] px-2.5 py-1 text-xs text-[var(--dm-ink-2)]"
                          >
                            {opt}
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                </div>
                )}

                {selectedDetail.chosen_option && (
                  <div>
                    <h3 className="text-xs font-semibold uppercase tracking-wider text-[var(--dm-ink-2)]">
                      What you chose
                    </h3>
                    <p className="mt-1 text-sm font-medium text-[var(--dm-ink)]">
                      {selectedDetail.chosen_option}
                    </p>
                    <p className="mt-1 text-sm leading-relaxed text-[var(--dm-ink-2)]">
                      {selectedDetail.chosen_rank !== null &&
                      selectedDetail.chosen_rank !== undefined
                        ? `You chose the option I ranked ${ordinal(
                            selectedDetail.chosen_rank,
                          )}.`
                        : "The reading did not rank the options for this decision, so there is nothing to compare this against."}
                    </p>
                  </div>
                )}

                <div>
                  <h3 className="text-xs font-semibold uppercase tracking-wider text-[var(--dm-ink-2)]">
                    Saved Chat
                  </h3>
                  {selectedDetail.saved_chat.length === 0 ? (
                    <p className="mt-2 text-sm text-[var(--dm-ink-2)]">
                      The assistant has not opened this conversation yet. Open
                      the session to start it.
                    </p>
                  ) : (
                    <div className="mt-3 space-y-3 rounded-2xl border border-[var(--dm-line)] bg-[var(--dm-surface-2)] p-4">
                      {selectedDetail.saved_chat.map((msg, idx) => {
                        const isUser = msg.role === "user";
                        return (
                          <div
                            key={`${msg.created_at}-${idx}`}
                            className={`flex flex-col ${
                              isUser ? "items-end" : "items-start"
                            }`}
                          >
                            <div
                              className={`max-w-[85%] rounded-2xl px-3.5 py-2 text-sm ${
                                isUser
                                  ? "bg-[var(--dm-primary)] text-white"
                                  : "border border-[var(--dm-line)] dm-surface text-[var(--dm-ink)]"
                              }`}
                            >
                              <p>{msg.text}</p>
                            </div>
                            <span className="mt-1 text-[10px] text-[var(--dm-ink-2)]">
                              {isUser ? "You" : "Assistant"} •{" "}
                              {formatDate(msg.created_at)}
                            </span>
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

export default History;