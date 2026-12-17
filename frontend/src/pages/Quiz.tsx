import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, errorMessage as apiErrorMessage } from "../api/client";
import {
  clearQuizIndex,
  markQuizComplete,
  saveQuizIndex,
  savedQuizIndex,
} from "../lib/journey";
import type { components } from "../api/schema";
import DecisionScenes from "../components/DecisionScenes";

type QuizQuestion = components["schemas"]["QuizQuestion"];
type QuizSubmissionResponse =
  components["schemas"]["QuizSubmissionResponse"];

const STORAGE_KEY = "decision-mirror-quiz-progress";

function getAuthHeaders(): Record<string, string> | undefined {
  const token =
    localStorage.getItem("access_token") ?? localStorage.getItem("token");
  return token ? { Authorization: `Bearer ${token}` } : undefined;
}

function ResultArtwork() {
  return (
    <div className="relative flex min-h-[300px] items-center justify-center overflow-hidden rounded-[28px] bg-gradient-to-br from-[#242238] via-[#51466f] to-[#9b8ac2] p-8">
      <div className="absolute -left-16 -top-16 h-56 w-56 rounded-full bg-[#e7c9a5]/20 blur-3xl" />
      <div className="absolute -bottom-20 -right-10 h-64 w-64 rounded-full bg-[#c7b7f1]/30 blur-3xl" />

      <svg
        viewBox="0 0 500 300"
        className="relative z-10 w-full max-w-[540px]"
        role="img"
        aria-label="A visual journey of self-discovery and reflection"
      >
        <defs>
          <linearGradient id="mirrorGradient" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stopColor="#fff1d9" />
            <stop offset="50%" stopColor="#c9b8ee" />
            <stop offset="100%" stopColor="#8e7eb9" />
          </linearGradient>
          <linearGradient id="pathGradient" x1="0" y1="0" x2="1" y2="0">
            <stop offset="0%" stopColor="#e9cba8" />
            <stop offset="100%" stopColor="#f8edda" />
          </linearGradient>
        </defs>

        <circle cx="250" cy="135" r="112" fill="none" stroke="#fff" strokeOpacity=".17" strokeWidth="1.5" />
        <circle cx="250" cy="135" r="88" fill="none" stroke="#fff" strokeOpacity=".3" strokeWidth="1.5" />
        <circle cx="250" cy="135" r="66" fill="url(#mirrorGradient)" opacity=".95" />

        <path
          d="M250 75 C210 110 210 160 250 195 C290 160 290 110 250 75Z"
          fill="#51466f"
          opacity=".9"
        />
        <path
          d="M250 85 C230 120 232 150 250 180"
          fill="none"
          stroke="#fff4df"
          strokeWidth="3"
          strokeLinecap="round"
        />

        <path
          d="M65 235 C125 205 155 250 210 225 S300 205 350 230 S415 235 450 205"
          fill="none"
          stroke="url(#pathGradient)"
          strokeWidth="4"
          strokeLinecap="round"
          strokeDasharray="7 10"
        />

        <circle cx="65" cy="235" r="8" fill="#f4d6ae" />
        <circle cx="210" cy="225" r="8" fill="#e9d8ff" />
        <circle cx="350" cy="230" r="8" fill="#f4d6ae" />
        <circle cx="450" cy="205" r="9" fill="#fff1d9" />

        <path d="M250 17 L256 31 L271 33 L260 43 L263 58 L250 50 L237 58 L240 43 L229 33 L244 31Z" fill="#fff1d9" />
        <path d="M90 75 L94 85 L105 87 L97 95 L99 106 L90 100 L81 106 L83 95 L75 87 L86 85Z" fill="#fff1d9" opacity=".8" />
        <path d="M405 65 L409 75 L420 77 L412 85 L414 96 L405 90 L396 96 L398 85 L390 77 L401 75Z" fill="#fff1d9" opacity=".8" />

        <circle cx="125" cy="145" r="4" fill="#fff" opacity=".8" />
        <circle cx="375" cy="140" r="5" fill="#fff" opacity=".8" />
        <circle cx="315" cy="42" r="3" fill="#fff" opacity=".8" />
      </svg>

      <div className="absolute bottom-5 left-6 text-xs font-semibold tracking-[0.25em] text-white/60">
        YOUR JOURNEY · YOUR REFLECTION
      </div>
    </div>
  );
}

