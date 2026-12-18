import { useState, type FormEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";

import { RETURN_TO_KEY } from "../api/client";

import { api, errorDetail } from "../api/client";
import { ThemeToggle } from "../components/ThemeToggle";
import { Button } from "../components/ui/button";
import {
  landingPath,
  markAccountCreated,
  markQuizComplete,
  setToken,
} from "../lib/journey";

export function Login() {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const sessionEnded = searchParams.get("ended") === "1";

  /** Back to the page the session ended on, when there is one. */
  function afterSignIn(): void {
    let returnTo: string | null = null;
    try {
      returnTo = sessionStorage.getItem(RETURN_TO_KEY);
      sessionStorage.removeItem(RETURN_TO_KEY);
    } catch {
      returnTo = null;
    }
    if (returnTo && returnTo.startsWith("/")) {
      navigate(returnTo, { replace: true });
      return;
    }
    navigate(landingPath(), { replace: true });
  }

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const [errorMessage, setErrorMessage] = useState("");

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setErrorMessage("");
    setLoading(true);

    try {
      const { data, error, response } = await api.POST("/auth/login", {
        body: { email, password },
      });

      if (error || !data) {
        setErrorMessage(
          response.status === 401
            ? "That email and password do not match an account."
            : await errorDetail(
                error,
                "We could not sign you in. Please try again.",
              ),
        );
        return;
      }

      setToken(data.access_token);
      markAccountCreated();

      // Ask the account itself whether the reflection is already done, so a
      // returning user is not sent back through 25 questions.
      const profile = await api.GET("/profile");

      if (
        profile.data?.traits.some(
          (trait) =>
            "n_observations_used" in trait &&
            (trait.n_observations_used ?? 0) > 0,
        )
      ) {
        markQuizComplete();
      }

      afterSignIn();
    } catch {
      setErrorMessage(
        "We could not reach the server. Start the API and try again.",
      );
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="relative flex min-h-screen items-center justify-center p-4 md:p-8">
      <div className="absolute right-4 top-4 z-10 md:right-8 md:top-8">
        <ThemeToggle />
      </div>

      <div className="w-full max-w-md rounded-[32px] border border-[var(--dm-line)] dm-surface p-8 shadow-xl md:p-10">
        <div className="mb-8">
          <div className="mb-6 flex items-center gap-3">
            <div className="flex h-11 w-11 items-center justify-center rounded-2xl bg-[var(--dm-chip)] text-xl text-[var(--dm-accent)]">
              ◈
            </div>
            <span className="text-lg font-semibold tracking-wide text-[var(--dm-ink)]">
              Decision Mirror
            </span>
          </div>

          <p className="mb-3 text-xs font-semibold uppercase tracking-[0.25em] text-[var(--dm-accent)]">
            Welcome back
          </p>

          <h1 className="dm-display text-4xl text-[var(--dm-ink)]">
            Sign in
          </h1>

          <p className="mt-3 text-sm leading-6 text-[var(--dm-ink-2)]">
            Continue from your reflection and your saved decisions.
          </p>
        </div>

        <form className="space-y-5" onSubmit={handleSubmit}>
          <div>
            <label
              className="mb-2 block text-sm font-medium text-[var(--dm-ink)]"
              htmlFor="email"
            >
              Email address
            </label>
            <input
              className="dm-input"
              id="email"
              onChange={(event) => setEmail(event.target.value)}
              placeholder="name@example.com"
              required
              type="email"
              value={email}
            />
          </div>

          <div>
            <label
              className="mb-2 block text-sm font-medium text-[var(--dm-ink)]"
              htmlFor="password"
            >
              Password
            </label>
            <input
              className="dm-input"
              id="password"
              onChange={(event) => setPassword(event.target.value)}
              placeholder="Your password"
              required
              type="password"
              value={password}
            />
          </div>

          {sessionEnded && !errorMessage && (
            <p className="text-sm text-[var(--dm-ink-2)]" role="status">
              Your session ended. Please sign in again.
            </p>
          )}

          {errorMessage && (
            <p className="text-sm text-red-600 dark:text-red-300" role="alert">
              {errorMessage}
            </p>
          )}

          <Button
            className="dm-button w-full border-0"
            disabled={loading}
            type="submit"
          >
            {loading ? "Signing in..." : "Sign in →"}
          </Button>
        </form>

        <p className="mt-6 text-center text-sm text-[var(--dm-ink-2)]">
          New here?{" "}
          <Link className="font-semibold text-[var(--dm-accent)]" to="/signup">
            Create an account
          </Link>
        </p>
      </div>
    </div>
  );
}
