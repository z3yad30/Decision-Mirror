import { useEffect, useRef, useState, type FormEvent } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api } from "../api/client";
import AdviceCard from "../components/AdviceCard";
import { Send, Sparkles, ArrowLeft, MessageCircle } from "lucide-react";

type ChatMessage = {
  created_at: string;
  role: "user" | "system";
  text: string;
};

type SessionData = {
  context_paragraph?: string | null;
  decision_date: string;
  decision_id: string;
  decision_text: string;
  name?: string | null;
  options?: string[] | null;
  reminder_due: boolean;
  saved_chat: ChatMessage[];
  session_id: string;
  status: "pending" | "approved" | "rejected";
};

type AdviceData = {
  pattern: string;
  tension: string;
  options: string[];
  ranked_options: {
    option: string;
    rank: number;
    justification: string;
  }[];
};

export function Chat() {
  const { sessionId } = useParams<{ sessionId: string }>();
  const navigate = useNavigate();

  const [session, setSession] = useState<SessionData | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");

  const [loading, setLoading] = useState(true);
  const [sending, setSending] = useState(false);
  const [loadingAdvice, setLoadingAdvice] = useState(false);
  const [decisionLoading, setDecisionLoading] = useState(false);

  const [error, setError] = useState("");
  const [decisionMessage, setDecisionMessage] = useState("");
  const [readyToConsolidate, setReadyToConsolidate] = useState(false);
  const [advice, setAdvice] = useState<AdviceData | null>(null);

  const messagesEndRef = useRef<HTMLDivElement>(null);

  // Load session details and restore previous chat state
  useEffect(() => {
    if (!sessionId) {
      setError("Session ID is missing.");
      setLoading(false);
      return;
    }

    let cancelled = false;

    async function loadSession() {
      try {
        setLoading(true);
        setError("");

        const { data, error } = await api.GET(
          "/sessions/{session_id}",
          {
            params: {
              path: { session_id: sessionId! },
            },
          }
        );

        if (error) {
          throw new Error("Unable to load this session.");
        }

        if (!data) {
          throw new Error("Session data was not found.");
        }

        if (!cancelled) {
          setSession(data);
          setMessages(data.saved_chat ?? []);

          // Restore chat readiness after refresh
          const savedReadyState = localStorage.getItem(
            `decision_mirror_ready_${sessionId}`
          );

          setReadyToConsolidate(savedReadyState === "true");
        }
      } catch (err) {
        if (!cancelled) {
          setError(
            err instanceof Error
              ? err.message
              : "Something went wrong while loading the session."
          );
        }
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    }

    loadSession();

    return () => {
      cancelled = true;
    };
  }, [sessionId]);

  // Scroll to the latest message
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({
      behavior: "smooth",
    });
  }, [messages]);

  // Send a new message
  async function handleSendMessage(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();

    const message = input.trim();

    if (!message || !sessionId || sending || readyToConsolidate) {
      return;
    }

    try {
      setSending(true);
      setError("");

      const { data, error } = await api.POST(
        "/sessions/{session_id}/messages",
        {
          params: {
            path: { session_id: sessionId },
          },
          body: {
            message,
          },
        }
      );

      if (error) {
        throw new Error("Unable to send your message. Please try again.");
      }

      if (!data) {
        throw new Error("No response was received.");
      }

      setMessages((previousMessages) => [
        ...previousMessages,
        data.user_message,
        data.assistant_message,
      ]);

      setInput("");

      // Update and save chat readiness
      setReadyToConsolidate(data.ready_to_consolidate);

      localStorage.setItem(
        `decision_mirror_ready_${sessionId}`,
        String(data.ready_to_consolidate)
      );
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Something went wrong. Please try again."
      );
    } finally {
      setSending(false);
    }
  }

  // Request advice from the API
  async function handleGetAdvice() {
    if (!sessionId || loadingAdvice || session?.status !== "pending") {
      return;
    }

    try {
      setLoadingAdvice(true);
      setError("");

      const { data, error } = await api.POST(
        "/sessions/{session_id}/advice",
        {
          params: {
            path: { session_id: sessionId },
          },
        }
      );

      if (error) {
        throw new Error("Unable to generate advice.");
      }

      if (!data) {
        throw new Error("No advice was received.");
      }

      setAdvice(data);
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Something went wrong while generating advice."
      );
    } finally {
      setLoadingAdvice(false);
    }
  }

  // Approve the decision
  async function handleApprove() {
    if (!sessionId || decisionLoading || session?.status !== "pending") {
      return;
    }

    try {
      setDecisionLoading(true);
      setError("");
      setDecisionMessage("");

      const { data, error } = await api.POST(
        "/sessions/{session_id}/approve",
        {
          params: {
            path: { session_id: sessionId },
          },
          body: {},
        }
      );

      if (error || !data) {
        throw new Error("Unable to approve this decision.");
      }

      setSession((previous) =>
        previous
          ? { ...previous, status: data.status }
          : previous
      );

      setDecisionMessage("Your decision has been approved successfully.");
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Something went wrong while approving the decision."
      );
    } finally {
      setDecisionLoading(false);
    }
  }

  // Reject the decision
  async function handleReject() {
    if (!sessionId || decisionLoading || session?.status !== "pending") {
      return;
    }

    try {
      setDecisionLoading(true);
      setError("");
      setDecisionMessage("");

      const { data, error } = await api.POST(
        "/sessions/{session_id}/reject",
        {
          params: {
            path: { session_id: sessionId },
          },
          body: {},
        }
      );

      if (error || !data) {
        throw new Error("Unable to reject this decision.");
      }

      setSession((previous) =>
        previous
          ? { ...previous, status: data.status }
          : previous
      );

      setDecisionMessage("Your decision has been rejected.");
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Something went wrong while rejecting the decision."
      );
    } finally {
      setDecisionLoading(false);
    }
  }

  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#f5f5f7]">
        <div className="text-center">
          <div className="mx-auto mb-4 h-10 w-10 animate-spin rounded-full border-4 border-[#e5ddf5] border-t-[#8175ad]" />
          <p className="text-sm font-medium text-[#777387]">
            Loading your conversation...
          </p>
        </div>
      </div>
    );
  }

  if (error && !session) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#f5f5f7] p-6">
        <div className="max-w-md rounded-3xl bg-white p-8 text-center shadow-sm">
          <p className="mb-4 text-red-600">{error}</p>

          <button
            onClick={() => navigate(-1)}
            className="rounded-xl bg-[#8175ad] px-6 py-3 text-white"
          >
            Go Back
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-[#f5f5f7] px-4 py-6 md:px-8">
      <div className="mx-auto flex min-h-[calc(100vh-48px)] max-w-7xl flex-col">

        {/* Header */}
        <header className="mb-6 flex items-center justify-between">
          <button
            onClick={() => navigate(-1)}
            className="flex items-center gap-2 rounded-xl px-3 py-2 text-sm font-medium text-[#777387] transition hover:bg-white hover:text-[#292735]"
          >
            <ArrowLeft size={18} />
            Back
          </button>

          <div className="flex items-center gap-2">
            <div className="flex h-10 w-10 items-center justify-center rounded-2xl bg-[#e5ddf5] text-[#8175ad]">
              <Sparkles size={21} />
            </div>

            <div>
              <h1 className="text-lg font-bold text-[#292735]">
                Decision Mirror
              </h1>
              <p className="text-xs text-[#9995a6]">
                Your reflection space
              </p>
            </div>
          </div>

          <div className="hidden items-center gap-2 rounded-full bg-[#eeebf7] px-4 py-2 text-xs font-semibold text-[#8175ad] sm:flex">
            <span className="h-2 w-2 rounded-full bg-[#8175ad]" />
            Active Session
          </div>
        </header>

        {/* Main Content */}
        <div className="grid flex-1 gap-6 lg:grid-cols-[320px_1fr]">

          {/* Session Information */}
          <aside className="h-fit rounded-3xl border border-[#eceaf1] bg-white p-6 shadow-sm">
            <div className="mb-5 flex items-center gap-3">
              <div className="flex h-11 w-11 items-center justify-center rounded-2xl bg-[#eeebf7] text-[#8175ad]">
                <MessageCircle size={21} />
              </div>

              <div>
                <h2 className="font-bold text-[#292735]">
                  Your Decision
                </h2>
                <p className="text-xs text-[#9995a6]">
                  Session details
                </p>
              </div>
            </div>

            <h3 className="mb-2 text-sm font-semibold text-[#8175ad]">
              {session?.name || "Decision Session"}
            </h3>

            <p className="mb-5 text-sm leading-7 text-[#777387]">
              {session?.context_paragraph ||
                session?.decision_text ||
                "No decision context available."}
            </p>

            <div className="mb-3 h-px bg-[#eeebf2]" />

            <h3 className="mb-3 text-sm font-bold text-[#292735]">
              Your Options
            </h3>

            {session?.options && session.options.length > 0 ? (
              <div className="space-y-2">
                {session.options.map((option, index) => (
                  <div
                    key={index}
                    className="flex items-center gap-3 rounded-xl bg-[#f7f5fb] p-3"
                  >
                    <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-[#e5ddf5] text-xs font-bold text-[#8175ad]">
                      {index + 1}
                    </span>

                    <span className="text-sm text-[#5f5b6e]">
                      {option}
                    </span>
                  </div>
                ))}
              </div>
            ) : (
              <p className="text-sm text-[#9995a6]">
                No options added.
              </p>
            )}

            <div className="mt-6 rounded-2xl bg-[#f7f5fb] p-4">
              <div className="mb-2 flex items-center gap-2 text-[#8175ad]">
                <Sparkles size={16} />
                <span className="text-xs font-bold">
                  Remember
                </span>
              </div>

              <p className="text-xs leading-6 text-[#777387]">
                There is no need to rush. Take your time to explore your
                thoughts and understand what matters to you.
              </p>
            </div>
          </aside>

          {/* Chat Section */}
          <main className="flex min-h-[650px] flex-col overflow-hidden rounded-3xl border border-[#eceaf1] bg-white shadow-sm">

            {/* Chat Header */}
            <div className="flex flex-wrap items-center justify-between gap-4 border-b border-[#eeebf2] px-6 py-5">
              <div className="flex items-center gap-3">
                <div className="flex h-11 w-11 items-center justify-center rounded-2xl bg-gradient-to-br from-[#e5ddf5] to-[#d9d1ec] text-[#8175ad]">
                  <Sparkles size={22} />
                </div>

                <div>
                  <h2 className="font-bold text-[#292735]">
                    Let's explore your decision
                  </h2>
                  <p className="text-xs text-[#9995a6]">
                    A space to reflect, not to judge.
                  </p>
                </div>
              </div>

              {/* Get Advice Button */}
              <button
                type="button"
                onClick={handleGetAdvice}
                disabled={loadingAdvice || session?.status !== "pending"}
                className="flex items-center justify-center gap-2 rounded-xl bg-[#8175ad] px-5 py-3 text-sm font-semibold text-white transition hover:bg-[#706396] disabled:cursor-not-allowed disabled:opacity-50"
              >
                <Sparkles size={17} />
                {loadingAdvice ? "Generating..." : "Get Advice"}
              </button>
            </div>

            {/* Messages */}
            <div className="flex-1 space-y-6 overflow-y-auto bg-[#fcfbfd] p-5 md:p-7">

              {/* Welcome Message */}
              <div className="flex items-start gap-3">
                <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-[#e5ddf5] text-[#8175ad]">
                  <Sparkles size={17} />
                </div>

                <div className="max-w-[85%] rounded-2xl rounded-tl-sm border border-[#eeeaf6] bg-white p-4 shadow-sm">
                  <p className="text-sm leading-7 text-[#5f5b6e]">
                    Welcome! I'm here to help you explore your decision.
                    Let's take a closer look at your thoughts, feelings,
                    and the factors influencing your choices.
                  </p>
                </div>
              </div>

              {/* Conversation History */}
              {messages.map((message, index) => {
                const isUser = message.role === "user";

                return (
                  <div
                    key={`${message.created_at}-${index}`}
                    className={`flex items-start gap-3 ${
                      isUser ? "flex-row-reverse" : ""
                    }`}
                  >
                    {!isUser && (
                      <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-[#e5ddf5] text-[#8175ad]">
                        <Sparkles size={17} />
                      </div>
                    )}

                    <div
                      className={`max-w-[85%] rounded-2xl p-4 shadow-sm ${
                        isUser
                          ? "rounded-tr-sm bg-[#8175ad] text-white"
                          : "rounded-tl-sm border border-[#eeeaf6] bg-white text-[#5f5b6e]"
                      }`}
                    >
                      <p className="whitespace-pre-wrap text-sm leading-7">
                        {message.text}
                      </p>

                      <p
                        className={`mt-2 text-[10px] ${
                          isUser ? "text-white/70" : "text-[#aaa5b5]"
                        }`}
                      >
                        {new Date(message.created_at).toLocaleTimeString(
                          [],
                          {
                            hour: "2-digit",
                            minute: "2-digit",
                          }
                        )}
                      </p>
                    </div>
                  </div>
                );
              })}

              {/* Sending Indicator */}
              {sending && (
                <div className="flex items-start gap-3">
                  <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-[#e5ddf5] text-[#8175ad]">
                    <Sparkles size={17} />
                  </div>

                  <div className="rounded-2xl rounded-tl-sm bg-[#f1eef8] px-5 py-4">
                    <div className="flex gap-1">
                      <span className="h-2 w-2 animate-bounce rounded-full bg-[#8175ad]" />
                      <span className="h-2 w-2 animate-bounce rounded-full bg-[#8175ad] [animation-delay:150ms]" />
                      <span className="h-2 w-2 animate-bounce rounded-full bg-[#8175ad] [animation-delay:300ms]" />
                    </div>
                  </div>
                </div>
              )}

              <div ref={messagesEndRef} />
            </div>

            {/* Consolidation Notice */}
            {readyToConsolidate && (
              <div className="border-t border-[#e9e2f4] bg-[#f4f0fa] p-5">
                <div className="flex items-start gap-3">
                  <Sparkles className="mt-1 shrink-0 text-[#8175ad]" />

                  <div>
                    <h3 className="font-bold text-[#292735]">
                      Ready for the next step!
                    </h3>

                    <p className="mt-1 text-sm leading-6 text-[#777387]">
                      We've gathered enough reflections to move toward
                      understanding your decision.
                    </p>
                  </div>
                </div>
              </div>
            )}

            {/* Error Message */}
            {error && session && (
              <div className="mx-5 mt-3 rounded-xl bg-red-50 p-3 text-sm text-red-600">
                {error}
              </div>
            )}

            {/* Message Input */}
            <form
              onSubmit={handleSendMessage}
              className="border-t border-[#eeebf2] bg-white p-4 md:p-5"
            >
              <div className="flex items-end gap-3 rounded-2xl border border-[#e8e4ef] bg-[#faf9fc] p-2 transition focus-within:border-[#a79bc9]">
                <textarea
                  value={input}
                  onChange={(event) => setInput(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter" && !event.shiftKey) {
                      event.preventDefault();
                      event.currentTarget.form?.requestSubmit();
                    }
                  }}
                  placeholder={
                    readyToConsolidate
                      ? "Your reflection is ready for the next step."
                      : "Share what's on your mind..."
                  }
                  disabled={
                    sending ||
                    readyToConsolidate ||
                    session?.status !== "pending"
                  }
                  rows={1}
                  className="max-h-32 min-h-[44px] flex-1 resize-none bg-transparent px-3 py-3 text-sm text-[#292735] outline-none placeholder:text-[#aaa5b5] disabled:cursor-not-allowed"
                />

                <button
                  type="submit"
                  disabled={
                    !input.trim() ||
                    sending ||
                    readyToConsolidate ||
                    session?.status !== "pending"
                  }
                  className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-[#8175ad] text-white transition hover:bg-[#706396] disabled:cursor-not-allowed disabled:opacity-40"
                  aria-label="Send message"
                >
                  <Send size={18} />
                </button>
              </div>

              <p className="mt-3 text-center text-[11px] text-[#aaa5b5]">
                Your thoughts matter. Take your time.
              </p>
            </form>

            {/* Advice Result and Decision Actions */}
            {advice && (
              <div className="border-t border-[#eeebf2] bg-[#fcfbfd] p-4 md:p-6">
                <AdviceCard advice={advice} />

                {session?.status === "pending" && (
                  <div className="mt-6 rounded-2xl border border-[#eceaf1] bg-white p-6">
                    <h3 className="mb-2 text-lg font-bold text-[#292735]">
                      Ready to make your decision?
                    </h3>

                    <p className="mb-5 text-sm leading-6 text-[#777387]">
                      Take your time. Choose the option that feels right for you.
                    </p>

                    <div className="flex flex-wrap gap-3">
                      <button
                        type="button"
                        onClick={handleApprove}
                        disabled={decisionLoading}
                        className="rounded-xl bg-[#8175ad] px-6 py-3 text-sm font-semibold text-white transition hover:bg-[#706396] disabled:cursor-not-allowed disabled:opacity-50"
                      >
                        {decisionLoading ? "Please wait..." : "Approve Decision"}
                      </button>

                      <button
                        type="button"
                        onClick={handleReject}
                        disabled={decisionLoading}
                        className="rounded-xl border border-[#e5ddf5] bg-white px-6 py-3 text-sm font-semibold text-[#8175ad] transition hover:bg-[#f7f5fb] disabled:cursor-not-allowed disabled:opacity-50"
                      >
                        Reject Decision
                      </button>
                    </div>
                  </div>
                )}
              </div>
            )}

            {/* Session Status - Independent from Advice */}
            {session?.status === "approved" && (
              <div className="border-t border-[#eeebf2] bg-[#fcfbfd] p-4 md:p-6">
                <div className="rounded-2xl bg-[#eeebf7] p-5">
                  <h3 className="font-bold text-[#706396]">
                    Decision Approved
                  </h3>

                  <p className="mt-1 text-sm text-[#777387]">
                    This decision has been approved successfully.
                  </p>
                </div>
              </div>
            )}

            {session?.status === "rejected" && (
              <div className="border-t border-[#eeebf2] bg-[#fcfbfd] p-4 md:p-6">
                <div className="rounded-2xl bg-[#f7f5fb] p-5">
                  <h3 className="font-bold text-[#706396]">
                    Decision Rejected
                  </h3>

                  <p className="mt-1 text-sm text-[#777387]">
                    This decision has been rejected.
                  </p>
                </div>
              </div>
            )}

            {decisionMessage && (
              <div className="mx-5 mb-4 rounded-xl bg-[#eeebf7] p-4 text-sm font-medium text-[#706396]">
                {decisionMessage}
              </div>
            )}
          </main>
        </div>
      </div>
    </div>
  );
}