import {
  Navigate,
  NavLink,
  Outlet,
  Route,
  Routes,
  useLocation,
  useNavigate,
} from "react-router-dom";
import { History as HistoryIcon, LayoutDashboard, LogOut, Plus } from "lucide-react";

import { ThemeToggle } from "./components/ThemeToggle";
import { Button } from "./components/ui/button";
import { Chat } from "./pages/Chat";
import { Dashboard } from "./pages/Dashboard";
import { History } from "./pages/History";
import { Login } from "./pages/Login";
import { NewSession } from "./pages/NewSession";
import { Quiz } from "./pages/Quiz";
import { SignUp } from "./pages/SignUp";
import { clearSession, getToken, landingPath } from "./lib/journey";

const appNavigation = [
  { to: "/dashboard", label: "Dashboard", icon: LayoutDashboard },
  { to: "/history", label: "History", icon: HistoryIcon },
];

function Brand() {
  return (
    <NavLink
      className="whitespace-nowrap text-sm font-semibold tracking-tight text-[var(--dm-ink)] sm:text-lg"
      to="/dashboard"
    >
      Decision Mirror
    </NavLink>
  );
}

function SignOutButton() {
  const navigate = useNavigate();

  return (
    <button
      type="button"
      aria-label="Sign out"
      title="Sign out"
      onClick={() => {
        clearSession();
        navigate("/signup", { replace: true });
      }}
      className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl text-[var(--dm-ink-2)] transition hover:bg-[var(--dm-surface-2)] hover:text-[var(--dm-ink)]"
    >
      <LogOut size={17} />
    </button>
  );
}

/** Signed-in shell for the profile screens: the only place with full navigation. */
function AppLayout() {
  return (
    <div className="min-h-screen bg-background text-foreground">
      <header className="dm-panel">
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-2 px-3 py-3 md:px-6">
          <Brand />

          <div className="flex items-center gap-1 sm:gap-2">
            <nav aria-label="Main navigation" className="flex items-center gap-1">
              {appNavigation.map((item) => {
                const Icon = item.icon;

                return (
                  <NavLink
                    aria-label={item.label}
                    className={({ isActive }) =>
                      `flex items-center gap-1.5 whitespace-nowrap rounded-lg px-2 py-2 text-xs font-semibold transition-colors sm:px-3 sm:text-sm ${
                        isActive
                          ? "bg-[var(--dm-chip)] text-[var(--dm-ink)]"
                          : "text-[var(--dm-ink-2)] hover:bg-[var(--dm-surface-2)] hover:text-[var(--dm-ink)]"
                      }`
                    }
                    key={item.to}
                    to={item.to}
                  >
                    <Icon className="sm:hidden" size={16} />
                    <span className="hidden sm:inline">{item.label}</span>
                  </NavLink>
                );
              })}
            </nav>

            <Button asChild className="hidden sm:inline-flex" size="sm">
              <NavLink to="/sessions/new">New decision</NavLink>
            </Button>

            <Button
              asChild
              aria-label="New decision"
              className="h-9 w-9 px-0 sm:hidden"
              size="sm"
            >
              <NavLink to="/sessions/new">
                <Plus size={16} />
              </NavLink>
            </Button>

            <ThemeToggle />

            <SignOutButton />
          </div>
        </div>
      </header>

      <main className="mx-auto w-full max-w-6xl px-4 py-6 md:px-6 md:py-8">
        <Outlet />
      </main>
    </div>
  );
}

/** Signed-in shell for the journey itself: one way out, no jumping ahead. */
function JourneyLayout() {
  return (
    <div className="min-h-screen bg-background text-foreground">
      <header className="dm-panel">
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-3 px-4 py-3 md:px-6">
          <Brand />

          <div className="flex items-center gap-2">
            <NavLink
              className="rounded-lg px-2.5 py-1.5 text-xs font-semibold text-[var(--dm-ink-2)] transition hover:bg-[var(--dm-surface-2)] hover:text-[var(--dm-ink)]"
              to="/dashboard"
            >
              Dashboard
            </NavLink>

            <ThemeToggle />
          </div>
        </div>
      </header>

      <main className="mx-auto w-full max-w-6xl px-4 py-6 md:px-6 md:py-8">
        <Outlet />
      </main>
    </div>
  );
}

/** Everything except sign-up and sign-in needs an account. */
function RequireAccount() {
  const location = useLocation();

  if (!getToken()) {
    return <Navigate replace state={{ from: location.pathname }} to="/login" />;
  }

  return <Outlet />;
}

export default function App() {
  return (
    <Routes>
      <Route element={<SignUp />} path="/signup" />
      <Route element={<Login />} path="/login" />

      <Route element={<RequireAccount />}>
        <Route element={<JourneyLayout />}>
          <Route element={<Quiz />} path="/quiz" />
          <Route element={<NewSession />} path="/sessions/new" />
          <Route element={<Chat />} path="/sessions/:sessionId" />
        </Route>

        <Route element={<AppLayout />}>
          <Route element={<Dashboard />} path="/dashboard" />
          <Route element={<History />} path="/history" />
        </Route>
      </Route>

      <Route element={<Navigate replace to={landingPath()} />} path="/" />
      <Route element={<Navigate replace to={landingPath()} />} path="*" />
    </Routes>
  );
}
