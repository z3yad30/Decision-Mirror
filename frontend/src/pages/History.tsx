import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { components } from "../api/schema";
import { ReminderCard, type SessionSummary } from "../components/ReminderCard";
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

function statusBadgeClasses(status: string): string {
  switch (status) {
    case "approved":
      return "bg-emerald-100 text-emerald-800 border-emerald-200";
    case "rejected":
      return "bg-rose-100 text-rose-800 border-rose-200";
    default:
      return "bg-amber-100 text-amber-800 border-amber-200";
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
      const { data, error: apiError } = await api.GET("/sessions", {
        headers: getAuthHeaders(),
      });

      if (!active) return;

      if (apiError || !data) {
        setError("Failed to load decision sessions.");
        setLoadingList(false);
        return;
      }

      setSessions(data.sessions);
      if (data.sessions.length > 0) {
        setSelectedId((prev) => prev ?? data.sessions[0].session_id);
      }
      setLoadingList(false);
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
        setLoadingDetail(false);
        return;
      }

      setSelectedDetail(data);
      setLoadingDetail(false);
    }

    loadSessionDetail(selectedId);
    return () => {
      active = false;
    };
  }, [selectedId]);

  async function handleApprove(sessionId: string) {
    setApproving(true);
    setError(null);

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
      setApproving(false);
      return;
    }

    setSessions((prev) =>
      prev.map((s) =>
        s.session_id === sessionId
          ? { ...s, status: data.status, reminder_due: false }
          : s,
      ),
    );

    setSelectedDetail((prev) =>
      prev && prev.session_id === sessionId
        ? { ...prev, status: data.status, reminder_due: false }
        : prev,
    );

    setApproving(false);
  }

  const detailOptions = selectedDetail?.options ?? [];

  return (
    <div className="mx-auto max-w-6xl px-4 py-8">
      <div className="mb-6">
        <h1 className="text-2xl font-bold tracking-tight text-slate-900">
          Decision History
        </h1>
        <p className="mt-1 text-sm text-slate-600">
          Review past sessions, inspect saved conversations, and approve pending
          decisions.
        </p>
      </div>

      <ReminderCard sessions={sessions} onSelectSession={setSelectedId} />

      {error && (
        <div className="mb-4 rounded-md border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
          {error}
        </div>
      )}

      {loadingList ? (
        <p className="text-sm text-slate-500">Loading sessions...</p>
      ) : sessions.length === 0 ? (
        <div className="rounded-lg border border-dashed border-slate-300 p-8 text-center text-sm text-slate-500">
          No decision sessions recorded yet.
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-6 md:grid-cols-3">
          <div className="space-y-2 md:col-span-1">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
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
                      className={`w-full rounded-lg border p-3 text-left transition ${
                        isSelected
                          ? "border-slate-900 bg-slate-900 text-white shadow-sm"
                          : "border-slate-200 bg-white text-slate-900 hover:border-slate-300 hover:bg-slate-50"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="truncate font-medium">
                          {session.name || "Untitled session"}
                        </span>
                        <span
                          className={`shrink-0 rounded-full border px-2 py-0.5 text-xs font-medium capitalize ${
                            isSelected
                              ? "border-white/30 bg-white/15 text-white"
                              : statusBadgeClasses(session.status)
                          }`}
                        >
                          {session.status}
                        </span>
                      </div>
                      <p
                        className={`mt-1 truncate text-xs ${
                          isSelected ? "text-slate-300" : "text-slate-500"
                        }`}
                      >
                        {session.decision_text}
                      </p>
                      <p className="mt-1 text-[11px] text-slate-400">
                        {formatDate(session.decision_date)}
                      </p>
                    </button>
                  </li>
                );
              })}
            </ul>
          </div>

          <div className="md:col-span-2">
            {loadingDetail ? (
              <div className="rounded-lg border border-slate-200 bg-white p-6 text-sm text-slate-500">
                Loading session details...
              </div>
            ) : !selectedDetail ? (
              <div className="rounded-lg border border-slate-200 bg-white p-6 text-sm text-slate-500">
                Select a session from the list to view its details.
              </div>
            ) : (
              <div className="space-y-6 rounded-lg border border-slate-200 bg-white p-6 shadow-sm">
                <div className="flex flex-col gap-3 border-b border-slate-100 pb-4 sm:flex-row sm:items-start sm:justify-between">
                  <div>
                    <div className="flex items-center gap-2">
                      <h2 className="text-xl font-semibold text-slate-900">
                        {selectedDetail.name || "Untitled session"}
                      </h2>
                      <span
                        className={`rounded-full border px-2.5 py-0.5 text-xs font-medium capitalize ${statusBadgeClasses(selectedDetail.status)}`}
                      >
                        {selectedDetail.status}
                      </span>
                    </div>
                    <p className="mt-1 text-xs text-slate-500">
                      Decision date: {formatDate(selectedDetail.decision_date)}
                    </p>
                  </div>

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

                <div>
                  <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                    Context
                  </h3>
                  <p className="mt-1 text-sm leading-relaxed text-slate-700">
                    {selectedDetail.context_paragraph ||
                      "No context provided."}
                  </p>
                </div>

                <div>
                  <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                    Decision
                  </h3>
                  <p className="mt-1 text-sm font-medium text-slate-900">
                    {selectedDetail.decision_text}
                  </p>
                  {detailOptions.length > 0 && (
                    <div className="mt-3">
                      <span className="text-xs font-medium text-slate-500">
                        Options considered:
                      </span>
                      <ul className="mt-1.5 flex flex-wrap gap-2">
                        {detailOptions.map((opt) => (
                          <li
                            key={opt}
                            className="rounded-md border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs text-slate-700"
                          >
                            {opt}
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                </div>

                <div>
                  <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                    Saved Chat
                  </h3>
                  {selectedDetail.saved_chat.length === 0 ? (
                    <p className="mt-2 text-sm text-slate-500">
                      No chat messages recorded for this session.
                    </p>
                  ) : (
                    <div className="mt-3 space-y-3 rounded-lg border border-slate-100 bg-slate-50 p-4">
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
                              className={`max-w-[85%] rounded-lg px-3.5 py-2 text-sm ${
                                isUser
                                  ? "bg-slate-900 text-white"
                                  : "border border-slate-200 bg-white text-slate-800"
                              }`}
                            >
                              <p>{msg.text}</p>
                            </div>
                            <span className="mt-1 text-[10px] text-slate-400">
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