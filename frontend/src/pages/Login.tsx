import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";

import { api } from "../api/client";
import { setNeedsQuiz } from "../lib/session";

export function Login() {
  const navigate = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const { data, response } = await api.POST("/auth/login", { body: { email, password } });
      if (!data) {
        setError(response.status === 401 ? "Email or password is incorrect." : "Sign in failed. Try again.");
        return;
      }
      localStorage.setItem("access_token", data.access_token);
      setNeedsQuiz(false);
      navigate("/dashboard", { replace: true });
    } catch {
      setError("Can’t reach the server. Check that the API is running.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="mx-auto max-w-md px-4 py-16">
      <form className="dm-glass space-y-5 p-8" onSubmit={submit}>
        <h1 className="text-3xl">Sign in</h1>
        <label className="block text-sm">
          Email
          <input autoComplete="email" className="dm-input mt-1" onChange={(e) => setEmail(e.target.value)} required type="email" value={email} />
        </label>
        <label className="block text-sm">
          Password
          <input autoComplete="current-password" className="dm-input mt-1" onChange={(e) => setPassword(e.target.value)} required type="password" value={password} />
        </label>
        {error && <p className="text-sm text-destructive" role="alert">{error}</p>}
        <button className="dm-button w-full" disabled={busy} type="submit">{busy ? "Signing in…" : "Sign in"}</button>
        <p className="text-sm text-muted-foreground">
          New here? <Link className="underline" to="/signup">Create an account</Link>
        </p>
      </form>
    </main>
  );
}
