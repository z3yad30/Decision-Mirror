import { useEffect, useRef, useState, type FormEvent } from "react";

import { saveDraft, takeDraft } from "../api/client";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, errorMessage } from "../api/client";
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
  // True when the approval's analysis did not run, so the profile did not move.
  needs_retry?: boolean;
};

type AdviceData = {
  pattern: string;
  tension: string;
  options: string[];
  ranked_options?: {
    option: string;
    rank: number;
    justification: string;
  }[];
  basis?: { id: string; label: string; text: string; cited?: boolean }[];
  history_level?: "no_data" | "quiz_only" | "few_decisions" | "established" | null;
};

export function Chat() {
  const { sessionId } = useParams<{ sessionId: string }>();

  // A draft survives the sign-in a 401 forces: it is kept per session and
  // restored when the person comes back to this screen.
  useEffect(() => {
    if (!sessionId) return;
    const kept = takeDraft(sessionId);
    if (kept) {
      setInput(kept);
    }
  }, [sessionId]);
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
  // The decision is saved but the analysis behind it did not run, so the
  // profile did not change. The screen says so and offers the retry.
  const [analysisFailed, setAnalysisFailed] = useState(false);
  const [advice, setAdvice] = useState<AdviceData | null>(null);
  const [openingChat, setOpeningChat] = useState(false);

  const lastReading = [...messages]
    .reverse()
    .find((message) => message.text.startsWith("Here's what I'm noticing:"));

  /**
   * The stored reading as the panel needs it. Opening the panel shows what is
   * already in the conversation; it never asks the model for anything.
   */
  function readingFromMessage(text: string): AdviceData | null {
    const body = text.replace(/^Here's what I'm noticing:\s*/, "").trim();

    if (!body) return null;

    const [pattern, ...rest] = body.split("\n\n");

    return {
      pattern: pattern.trim(),
      tension: rest.join("\n\n").trim(),
      options: session?.options ?? [],
    };
  }

  const messagesEndRef = useRef<HTMLDivElement>(null);
  // One advice request at a time: a click and the automatic request after a
  // ready turn must not both ask for a reading.
  const adviceInFlight = useRef(false);

  /**
   * Ask the API to open the conversation. The assistant already has the
   * session's context, so it writes the first message; the person does not.
   */
  async function startConversation() {
    if (!sessionId || openingChat) {
      return;
    }

    setOpeningChat(true);

    try {
      const { data, error: apiError, response } = await api.POST(
        "/sessions/{session_id}/opening",
        { params: { path: { session_id: sessionId } } },
      );

      if (apiError || !data) {
        setError(
          errorMessage(
            response.status,
            apiError,
            "The assistant could not open this conversation. Is the API running?",
          ),
        );
        return;
      }

      setError("");
      setMessages(data.saved_chat ?? []);
    } catch {
      setError(
        "We could not reach the server, so the assistant has not opened the conversation.",
      );
    } finally {
      setOpeningChat(false);
    }
  }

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
          const savedMessages = data.saved_chat ?? [];

          setSession(data);
          setMessages(savedMessages);

          if (savedMessages.length === 0 && data.status === "pending") {
            void startConversation();
          }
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

    if (!message || !sessionId || sending) {
      return;
    }

    // The person's own message appears the moment they send it, so a slow reply
    // never looks like a lost message. It is replaced by the stored pair when
    // the reply lands, and taken back out if the send fails.
    const pendingMessage: ChatMessage = {
      created_at: new Date().toISOString(),
      role: "user",
      text: message,
    };

    try {
      setSending(true);
      setError("");
      setMessages((previousMessages) => [...previousMessages, pendingMessage]);
      setInput("");

      const { data, error, response } = await api.POST(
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
        throw new Error(
          errorMessage(
            response.status,
            error,
            "Your message did not go through. Please try again.",
          ),
        );
      }

      if (!data) {
        throw new Error("No response was received.");
      }

      setMessages((previousMessages) => [
        ...previousMessages.filter((item) => item !== pendingMessage),
        data.user_message,
        data.assistant_message,
      ]);

      // The interviewer never just stops: when it has what it needs it says it
      // is writing the reading, and the reading is written into the
      // conversation straight away.
      if (data.ready_to_consolidate) {
        void handleGetAdvice();
      }
    } catch (err) {
      setMessages((previousMessages) =>
        previousMessages.filter((item) => item !== pendingMessage)
      );
      setInput(message);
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
    if (!sessionId || loadingAdvice || adviceInFlight.current) {
      return;
    }

    try {
      adviceInFlight.current = true;
      setLoadingAdvice(true);
      setError("");

      const { data, error, response } = await api.POST(
        "/sessions/{session_id}/advice",
        {
          params: {
            path: { session_id: sessionId },
          },
        }
      );

      if (error) {
        throw new Error(
          errorMessage(
            response.status,
            error,
            "The reading could not be written. Nothing was saved; try again.",
          ),
        );
      }

      if (!data) {
        throw new Error("No advice was received.");
      }

      setAdvice(data);

      // The reading is also written into the conversation, so pull it in.
      const refreshed = await api.GET("/sessions/{session_id}", {
        params: { path: { session_id: sessionId } },
      });

      if (refreshed.data) {
        setMessages(refreshed.data.saved_chat ?? []);
      }
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Something went wrong while generating advice."
      );
    } finally {
      adviceInFlight.current = false;
      setLoadingAdvice(false);
    }
  }

  // Approve the decision
  // Stage 5: the option the person says they chose, kept as the exact stored
  // option text so the backend can match it.
  const [chosenOption, setChosenOption] = useState<string | null>(null);

  useEffect(() => {
    setAnalysisFailed(session?.needs_retry === true);
  }, [session?.needs_retry]);

  // A choice belongs to one session. When the conversation moves to another
  // session, the pick starts empty again.
  useEffect(() => {
    setChosenOption(null);
  }, [sessionId]);

  async function handleApprove() {
    if (!sessionId || decisionLoading || session?.status !== "pending") {
      return;
    }

    try {
      setDecisionLoading(true);
      setError("");
      setDecisionMessage("");

      const { data, error, response } = await api.POST(
        "/sessions/{session_id}/approve",
        {
          params: {
            path: { session_id: sessionId },
          },
          // Stage 5: the option the person picked, or null when they have not
          // decided. The backend refuses anything that is not a stored option.
          body: { chosen_option: chosenOption },
        }
      );

      if (error || !data) {
        throw new Error(
          errorMessage(
            response.status,
            error,
            "This decision could not be approved. Nothing was saved; try again.",
          ),
        );
      }

      const needsRetry = data.needs_retry === true || data.extraction_ok === false;

      setSession((previous) =>
        previous
          ? { ...previous, status: data.status, needs_retry: needsRetry }
          : previous
      );
      setAnalysisFailed(needsRetry);

      // Never claim the profile changed when the analysis did not run.
      setDecisionMessage(
        needsRetry
          ? ""
          : data.chosen_option
            ? `Your decision has been approved. You noted that you are going with: ${data.chosen_option}.`
            : "Your decision has been approved. You have not noted an option yet, and you can add one later.",
      );

      // Read the session back, so the page shows what the server stored (the
      // status, the conversation and the reading) instead of a guess that only
      // catches up on the next visit.
      const refreshed = await api.GET("/sessions/{session_id}", {
        params: { path: { session_id: sessionId } },
      });

      if (refreshed.data) {
        setSession(refreshed.data);
        setMessages(refreshed.data.saved_chat ?? []);
      }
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

      const { data, error, response } = await api.POST(
        "/sessions/{session_id}/reject",
        {
          params: {
            path: { session_id: sessionId },
          },
          body: {},
        }
      );

      if (error || !data) {
        throw new Error(
          errorMessage(
            response.status,
            error,
            "This decision could not be rejected. Nothing was saved; try again.",
          ),
        );
      }

      setSession((previous) =>
        previous
          ? { ...previous, status: data.status }
          : previous
      );

      setDecisionMessage("Your decision has been rejected.");

      const refreshed = await api.GET("/sessions/{session_id}", {
        params: { path: { session_id: sessionId } },
      });

      if (refreshed.data) {
        setSession(refreshed.data);
        setMessages(refreshed.data.saved_chat ?? []);
      }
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
      <div className="flex min-h-[60vh] items-center justify-center">
        <div className="text-center">
          <div className="mx-auto mb-4 h-10 w-10 animate-spin rounded-full border-4 border-[var(--dm-line)] border-t-[#8175ad]" />
          <p className="text-sm font-medium text-[var(--dm-ink-2)]">
            Loading your conversation...
          </p>
        </div>
      </div>
    );
  }

  if (error && !session) {
    return (
      <div className="flex min-h-[60vh] items-center justify-center p-6">
        <div className="max-w-md rounded-3xl dm-surface p-8 text-center shadow-sm">
          <p className="mb-4 text-red-600 dark:text-red-300">{error}</p>

          <button
            onClick={() => navigate(-1)}
            className="rounded-xl bg-[var(--dm-primary)] px-6 py-3 text-white"
          >
            Go Back
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="pb-4">
      <div className="mx-auto flex min-h-[70vh] max-w-6xl flex-col">

        {/* Header */}
        <div className="mb-5 flex items-center justify-between gap-3">
          <button
            onClick={() => navigate(-1)}
            className="flex items-center gap-2 rounded-xl px-3 py-2 text-sm font-medium text-[var(--dm-ink-2)] transition hover:dm-surface hover:text-[var(--dm-ink)]"
          >
            <ArrowLeft size={18} />
            Back
          </button>

          <div className="flex items-center gap-2 rounded-full bg-[var(--dm-chip)] px-4 py-2 text-xs font-semibold text-[var(--dm-accent)]">
            <span className="h-2 w-2 rounded-full bg-[var(--dm-primary)]" />
            {session?.status === "approved"
              ? "Approved"
              : session?.status === "rejected"
                ? "Rejected"
                : "Active session"}
          </div>
        </div>

        {/* Main Content */}
        <div className="grid flex-1 gap-6 lg:grid-cols-[320px_1fr]">

          {/* Session Information */}
          <aside className="h-fit rounded-3xl border border-[var(--dm-line)] dm-surface p-6 shadow-sm">
            <div className="mb-5 flex items-center gap-3">
              <div className="flex h-11 w-11 items-center justify-center rounded-2xl bg-[var(--dm-chip)] text-[var(--dm-accent)]">
                <MessageCircle size={21} />
              </div>

              <div>
                <h2 className="dm-display text-xl text-[var(--dm-ink)]">
                  Your Decision
                </h2>
                <p className="text-xs text-[var(--dm-ink-2)]">
                  Session details
                </p>
              </div>
            </div>

            <h3 className="mb-2 text-sm font-semibold text-[var(--dm-accent)]">
              {session?.name || "Decision Session"}
            </h3>

            <p className="mb-5 text-sm leading-7 text-[var(--dm-ink-2)]">
              {session?.context_paragraph ||
                session?.decision_text ||
                "No decision context available."}
            </p>

            <div className="mb-3 h-px bg-[var(--dm-surface-2)]" />

            <h3 className="mb-3 text-sm font-bold text-[var(--dm-ink)]">
              Your Options
            </h3>

            {session?.options && session.options.length > 0 ? (
              <div className="space-y-2">
                {session.options.map((option, index) => (
                  <div
                    key={index}
                    className="flex items-center gap-3 rounded-xl bg-[var(--dm-surface-2)] p-3"
                  >
                    <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-[var(--dm-chip)] text-xs font-bold text-[var(--dm-accent)]">
                      {index + 1}
                    </span>

                    <span className="text-sm text-[var(--dm-ink-2)]">
                      {option}
                    </span>
                  </div>
                ))}
              </div>
            ) : (
              <p className="text-sm text-[var(--dm-ink-2)]">
                No options added.
              </p>
            )}

            <div className="mt-6 rounded-2xl bg-[var(--dm-surface-2)] p-4">
              <div className="mb-2 flex items-center gap-2 text-[var(--dm-accent)]">
                <Sparkles size={16} />
                <span className="text-xs font-bold">
                  Remember
                </span>
              </div>

              <p className="text-xs leading-6 text-[var(--dm-ink-2)]">
                There is no need to rush. Take your time to explore your
                thoughts and understand what matters to you.
              </p>
            </div>
          </aside>

          {/* Chat Section */}
          <section className="flex min-h-[560px] flex-col overflow-hidden rounded-3xl border border-[var(--dm-line)] dm-surface shadow-sm">

            {/* Chat Header */}
            <div className="flex flex-wrap items-center justify-between gap-4 border-b border-[var(--dm-line)] px-6 py-5">
              <div className="flex items-center gap-3">
                <div className="flex h-11 w-11 items-center justify-center rounded-2xl bg-gradient-to-br from-[#e5ddf5] to-[#d9d1ec] text-[var(--dm-accent)]">
                  <Sparkles size={22} />
                </div>

                <div>
                  <h2 className="dm-display text-2xl text-[var(--dm-ink)]">
                    Let's explore your decision
                  </h2>
                  <p className="text-xs text-[var(--dm-ink-2)]">
                    A space to reflect, not to judge.
                  </p>
                </div>
              </div>

              {/* Get Advice Button */}
              <button
                type="button"
                onClick={handleGetAdvice}
                disabled={loadingAdvice}
                className="flex items-center justify-center gap-2 rounded-xl bg-[var(--dm-primary)] px-5 py-3 text-sm font-semibold text-white transition hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50"
              >
                <Sparkles size={17} />
                {loadingAdvice ? "Generating..." : "Get Advice"}
              </button>
            </div>

            {/* Messages */}
            <div className="flex-1 space-y-6 overflow-y-auto bg-[var(--dm-surface-2)] p-5 md:p-7">

              {/* The assistant opens the conversation itself; until it does,
                  say so instead of printing a canned greeting. */}
              {messages.length === 0 && session?.status === "pending" && (
                <div className="flex items-start gap-3">
                  <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-[var(--dm-chip)] text-[var(--dm-accent)]">
                    <Sparkles size={17} />
                  </div>

                  <div className="max-w-[85%] rounded-2xl rounded-tl-sm border border-[var(--dm-line)] dm-surface p-4 shadow-sm">
                    <p className="text-sm leading-7 text-[var(--dm-ink-2)]">
                      {openingChat
                        ? "Reading your context and writing the first question..."
                        : "The assistant has not opened this conversation yet."}
                    </p>

                    {!openingChat && (
                      <button
                        type="button"
                        onClick={() => void startConversation()}
                        className="mt-3 rounded-lg bg-[var(--dm-primary)] px-4 py-2 text-xs font-bold text-white transition hover:opacity-90"
                      >
                        Open the conversation
                      </button>
                    )}
                  </div>
                </div>
              )}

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
                      <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-[var(--dm-chip)] text-[var(--dm-accent)]">
                        <Sparkles size={17} />
                      </div>
                    )}

                    <div
                      className={`max-w-[85%] rounded-2xl p-4 shadow-sm ${
                        isUser
                          ? "rounded-tr-sm bg-[var(--dm-primary)] text-white"
                          : "rounded-tl-sm border border-[var(--dm-line)] dm-surface text-[var(--dm-ink-2)]"
                      }`}
                    >
                      <p className="whitespace-pre-wrap text-sm leading-7">
                        {message.text}
                      </p>

                      <p
                        className={`mt-2 text-[10px] ${
                          isUser ? "text-white/70" : "text-[var(--dm-ink-2)]"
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

              {/* The interviewer said it is writing the reading; the dots show
                  it is still working rather than a sentence it did not say. */}
              {(sending || loadingAdvice) && (
                <div className="flex items-start gap-3">
                  <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-[var(--dm-chip)] text-[var(--dm-accent)]">
                    <Sparkles size={17} />
                  </div>

                  <div className="rounded-2xl rounded-tl-sm bg-[var(--dm-surface-2)] px-5 py-4">
                    <div className="flex gap-1">
                      <span className="h-2 w-2 animate-bounce rounded-full bg-[var(--dm-primary)]" />
                      <span className="h-2 w-2 animate-bounce rounded-full bg-[var(--dm-primary)] [animation-delay:150ms]" />
                      <span className="h-2 w-2 animate-bounce rounded-full bg-[var(--dm-primary)] [animation-delay:300ms]" />
                    </div>
                  </div>
                </div>
              )}

              <div ref={messagesEndRef} />
            </div>

            {/* Error Message */}
            {error && session && (
              <div className="mx-5 mt-3 rounded-xl bg-red-50 dark:bg-red-500/15 p-3 text-sm text-red-600 dark:text-red-300">
                {error}
              </div>
            )}

            {/* Message Input */}
            <form
              onSubmit={handleSendMessage}
              className="border-t border-[var(--dm-line)] dm-surface p-4 md:p-5"
            >
              <div className="flex items-end gap-3 rounded-2xl border border-[var(--dm-line)] bg-[var(--dm-surface-2)] p-2 transition focus-within:border-[var(--dm-line)]">
                <textarea
                  value={input}
                  onChange={(event) => {
                    setInput(event.target.value);
                    if (sessionId) {
                      saveDraft(sessionId, event.target.value);
                    }
                  }}
                  onKeyDown={(event) => {
                    if (event.key === "Enter" && !event.shiftKey) {
                      event.preventDefault();
                      event.currentTarget.form?.requestSubmit();
                    }
                  }}
                  placeholder="Share your thoughts..."
                  disabled={sending || session?.status !== "pending"}
                  rows={1}
                  className="max-h-32 min-h-[44px] flex-1 resize-none bg-transparent px-3 py-3 text-sm text-[var(--dm-ink)] outline-none placeholder:text-[var(--dm-ink-2)] disabled:cursor-not-allowed"
                />

                <button
                  type="submit"
                  disabled={
                    !input.trim() || sending || session?.status !== "pending"
                  }
                  className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-[var(--dm-primary)] text-white transition hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-40"
                  aria-label="Send message"
                >
                  <Send size={18} />
                </button>
              </div>

              <p className="mt-3 text-center text-[11px] text-[var(--dm-ink-2)]">
                Your thoughts matter. Take your time.
              </p>
            </form>

            {/* Advice Result and Decision Actions */}
            {(advice || lastReading) && (
              <div className="border-t border-[var(--dm-line)] bg-[var(--dm-surface-2)] p-4 md:p-6">
                {advice ? (
                  <AdviceCard advice={advice} />
                ) : (
                  <div className="dm-card rounded-2xl p-5">
                    <p className="dm-eyebrow mb-2">The reading</p>
                    {/* The reading is already in the conversation above; this
                        block offers it again without printing it twice. */}
                    <p className="text-sm leading-7 text-[var(--dm-ink-2)]">
                      The interviewer has written it in the conversation above.
                    </p>
                    <button
                      type="button"
                      onClick={() => {
                        const stored = lastReading
                          ? readingFromMessage(lastReading.text)
                          : null;

                        if (stored) setAdvice(stored);
                      }}
                      className="mt-4 rounded-xl bg-[var(--dm-primary)] px-5 py-2.5 text-sm font-semibold text-white transition hover:opacity-90"
                    >
                      Open the reading panel
                    </button>
                  </div>
                )}

                {session?.status === "pending" && (
                  <div className="mt-6 rounded-2xl border border-[var(--dm-line)] dm-surface p-6">
                    <h3 className="mb-2 text-lg font-bold text-[var(--dm-ink)]">
                      Ready to make your decision?
                    </h3>

                    <p className="mb-4 text-sm leading-6 text-[var(--dm-ink-2)]">
                      Take your time. When you approve, you can note which
                      option you are going with, or say that you have not
                      decided yet. Nothing is chosen for you.
                    </p>

                    <fieldset className="mb-5">
                      <legend className="mb-2 text-sm font-semibold text-[var(--dm-ink)]">
                        Which option are you going with?
                      </legend>
                      <div className="space-y-2">
                        {(session.options ?? []).map((option, index) => (
                          <label
                            key={`${option}-${index}`}
                            className="flex cursor-pointer items-start gap-3 rounded-xl border border-[var(--dm-line)] bg-[var(--dm-surface)] px-4 py-3 text-sm text-[var(--dm-ink)]"
                          >
                            <input
                              type="radio"
                              name="chosen-option"
                              className="mt-0.5"
                              checked={chosenOption === option}
                              onChange={() => setChosenOption(option)}
                            />
                            <span>{option}</span>
                          </label>
                        ))}
                        <label className="flex cursor-pointer items-start gap-3 rounded-xl border border-[var(--dm-line)] bg-[var(--dm-surface)] px-4 py-3 text-sm text-[var(--dm-ink)]">
                          <input
                            type="radio"
                            name="chosen-option"
                            className="mt-0.5"
                            checked={chosenOption === null}
                            onChange={() => setChosenOption(null)}
                          />
                          <span>I have not decided yet</span>
                        </label>
                      </div>
                    </fieldset>

                    <div className="flex flex-wrap gap-3">
                      <button
                        type="button"
                        onClick={handleApprove}
                        disabled={decisionLoading}
                        className="rounded-xl bg-[var(--dm-primary)] px-6 py-3 text-sm font-semibold text-white transition hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50"
                      >
                        {decisionLoading ? "Please wait..." : "Approve Decision"}
                      </button>

                      <button
                        type="button"
                        onClick={handleReject}
                        disabled={decisionLoading}
                        className="rounded-xl border border-[var(--dm-line)] dm-surface px-6 py-3 text-sm font-semibold text-[var(--dm-accent)] transition hover:bg-[var(--dm-surface-2)] disabled:cursor-not-allowed disabled:opacity-50"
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
              <div className="border-t border-[var(--dm-line)] bg-[var(--dm-surface-2)] p-4 md:p-6">
                <div className="rounded-2xl bg-[var(--dm-chip)] p-5">
                  <h3 className="font-bold text-[var(--dm-accent)]">
                    Decision Approved
                  </h3>

                  {analysisFailed ? (
                    <>
                      <p className="mt-1 text-sm text-[var(--dm-ink-2)]">
                        Your decision is saved. The analysis behind it did not
                        run, so your profile has not changed yet. Nothing was
                        lost: you can run it again.
                      </p>

                      <button
                        type="button"
                        onClick={handleApprove}
                        disabled={decisionLoading}
                        className="mt-3 rounded-xl bg-[var(--dm-primary)] px-5 py-2.5 text-sm font-semibold text-white transition hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50"
                      >
                        {decisionLoading ? "Trying again..." : "Try again"}
                      </button>
                    </>
                  ) : (
                    <p className="mt-1 text-sm text-[var(--dm-ink-2)]">
                      This decision has been approved successfully.
                    </p>
                  )}

                  <Link
                    className="mt-4 inline-flex rounded-xl bg-[var(--dm-primary)] px-5 py-2.5 text-sm font-semibold text-white transition hover:opacity-90"
                    to="/dashboard"
                  >
                    See it in your profile →
                  </Link>
                </div>
              </div>
            )}

            {session?.status === "rejected" && (
              <div className="border-t border-[var(--dm-line)] bg-[var(--dm-surface-2)] p-4 md:p-6">
                <div className="rounded-2xl bg-[var(--dm-surface-2)] p-5">
                  <h3 className="font-bold text-[var(--dm-accent)]">
                    Decision Rejected
                  </h3>

                  <p className="mt-1 text-sm text-[var(--dm-ink-2)]">
                    This decision has been rejected.
                  </p>
                </div>
              </div>
            )}

            {decisionMessage && (
              <div className="mx-5 mb-4 rounded-xl bg-[var(--dm-chip)] p-4 text-sm font-medium text-[var(--dm-accent)]">
                {decisionMessage}
              </div>
            )}
          </section>
        </div>
      </div>
    </div>
  );
}