import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, errorDetail } from "../api/client";
import { markAccountCreated } from "../lib/journey";
import { PrivacyNotice } from "../components/PrivacyNotice";
import { ThemeToggle } from "../components/ThemeToggle";
import { Button } from "../components/ui/button";

export function SignUp() {
  const navigate = useNavigate();

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [acceptedPrivacy, setAcceptedPrivacy] = useState(false);

  const [loading, setLoading] = useState(false);
  const [errorMessage, setErrorMessage] = useState("");
  const [successMessage, setSuccessMessage] = useState("");

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();

    setErrorMessage("");
    setSuccessMessage("");

    if (!acceptedPrivacy) {
      setErrorMessage("Please accept the Privacy Notice to continue.");
      return;
    }

    setLoading(true);

    try {
      const { data, error } = await api.POST("/auth/register", {
        body: {
          email,
          password,
          accepted_privacy_notice: acceptedPrivacy,
        },
      });

      if (error || !data) {
        setErrorMessage(
          errorDetail(error, "Registration failed. Please try again."),
        );
        return;
      }

      // Save the access token after successful registration
      localStorage.setItem("access_token", data.access_token);

      // From now on this browser has an account, so it opens on sign-in.
      markAccountCreated();

      setSuccessMessage(
        `Account created successfully! Your user ID is ${data.user_id}.`,
      );

      setPassword("");
    } catch {
      setErrorMessage("Something went wrong. Please try again.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="relative min-h-screen p-4 md:p-8">
      <div className="absolute right-4 top-4 z-10 md:right-8 md:top-8">
        <ThemeToggle />
      </div>

      <div className="mx-auto grid min-h-[850px] max-w-7xl overflow-hidden rounded-[32px] border border-[var(--dm-line)] dm-surface shadow-2xl lg:grid-cols-2">

        {/* LEFT SIDE - MIRROR EXPERIENCE */}

        <section className="dm-dark-panel relative flex min-h-[450px] flex-col justify-between p-8 md:p-12 lg:rounded-none">

          <div className="relative z-10">
            <div className="flex items-center gap-3">
              <div className="flex h-11 w-11 items-center justify-center rounded-2xl border border-white/20 bg-white/10 text-xl">
                ◈
              </div>

              <span className="text-lg font-semibold tracking-wide">
                Decision Mirror
              </span>
            </div>
          </div>

          <div className="pointer-events-none absolute inset-0 flex items-center justify-center overflow-hidden">
            <div className="dm-mirror opacity-80" />
            <div className="absolute h-64 w-64 rounded-full border border-white/10" />
            <div className="absolute h-80 w-80 rounded-full border border-white/10" />
            <div className="absolute h-[420px] w-[420px] rounded-full border border-white/5" />
          </div>

          <div className="relative z-10 max-w-lg py-16">
            <p className="mb-5 text-xs font-semibold uppercase tracking-[0.35em] text-[#bdb4e8]">
              Discover your reflection
            </p>

            <h1 className="text-4xl font-semibold leading-tight tracking-tight md:text-5xl">
              Every decision
              <br />
              tells a story.
              <br />
              <span className="text-[#bdb4e8]">
                Discover yours.
              </span>
            </h1>

            <p className="mt-6 max-w-md text-sm leading-7 text-gray-300">
              Understand the patterns behind your choices.
              Explore your thinking, reflect on your decisions,
              and discover what makes you you.
            </p>
          </div>

          <div className="relative z-10 flex items-center justify-between border-t border-white/10 pt-6 text-xs text-gray-400">
            <span>Reflect. Understand. Decide.</span>
            <span>01 / BEGIN</span>
          </div>
        </section>

        {/* RIGHT SIDE - SIGN UP FORM */}

        <section className="flex items-center justify-center px-6 py-12 md:px-12 lg:px-16">

          <div className="w-full max-w-md">

            <div className="mb-10">
              <p className="mb-3 text-xs font-semibold uppercase tracking-[0.25em] text-[var(--dm-accent)]">
                Your journey starts here
              </p>

              <h2 className="dm-display text-4xl text-[var(--dm-ink)]">
                Create your account
              </h2>

              <p className="mt-3 text-sm leading-6 text-[var(--dm-ink-2)]">
                A little reflection can change the way you see
                your decisions.
              </p>
            </div>

            <form onSubmit={handleSubmit} className="space-y-6">

              <div>
                <label
                  htmlFor="email"
                  className="mb-2 block text-sm font-medium text-[var(--dm-ink)]"
                >
                  Email address
                </label>

                <input
                  id="email"
                  type="email"
                  value={email}
                  onChange={(event) => setEmail(event.target.value)}
                  placeholder="name@example.com"
                  required
                  className="dm-input"
                />
              </div>

              <div>
                <label
                  htmlFor="password"
                  className="mb-2 block text-sm font-medium text-[var(--dm-ink)]"
                >
                  Password
                </label>

                <input
                  id="password"
                  type="password"
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                  placeholder="At least 8 characters"
                  minLength={8}
                  maxLength={128}
                  required
                  className="dm-input"
                />

                <p className="mt-2 text-xs text-gray-400">
                  Use 8–128 characters.
                </p>
              </div>

              <div className="max-h-52 overflow-y-auto rounded-2xl border border-[var(--dm-line)] bg-[var(--dm-surface-2)] p-4">
                <PrivacyNotice />
              </div>

              <label className="flex cursor-pointer items-start gap-3 text-sm leading-6 text-[var(--dm-ink-2)]">
                <input
                  type="checkbox"
                  checked={acceptedPrivacy}
                  onChange={(event) =>
                    setAcceptedPrivacy(event.target.checked)
                  }
                  className="mt-1 h-4 w-4 accent-[#8278b9]"
                />

                <span>
                  I have read and agree to the Privacy Notice.
                </span>
              </label>

              {errorMessage && (
                <p role="alert" className="text-sm text-red-600 dark:text-red-300">
                  {errorMessage}
                </p>
              )}

              {successMessage && (
                <div className="space-y-3">
                  <p
                    role="status"
                    className="rounded-xl bg-green-50 dark:bg-emerald-500/15 p-3 text-sm text-green-700 dark:text-emerald-200"
                  >
                    {successMessage}
                  </p>

                  <Button
                    type="button"
                    onClick={() => navigate("/quiz")}
                    className="dm-button w-full border-0"
                  >
                    Start Your Reflection →
                  </Button>
                </div>
              )}

              <Button
                type="submit"
                disabled={loading}
                className="dm-button w-full border-0"
              >
                {loading ? "Creating account..." : "Create Account →"}
              </Button>

            </form>

            <p className="mt-6 text-center text-sm text-[var(--dm-ink-2)]">
              Already have an account?{" "}
              <Link className="font-semibold text-[var(--dm-accent)]" to="/login">
                Sign in
              </Link>
            </p>

            <p className="mt-6 text-center text-xs text-gray-400">
              Decision Mirror · A journey towards self-understanding
            </p>

          </div>
        </section>
      </div>
    </div>
  );
}