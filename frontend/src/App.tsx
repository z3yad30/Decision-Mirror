import { NavLink, Navigate, Outlet, Route, Routes } from "react-router-dom";

import { Button } from "./components/ui/button";
import { Chat } from "./pages/Chat";
import { Dashboard } from "./pages/Dashboard";
import { History } from "./pages/History";
import { NewSession } from "./pages/NewSession";
import { Quiz } from "./pages/Quiz";
import { SignUp } from "./pages/SignUp";

const navigation = [
  { to: "/signup", label: "Sign up" },
  { to: "/quiz", label: "Quiz" },
  { to: "/sessions/new", label: "New session" },
  { to: "/sessions/demo", label: "Chat" },
  { to: "/history", label: "History" },
  { to: "/dashboard", label: "Dashboard" },
];

function Layout() {
  return (
    <div className="min-h-screen bg-background text-foreground">
      <header className="border-b border-border bg-white">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-4 px-6 py-5">
          <NavLink className="text-lg font-semibold tracking-tight" to="/dashboard">
            Decision Mirror
          </NavLink>
          <nav aria-label="Main navigation" className="flex flex-wrap gap-2">
            {navigation.map((item) => (
              <NavLink
                className={({ isActive }) =>
                  `rounded-lg px-3 py-2 text-sm transition-colors ${
                    isActive
                      ? "bg-primary text-primary-foreground"
                      : "text-muted-foreground hover:bg-muted hover:text-foreground"
                  }`
                }
                key={item.to}
                to={item.to}
              >
                {item.label}
              </NavLink>
            ))}
            <Button asChild size="sm" variant="outline">
              <NavLink to="/sessions/new">Start a session</NavLink>
            </Button>
          </nav>
        </div>
      </header>
      <main className="mx-auto max-w-6xl px-6 py-10">
        <Outlet />
      </main>
    </div>
  );
}

export default function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<Navigate replace to="/dashboard" />} />
        <Route path="signup" element={<SignUp />} />
        <Route path="quiz" element={<Quiz />} />
        <Route path="sessions/new" element={<NewSession />} />
        <Route path="sessions/:sessionId" element={<Chat />} />
        <Route path="history" element={<History />} />
        <Route path="dashboard" element={<Dashboard />} />
        <Route path="*" element={<Navigate replace to="/dashboard" />} />
      </Route>
    </Routes>
  );
}
