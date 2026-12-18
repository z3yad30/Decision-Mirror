import { useRef, useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api } from "../api/client";
import { Button } from "../components/ui/button";

/* =====================================
   Decision Mirror Illustration
   Inline SVG - No external images
===================================== */

function DecisionIllustration() {
  return (
    <div className="relative flex min-h-[220px] items-center justify-center overflow-hidden rounded-[28px] bg-gradient-to-br from-[#e9e5f5] via-[#e8e3f0] to-[#f1e8df] sm:min-h-[320px] lg:min-h-[560px]">

      <svg
        viewBox="0 0 500 620"
        className="absolute inset-0 h-full w-full"
        role="img"
        aria-label="A person reflecting on different life decisions"
      >
        <defs>
          <linearGradient id="dmSky" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#e5ddf5" />
            <stop offset="55%" stopColor="#d9d1ec" />
            <stop offset="100%" stopColor="#c6bddc" />
          </linearGradient>

          <linearGradient id="dmGround" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#a69bc7" />
            <stop offset="100%" stopColor="#625b83" />
          </linearGradient>

          <linearGradient id="dmPath" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stopColor="#faf7f3" />
            <stop offset="100%" stopColor="#d8cde8" />
          </linearGradient>

          <linearGradient id="dmHood" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stopColor="#8b7bb9" />
            <stop offset="100%" stopColor="#554b78" />
          </linearGradient>
        </defs>

        {/* Sky */}
        <rect width="500" height="620" fill="url(#dmSky)" />

        {/* Sun */}
        <circle cx="380" cy="185" r="55" fill="#f1d9b9" opacity=".45" />
        <circle cx="380" cy="185" r="35" fill="#f8e9d2" opacity=".85" />

        {/* Background mountains */}
        <path
          d="M0 360 L110 235 L205 350 L310 250 L500 365 V620 H0Z"
          fill="#b7accf"
          opacity=".65"
        />

        <path
          d="M0 390 Q120 310 240 385 T500 370 V620 H0Z"
          fill="#9589b4"
          opacity=".7"
        />

        {/* Ground */}
        <path
          d="M0 430 Q130 385 250 430 Q390 480 500 410 V620 H0Z"
          fill="url(#dmGround)"
        />

        {/* Winding road */}
        <path
          d="M210 620 C190 550 290 500 270 445 C250 390 150 380 175 320"
          fill="none"
          stroke="#a99bc2"
          strokeWidth="115"
          strokeLinecap="round"
        />

        <path
          d="M210 620 C190 550 290 500 270 445 C250 390 150 380 175 320"
          fill="none"
          stroke="url(#dmPath)"
          strokeWidth="90"
          strokeLinecap="round"
        />

        {/* Road detail */}
        <path
          d="M210 620 C190 550 290 500 270 445 C250 390 150 380 175 320"
          fill="none"
          stroke="#c8b5d9"
          strokeWidth="2"
          strokeDasharray="10 15"
        />

        {/* Signpost */}
        <rect x="330" y="225" width="13" height="250" rx="5" fill="#655b85" />

        <path d="M340 245 L455 245 L425 280 L340 280Z" fill="#8173ae" />
        <path d="M330 300 L210 300 L235 335 L330 335Z" fill="#a093c5" />
        <path d="M340 355 L460 355 L430 390 L340 390Z" fill="#8173ae" />

        <g
          fill="#ffffff"
          fontSize="16"
          fontWeight="600"
          fontFamily="Arial"
        >
          <text x="365" y="267">CAREER</text>
          <text x="240" y="323">EDUCATION</text>
          <text x="370" y="378">LIFE GOALS</text>
        </g>

        {/* Thinking cloud */}
        <g fill="#f8f6fc" stroke="#9b8cbb" strokeWidth="2">
          <circle cx="125" cy="150" r="32" />
          <circle cx="160" cy="130" r="38" />
          <circle cx="195" cy="150" r="30" />
          <circle cx="155" cy="165" r="35" />
          <circle cx="132" cy="200" r="9" />
          <circle cx="115" cy="220" r="5" />
        </g>

        <path
          d="M145 140 Q160 110 180 140 Q200 165 170 175 Q150 180 145 160"
          fill="none"
          stroke="#9384b6"
          strokeWidth="3"
          strokeLinecap="round"
        />

        {/* Person body */}
        <path
          d="M95 620 Q85 510 145 475 Q190 455 240 500 Q275 545 285 620Z"
          fill="#e9e5ef"
        />

        {/* Sleeve */}
        <path
          d="M125 510 Q100 465 125 435 Q145 420 160 450 L175 490"
          fill="none"
          stroke="#f0edf5"
          strokeWidth="28"
          strokeLinecap="round"
        />

        {/* Hijab silhouette */}
        <path
          d="M115 470 Q70 425 95 360 Q120 285 185 290 Q250 295 265 375 Q280 450 225 500 Q185 530 115 470Z"
          fill="url(#dmHood)"
        />

        <path
          d="M105 390 Q125 320 190 320 Q240 330 250 400 Q225 380 205 390 Q160 420 105 390Z"
          fill="#a092c7"
        />

        {/* Hijab details */}
        <path
          d="M120 410 Q130 475 190 500"
          fill="none"
          stroke="#c1b4dc"
          strokeWidth="5"
          opacity=".7"
        />

        {/* Decorative stars */}
        <g fill="#ffffff">
          <path d="M80 95 L86 110 L101 116 L86 122 L80 138 L74 122 L59 116 L74 110Z" />
          <path d="M425 100 L430 112 L442 117 L430 122 L425 135 L420 122 L408 117 L420 112Z" />
          <circle cx="285" cy="150" r="4" />
          <circle cx="65" cy="280" r="3" />
          <circle cx="450" cy="450" r="4" />
        </g>
      </svg>

      {/* Illustration caption */}
      <div className="absolute bottom-0 left-0 right-0 bg-gradient-to-t from-[#292735] via-[#292735]/90 to-transparent px-7 pb-8 pt-24 text-white">

        <p className="text-3xl font-semibold leading-tight md:text-4xl">
          A clearer mind...
        </p>

        <p className="mt-2 text-3xl font-semibold leading-tight text-[#c9bce9] md:text-4xl">
          A wiser decision.
        </p>

        <div className="mt-5 h-1 w-24 rounded-full bg-[#c9a66b]" />

      </div>
    </div>
  );
}

