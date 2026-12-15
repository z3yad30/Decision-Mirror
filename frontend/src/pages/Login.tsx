import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";

import { api } from "../api/client";
import { ThemeToggle } from "../components/ThemeToggle";
import { Button } from "../components/ui/button";
import { landingPath, setToken } from "../lib/journey";

export function Login() {
  const navigate = useNavigate();

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const [errorMessage, setErrorMessage] = useState("");

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setErrorMessage("");
    setLoading(true);

    try {
      const { data, error } = await api.POST("/auth/login", {
        body: { email, password },
      });

      if (error || !data) {
        setErrorMessage("That email and password do not match an account.");
        return;
      }

      setToken(data.access_token);
      navigate(landingPath(), { replace: true });
    } catch {
      setErrorMessage("We could not reach the server. Please try again.");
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

          <h1 className="text-3xl font-semibold tracking-tight text-[var(--dm-ink)]">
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