export function Quiz() {
  const navigate = useNavigate();

  const [questions, setQuestions] = useState<QuizQuestion[]>([]);
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [currentIndex, setCurrentIndex] = useState(() => savedQuizIndex());

  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [hasLoaded, setHasLoaded] = useState(false);

  const [errorMessage, setErrorMessage] = useState("");
  const [result, setResult] = useState<QuizSubmissionResponse | null>(null);

  useEffect(() => {
    async function loadQuiz() {
      try {
        setLoading(true);
        setErrorMessage("");

        const { data, error } = await api.GET("/quiz", {
          headers: getAuthHeaders(),
        });

        if (error || !data) {
          throw new Error("We couldn't load the reflection questions.");
        }

        const loadedQuestions = data.questions;
        setQuestions(loadedQuestions);
        setCurrentIndex((index) =>
          Math.min(index, Math.max(loadedQuestions.length - 1, 0)),
        );

        const savedProgress = localStorage.getItem(STORAGE_KEY);

        if (savedProgress) {
          try {
            const parsed = JSON.parse(savedProgress) as Record<string, string>;

            const validAnswers: Record<string, string> = {};

            loadedQuestions.forEach((question) => {
              const savedOption = parsed[question.question_id];

              if (
                savedOption &&
                question.options.some(
                  (option) => option.option_id === savedOption
                )
              ) {
                validAnswers[question.question_id] = savedOption;
              }
            });

            setAnswers(validAnswers);

            const firstUnanswered = loadedQuestions.findIndex(
              (question) => !validAnswers[question.question_id]
            );

            setCurrentIndex(
              firstUnanswered === -1 ? loadedQuestions.length - 1 : firstUnanswered
            );
          } catch {
            localStorage.removeItem(STORAGE_KEY);
          }
        }
      } catch (error) {
        setErrorMessage(
          error instanceof Error
            ? error.message
            : "Something went wrong while loading the quiz."
        );
      } finally {
        setLoading(false);
        setHasLoaded(true);
      }
    }

    void loadQuiz();
  }, []);

  useEffect(() => {
    if (hasLoaded && !result) {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(answers));
    }
  }, [answers, hasLoaded, result]);

  const currentQuestion = questions[currentIndex];
  const totalQuestions = questions.length;
  const answeredCount = Object.keys(answers).length;

  const progress =
    totalQuestions > 0 ? (answeredCount / totalQuestions) * 100 : 0;

  function selectAnswer(optionId: string) {
    if (!currentQuestion) return;

    setAnswers((previous) => ({
      ...previous,
      [currentQuestion.question_id]: optionId,
    }));

    setErrorMessage("");
  }

  function goNext() {
    if (currentIndex < totalQuestions - 1) {
      setCurrentIndex((previous) => previous + 1);
      window.scrollTo({ top: 0, behavior: "smooth" });
    }
  }

  // Remember where the reflection was left, so coming back resumes it.
  useEffect(() => {
    if (questions.length > 0) {
      saveQuizIndex(currentIndex);
    }
  }, [currentIndex, questions.length]);

  function goPrevious() {
    if (currentIndex > 0) {
      setCurrentIndex((previous) => previous - 1);
      window.scrollTo({ top: 0, behavior: "smooth" });
    }
  }

  async function submitQuiz() {
    if (answeredCount !== totalQuestions) {
      setErrorMessage("Please answer all questions before submitting.");
      return;
    }

    try {
      setSubmitting(true);
      setErrorMessage("");

      const { data, error, response } = await api.POST("/quiz/answers", {
        body: { answers },
        headers: getAuthHeaders(),
      });

      // The answers are already stored for this account: that is done, not a
      // failure. Go and look at the profile they produced.
      if (response.status === 409) {
        markQuizComplete();
        navigate("/dashboard", { replace: true });
        return;
      }

      if (error || !data) {
        throw new Error(
          apiErrorMessage(
            response.status,
            error,
            "We couldn't submit your reflection. Please try again.",
          ),
        );
      }

      setResult(data);
      markQuizComplete();
      clearQuizIndex();
      localStorage.removeItem(STORAGE_KEY);

      window.scrollTo({ top: 0, behavior: "smooth" });
    } catch (error) {
      setErrorMessage(
        error instanceof Error
          ? error.message
          : "Something went wrong while submitting."
      );
    } finally {
      setSubmitting(false);
    }
  }

  if (loading) {
    return (
      <div className="flex min-h-[60vh] flex-col items-center justify-center gap-5">
        <div className="h-14 w-14 animate-spin rounded-full border-4 border-[var(--dm-line)] border-t-[#8171aa]" />
        <p className="text-sm font-medium tracking-wide text-[var(--dm-ink-2)]">
          Preparing your reflection...
        </p>
      </div>
    );
  }

  if (errorMessage && questions.length === 0) {
    return (
      <div className="mx-auto mt-16 max-w-xl rounded-3xl dm-surface p-8 text-center shadow-sm">
        <p className="text-lg font-semibold text-[var(--dm-ink)]">
          Something went wrong
        </p>
        <p className="mt-3 text-sm text-red-600 dark:text-red-300">{errorMessage}</p>
        <button
          onClick={() => window.location.reload()}
          className="mt-6 rounded-xl bg-[var(--dm-primary)] px-6 py-3 text-sm font-semibold text-white"
        >
          Try again
        </button>
      </div>
    );
  }

  if (result) {
    return (
      <div className="pb-4">
        <div className="mx-auto max-w-5xl">
          <div className="mb-8 text-center">
            <div className="mb-4 inline-flex rounded-full border border-[var(--dm-line)] dm-surface px-4 py-2 text-xs font-bold uppercase tracking-[0.2em] text-[var(--dm-accent)]">
              Reflection completed
            </div>

            <h1 className="text-4xl font-bold tracking-tight text-[var(--dm-ink)] md:text-6xl">
              Your journey starts
              <span className="block text-[var(--dm-accent)]">with understanding.</span>
            </h1>

            <p className="mx-auto mt-5 max-w-2xl text-base leading-8 text-[var(--dm-ink-2)]">
              Every answer was a small window into the way you see choices,
              opportunities, and the world around you.
            </p>
          </div>

          <ResultArtwork />

          <div className="my-8 grid gap-4 sm:grid-cols-2">
            <div className="rounded-3xl border border-[var(--dm-line)] dm-surface p-6">
              <p className="text-xs font-bold uppercase tracking-[0.18em] text-[var(--dm-ink-2)]">
                Your response ID
              </p>
              <p className="mt-3 text-2xl font-bold text-[var(--dm-ink)]">
                {result.quiz_response_id}
              </p>
            </div>

            <div className="rounded-3xl border border-[var(--dm-line)] dm-surface p-6">
              <p className="text-xs font-bold uppercase tracking-[0.18em] text-[var(--dm-ink-2)]">
                Questions completed
              </p>
              <p className="mt-3 text-2xl font-bold text-[var(--dm-ink)]">
                {totalQuestions} / {totalQuestions}
              </p>
            </div>
          </div>

          <div className="mt-6 mb-10 rounded-3xl border border-[var(--dm-line)] dm-surface p-6 text-center md:p-8">
            <p className="text-2xl font-bold text-[var(--dm-ink)] md:text-3xl">
              Your choices tell a story.
            </p>
            <p className="mt-2 text-[var(--dm-ink-2)]">
              This is only the beginning of discovering it.
            </p>

            <div className="mt-6 flex flex-col items-center justify-center gap-3 sm:flex-row">
              <button
                type="button"
                onClick={() => navigate("/dashboard")}
                className="w-full rounded-xl bg-[var(--dm-primary)] px-7 py-3.5 text-sm font-bold text-white transition hover:-translate-y-0.5 hover:opacity-90 sm:w-auto"
              >
                See my profile →
              </button>

              <button
                type="button"
                onClick={() => navigate("/sessions/new")}
                className="w-full rounded-xl border border-[var(--dm-line)] px-7 py-3.5 text-sm font-bold text-[var(--dm-ink)] transition hover:bg-[var(--dm-surface-2)] sm:w-auto"
              >
                Start a decision session
              </button>
            </div>

            <p className="mt-3 text-xs text-[var(--dm-ink-2)]">
              The profile is yours to look at now. A decision session is there
              whenever you want to work through something.
            </p>
          </div>
          <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
            <div>
              <p className="text-xs font-bold uppercase tracking-[0.2em] text-[var(--dm-ink-2)]">
                First insights
              </p>
              <h2 className="mt-2 text-3xl font-bold text-[var(--dm-ink)]">
                Initial observations
              </h2>
              <p className="mt-2 text-sm text-[var(--dm-ink-2)]">
                {result.observations.length} observation
                {result.observations.length === 1 ? "" : "s"} from{" "}
                {totalQuestions} answer{totalQuestions === 1 ? "" : "s"}
              </p>
            </div>
            <span className="rounded-full bg-[var(--dm-chip)] px-4 py-2 text-xs font-semibold text-[var(--dm-accent)]">
              Preliminary results
            </span>
          </div>

          <div className="grid gap-5 md:grid-cols-2">
            {result.observations.map((observation, index) => (
              <article
                key={`${observation.trait_id}-${index}`}
                className="rounded-3xl border border-[var(--dm-line)] dm-surface p-6 shadow-[0_12px_35px_rgba(50,40,70,0.04)]"
              >
                <div className="flex items-start justify-between gap-4">
                  <div>
                    <p className="text-xs font-bold uppercase tracking-[0.15em] text-[var(--dm-ink-2)]">
                      Trait {observation.trait_id}
                    </p>
                    <h3 className="mt-2 text-xl font-bold text-[var(--dm-ink)]">
                      Observation {index + 1}
                    </h3>
                  </div>

                  <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-[var(--dm-chip)] text-xl text-[var(--dm-accent)]">
                    ✦
                  </div>
                </div>

                <div className="mt-6 grid grid-cols-2 gap-3">
                  <div className="rounded-2xl bg-[var(--dm-surface-2)] p-4">
                    <p className="text-xs text-[var(--dm-ink-2)]">Initial score</p>
                    <p className="mt-2 text-2xl font-bold text-[var(--dm-ink)]">
                      {observation.score != null
                        ? `${Math.round(observation.score * 100)}%`
                        : "N/A"}
                    </p>
                  </div>

                  <div className="rounded-2xl bg-[var(--dm-surface-2)] p-4">
                    <p className="text-xs text-[var(--dm-ink-2)]">Confidence</p>
                    <p className="mt-2 text-2xl font-bold text-[var(--dm-ink)]">
                      {Math.round(observation.confidence * 100)}%
                    </p>
                  </div>
                </div>

                <div className="mt-5">
                  <p className="text-xs font-bold uppercase tracking-[0.12em] text-[var(--dm-ink-2)]">
                    Evidence
                  </p>
                  {observation.evidence.length > 0 ? (
                    <ul className="mt-3 space-y-2">
                      {observation.evidence.map((item, evidenceIndex) => (
                        <li
                          key={evidenceIndex}
                          className="rounded-xl bg-[var(--dm-surface-2)] px-4 py-3 text-sm leading-6 text-[var(--dm-ink-2)]"
                        >
                          {item}
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="mt-3 text-sm text-[var(--dm-ink-2)]">
                      No evidence details available yet.
                    </p>
                  )}
                </div>

                {observation.context_notes && (
                  <p className="mt-4 text-sm leading-7 text-[var(--dm-ink-2)]">
                    {observation.context_notes}
                  </p>
                )}
              </article>
            ))}
          </div>

          <div className="mt-8 rounded-3xl border border-[var(--dm-line)] bg-[var(--dm-chip)] p-6 md:p-8">
            <p className="text-xs font-bold uppercase tracking-[0.2em] text-[var(--dm-accent)]">
              A note about these results
            </p>
            <p className="mt-3 text-sm leading-7 text-[var(--dm-ink-2)]">
              These are initial observations returned by the current project
              API. They are not a final personality assessment or an emotion
              prediction. More information and real decisions can help build a
              richer picture over time.
            </p>
          </div>

        </div>
      </div>
    );
  }

  if (!currentQuestion) {
    return (
      <div className="p-10 text-center text-[var(--dm-ink)]">
        No questions are available.
      </div>
    );
  }

  const selectedOption = answers[currentQuestion.question_id];

  return (
    <div className="pb-4">
      <div className="mx-auto max-w-6xl">
        <div className="mb-6 flex flex-wrap items-end justify-between gap-3">
          <div>
            <p className="text-xs font-bold uppercase tracking-[0.22em] text-[var(--dm-ink-2)]">
              Reflection
            </p>
            <h1 className="dm-display mt-1 text-2xl text-[var(--dm-ink)] md:text-3xl">
              Your reflection space
            </h1>
          </div>

          <p className="rounded-full border border-[var(--dm-line)] dm-surface px-4 py-2 text-sm font-bold text-[var(--dm-accent)]">
            {answeredCount} / {totalQuestions}
          </p>
        </div>

        <div className="mb-8">
          <div className="mb-3 flex items-center justify-between text-xs font-semibold text-[var(--dm-ink-2)]">
            <span>REFLECTION JOURNEY</span>
            <span>{Math.round(progress)}% completed</span>
          </div>

          <div className="h-2 overflow-hidden rounded-full bg-[var(--dm-surface-2)]">
            <div
              className="h-full rounded-full bg-gradient-to-r from-[#a99acb] to-[#6d5b91] transition-all duration-500"
              style={{ width: `${progress}%` }}
            />
          </div>
        </div>

        <div className="grid items-start gap-7 lg:grid-cols-[1.05fr_.95fr]">
          <section className="overflow-hidden rounded-[30px] border border-[var(--dm-line)] dm-surface p-4 shadow-[0_18px_55px_rgba(55,45,70,0.06)] md:p-6">
            <DecisionScenes index={currentIndex} />
          </section>

          <section className="rounded-[30px] border border-[var(--dm-line)] dm-surface p-6 shadow-[0_18px_55px_rgba(55,45,70,0.06)] md:p-8">
            <div className="mb-6 flex items-center justify-between">
              <span className="rounded-full bg-[var(--dm-chip)] px-4 py-2 text-xs font-bold uppercase tracking-[0.12em] text-[var(--dm-accent)]">
                Question {currentIndex + 1}
              </span>

              <span className="text-xs font-semibold text-[var(--dm-ink-2)]">
                {totalQuestions} questions
              </span>
            </div>

            <h2 className="text-2xl font-bold leading-relaxed text-[var(--dm-ink)] md:text-3xl">
              {currentQuestion.scenario}
            </h2>

            <p className="mt-4 text-sm leading-7 text-[var(--dm-ink-2)]">
              Choose the option that feels most natural to you. There are no
              right or wrong answers.
            </p>

            <div className="mt-8 space-y-3">
              {currentQuestion.options.map((option, index) => {
                const isSelected = selectedOption === option.option_id;

                return (
                  <button
                    key={option.option_id}
                    type="button"
                    onClick={() => selectAnswer(option.option_id)}
                    className={`group flex w-full items-center gap-4 rounded-2xl border p-4 text-left transition-all duration-200 ${
                      isSelected
                        ? "border-[var(--dm-line)] bg-[var(--dm-chip)] shadow-[0_5px_20px_rgba(120,100,155,0.10)]"
                        : "border-[var(--dm-line)] bg-[var(--dm-surface-2)] hover:-translate-y-0.5 hover:border-[var(--dm-line)] hover:bg-[var(--dm-surface-2)]"
                    }`}
                  >
                    <span
                      className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-xl text-sm font-bold transition-colors ${
                        isSelected
                          ? "bg-[var(--dm-primary)] text-white"
                          : "bg-[var(--dm-surface-2)] text-[var(--dm-ink-2)] group-hover:bg-[var(--dm-chip)]"
                      }`}
                    >
                      {String.fromCharCode(65 + index)}
                    </span>

                    <span
                      className={`flex-1 text-sm font-medium leading-7 ${
                        isSelected ? "text-[var(--dm-ink)]" : "text-[var(--dm-ink-2)]"
                      }`}
                    >
                      {option.text}
                    </span>

                    <span
                      className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full border ${
                        isSelected
                          ? "border-[var(--dm-primary)] bg-[var(--dm-primary)] text-white"
                          : "border-[var(--dm-line)] text-transparent"
                      }`}
                    >
                      ✓
                    </span>
                  </button>
                );
              })}
            </div>

            {errorMessage && (
              <p className="mt-5 rounded-xl bg-red-50 dark:bg-red-500/15 px-4 py-3 text-sm text-red-600 dark:text-red-300">
                {errorMessage}
              </p>
            )}

            <div className="mt-9 flex items-center justify-between gap-3 border-t border-[var(--dm-line)] pt-6">
              <button
                type="button"
                onClick={goPrevious}
                disabled={currentIndex === 0}
                className="rounded-xl border border-[var(--dm-line)] px-5 py-3 text-sm font-semibold text-[var(--dm-ink-2)] transition hover:bg-[var(--dm-surface-2)] disabled:cursor-not-allowed disabled:opacity-30"
              >
                ← Previous
              </button>

              {currentIndex === totalQuestions - 1 ? (
                <button
                  type="button"
                  onClick={submitQuiz}
                  disabled={submitting || answeredCount !== totalQuestions}
                  className="rounded-xl bg-[var(--dm-primary)] px-6 py-3 text-sm font-bold text-white shadow-lg shadow-[var(--dm-shadow-soft)] transition hover:-translate-y-0.5 hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-40"
                >
                  {submitting ? "Submitting..." : "Complete reflection ✦"}
                </button>
              ) : (
                <button
                  type="button"
                  onClick={goNext}
                  disabled={!selectedOption}
                  className="rounded-xl bg-[var(--dm-primary)] px-7 py-3 text-sm font-bold text-white transition hover:-translate-y-0.5 hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-40"
                >
                  Next question →
                </button>
              )}
            </div>
          </section>
        </div>

        <p className="mt-7 text-center text-xs leading-6 text-[var(--dm-ink-2)]">
          Your progress is saved automatically. You can return and continue
          whenever you are ready.
        </p>
      </div>
    </div>
  );
}

export default Quiz;