/* =====================================
   New Session Page
===================================== */

export function NewSession() {
  const navigate = useNavigate();

  const [name, setName] = useState("");
  const [context, setContext] = useState("");
  const [options, setOptions] = useState(["", ""]);

  const [loading, setLoading] = useState(false);
  const submitting = useRef(false);
  const [errorMessage, setErrorMessage] = useState("");
  const [createdSessionId, setCreatedSessionId] = useState<string | null>(null);

  function updateOption(index: number, value: string) {
    setOptions((current) =>
      current.map((option, i) => i === index ? value : option)
    );
  }

  function addOption() {
    setOptions((current) => [...current, ""]);
  }

  function removeOption(index: number) {
    setOptions((current) =>
      current.filter((_, i) => i !== index)
    );
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();

    // One session per submit: a second click while the first request is still
    // open must not create another session with the same name.
    if (submitting.current) return;
    submitting.current = true;

    setErrorMessage("");

    const cleanedOptions = options
      .map((option) => option.trim())
      .filter(Boolean);

    if (!context.trim()) {
      setErrorMessage("Please describe your situation.");
      return;
    }

    if (cleanedOptions.length < 2) {
      setErrorMessage("Please enter at least two options.");
      return;
    }

    setLoading(true);

    try {
      const { data, error } = await api.POST("/sessions", {
        body: {
          name: name.trim() || null,
          context_paragraph: context.trim(),
          options: cleanedOptions,
          // The person's own zone, so the decision belongs to the day they
          // lived rather than the UTC one.
          timezone: Intl.DateTimeFormat().resolvedOptions().timeZone,
        },
      });

      if (error || !data) {
        // Show the server's own sentence when it sent a usable one: it names
        // the thing to fix, and a generic line hides it.
        const detail = (error as { detail?: unknown } | undefined)?.detail;
        setErrorMessage(
          typeof detail === "string" && detail.trim()
            ? detail
            : "Could not create your session. Please try again.",
        );
        return;
      }

      // Straight into the session. If the router cannot move for any reason,
      // the link below is still there to open it.
      setCreatedSessionId(data.session_id);
      navigate(`/sessions/${data.session_id}`, { replace: true });

    } catch {
      setErrorMessage("Something went wrong. Please try again.");
    } finally {
      submitting.current = false;
      setLoading(false);
    }
  }

  return (
    <div className="pb-4">
      {/* Main Content */}
      <div className="mx-auto grid max-w-6xl items-start gap-6 lg:grid-cols-[0.9fr_1.1fr]">

        {/* Illustration */}
        <section className="order-last lg:order-none">
          <DecisionIllustration />
        </section>

        {/* Form */}
        <section className="rounded-[28px] border border-[var(--dm-line)] dm-surface p-6 shadow-[0_12px_45px_rgba(45,42,65,0.06)] md:p-10">

          <div className="mb-8">

            <span className="inline-block rounded-full bg-[var(--dm-chip)] px-4 py-2 text-xs font-semibold tracking-wide text-[var(--dm-accent)]">
              DECISION MIRROR · NEW SESSION
            </span>

            <h1 className="dm-display mt-4 text-4xl leading-tight text-[var(--dm-ink)] md:text-5xl">
              Let's understand
              <br />
              your decision.
            </h1>

            <p className="mt-4 max-w-xl text-sm leading-7 text-[var(--dm-ink-2)]">
              Tell us what's happening, explore your options,
              and take a moment to understand what matters to you.
            </p>

          </div>

          <form onSubmit={handleSubmit} className="space-y-6">

            {/* Session Name */}
            <div>

              <label
                htmlFor="session-name"
                className="mb-2 block text-sm font-semibold text-[var(--dm-ink)]"
              >
                Session name
                <span className="ml-2 font-normal text-[var(--dm-ink-2)]">
                  (Optional)
                </span>
              </label>

              <input
                id="session-name"
                type="text"
                value={name}
                onChange={(event) => setName(event.target.value)}
                placeholder="e.g. My career decision"
                className="dm-input"
              />

            </div>

            {/* Context */}
            <div>

              <label
                htmlFor="context"
                className="mb-2 block text-sm font-semibold text-[var(--dm-ink)]"
              >
                What's the situation?
              </label>

              <textarea
                id="context"
                value={context}
                onChange={(event) => setContext(event.target.value)}
                placeholder="Describe the situation you're facing..."
                rows={4}
                maxLength={1000}
                required
                className="dm-input resize-y"
              />

              <p className="mt-2 text-right text-xs text-[var(--dm-ink-2)]">
                {context.length} / 1000
              </p>

            </div>

            {/* Options */}
            <div>

              <h2 className="text-sm font-semibold text-[var(--dm-ink)]">
                What are your options?
              </h2>

              <p className="mb-4 mt-1 text-xs text-[var(--dm-ink-2)]">
                Add at least two possible choices.
              </p>

              <div className="space-y-3">

                {options.map((option, index) => (
                  <div key={index} className="flex items-center gap-3">

                    <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-[var(--dm-chip)] text-sm font-semibold text-[var(--dm-accent)]">
                      {index + 1}
                    </span>

                    <input
                      type="text"
                      value={option}
                      onChange={(event) =>
                        updateOption(index, event.target.value)
                      }
                      placeholder={`Option ${index + 1}`}
                      className="dm-input"
                    />

                    {options.length > 2 && (
                      <button
                        type="button"
                        onClick={() => removeOption(index)}
                        className="text-sm font-medium text-red-400 transition hover:text-red-600 dark:text-red-300"
                      >
                        Remove
                      </button>
                    )}

                  </div>
                ))}

              </div>

              <button
                type="button"
                onClick={addOption}
                className="mt-4 text-sm font-semibold text-[var(--dm-accent)] transition hover:text-[var(--dm-accent)]"
              >
                + Add another option
              </button>

            </div>

            {/* Error */}
            {errorMessage && (
              <p
                role="alert"
                className="rounded-xl bg-red-50 dark:bg-red-500/15 p-3 text-sm text-red-600 dark:text-red-300"
              >
                {errorMessage}
              </p>
            )}

            {createdSessionId && (
              <p className="rounded-xl bg-[var(--dm-chip)] p-3 text-sm font-medium text-[var(--dm-accent)]">
                Your session is ready.{" "}
                <Link
                  className="underline"
                  to={`/sessions/${createdSessionId}`}
                >
                  Open the conversation
                </Link>
              </p>
            )}

            {/* Submit */}
            <div className="border-t border-[var(--dm-line)] pt-6">

              <Button
                type="submit"
                disabled={loading}
                className="dm-button w-full border-0"
              >
                {loading ? "Creating your session..." : "Start Reflection →"}
              </Button>

              <p className="mt-4 text-center text-xs text-[var(--dm-ink-2)]">
                Your decision journey starts with understanding.
              </p>

            </div>

          </form>

        </section>

      </div>
    </div>
  );
}