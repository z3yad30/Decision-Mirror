import { useEffect, useState } from "react";
import { Link, NavLink, Navigate, Outlet, Route, Routes, useLocation } from "react-router-dom";

import { needsQuiz, signOut, token } from "./lib/session";
import { Chat } from "./pages/Chat";
import { Dashboard } from "./pages/Dashboard";
import { History } from "./pages/History";
import { Login } from "./pages/Login";
import { NewSession } from "./pages/NewSession";
import { Quiz } from "./pages/Quiz";
import { SignUp } from "./pages/SignUp";

const navigation = [
  { to: "/dashboard", label: "Profile" },
  { to: "/sessions/new", label: "New session" },
  { to: "/history", label: "History" },
];

const home = () => (!token() ? "/login" : needsQuiz() ? "/quiz" : "/dashboard");

function ThemeToggle() {
  const [dark, setDark] = useState(() => document.documentElement.classList.contains("dark"));
  useEffect(() => {
    document.documentElement.classList.toggle("dark", dark);
    localStorage.setItem("dm_theme", dark ? "dark" : "light");
  }, [dark]);
  return (
    <button className="dm-nav-link" onClick={() => setDark(!dark)} type="button">
      {dark ? "Light mode" : "Dark mode"}
    </button>
  );
}

function Shell() {
  const { pathname } = useLocation();
  const [, setQuizDone] = useState(false);
  useEffect(() => {
    const done = () => setQuizDone(true);
    window.addEventListener("dm:quiz-done", done);
    return () => window.removeEventListener("dm:quiz-done", done);
  }, []);

  const signedIn = Boolean(token());
  const ready = signedIn && !needsQuiz();

  return (
    <div className="min-h-screen bg-background text-foreground">
      <header className="dm-topbar">
        <Link className="dm-brand" to={home()}>Decision Mirror</Link>
        <nav aria-label="Main navigation" className="flex flex-wrap items-center gap-1">
          {ready && navigation.map((item) => (
            <NavLink className="dm-nav-link" key={item.to} to={item.to}>{item.label}</NavLink>
          ))}
          <ThemeToggle />
          {signedIn && <button className="dm-nav-link" onClick={signOut} type="button">Sign out</button>}
        </nav>
      </header>
      <div className="dm-content">
        <Outlet />
        {ready && pathname === "/quiz" && (
          <div className="dm-continue">
            <Link className="dm-button" to="/sessions/new">Continue to your first session</Link>
          </div>
        )}
      </div>
    </div>
  );
}

function GuestOnly() {
  return token() ? <Navigate replace to={home()} /> : <Outlet />;
}
function SignedIn() {
  return token() ? <Outlet /> : <Navigate replace to="/login" />;
}
function Onboarded() {
  return needsQuiz() ? <Navigate replace to="/quiz" /> : <Outlet />;
}

export default function App() {
  return (
    <Routes>
      <Route element={<Shell />}>
        <Route element={<GuestOnly />}>
          <Route path="login" element={<Login />} />
          <Route path="signup" element={<SignUp />} />
        </Route>
        <Route element={<SignedIn />}>
          <Route path="quiz" element={<Quiz />} />
          <Route element={<Onboarded />}>
            <Route path="dashboard" element={<Dashboard />} />
            <Route path="history" element={<History />} />
            <Route path="sessions/new" element={<NewSession />} />
            <Route path="sessions/:sessionId" element={<Chat />} />
          </Route>
        </Route>
        <Route path="*" element={<Navigate replace to={home()} />} />
      </Route>
    </Routes>
  );
}
