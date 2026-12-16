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
import { ApiStatusBanner } from "./components/ApiStatusBanner";
import { ThemeToggle } from "./components/ThemeToggle";
import { Button } from "./components/ui/button";
import { Chat } from "./pages/Chat";
import { Dashboard } from "./pages/Dashboard";
import { History } from "./pages/History";
import { Intro } from "./pages/Intro";
import { Login } from "./pages/Login";
import { NewSession } from "./pages/NewSession";
import { Quiz } from "./pages/Quiz";
import { SignUp } from "./pages/SignUp";
import {
  clearSession,
  getToken,
  hasCompletedQuiz,
  landingPath,
} from "./lib/journey";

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
        navigate("/login", { replace: true });
      }}
      className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl text-[var(--dm-ink-2)] transition hover:bg-[var(--dm-surface-2)] hover:text-[var(--dm-ink)]"
    >
      <LogOut size={17} />
    </button>
  );
}

/**
 * The signed-in shell. The same navigation is on every screen, so the profile,
 * the history and a new decision are always one click away.
 */
function AppLayout() {
  return (
    <div className="min-h-screen text-[var(--dm-ink)]">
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

      <main className="mx-auto w-full max-w-6xl px-4 py-6 pb-16 md:px-6 md:py-8 md:pb-20">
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

  // Until the reflection is finished it is the only thing to do: no jumping to
  // the profile or the history, and coming back lands on the same question.
  // The intro is allowed too, so a fresh account is told what comes next before
  // the first question instead of landing in it.
  if (
    !hasCompletedQuiz() &&
    location.pathname !== "/quiz" &&
    location.pathname !== "/intro"
  ) {
    return <Navigate replace to="/quiz" />;
  }

  return <Outlet />;
}

/** The reflection has no navigation: one way forward, and sign out. */
function ReflectionLayout() {
  return (
    <div className="min-h-screen text-[var(--dm-ink)]">
      <header className="dm-panel">
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-3 px-4 py-3 md:px-6">
          <Brand />

          <div className="flex items-center gap-2">
            <ThemeToggle />
            <SignOutButton />
          </div>
        </div>
      </header>

      <main className="mx-auto w-full max-w-6xl px-4 py-6 pb-16 md:px-6 md:py-8">
        <Outlet />
      </main>
    </div>
  );
}

export default function App() {
  return (
    <>
      <ApiStatusBanner />

      <Routes>
        <Route element={<SignUp />} path="/signup" />
        <Route element={<Login />} path="/login" />

        <Route element={<RequireAccount />}>
          <Route element={<ReflectionLayout />}>
            <Route element={<Intro />} path="/intro" />
            <Route element={<Quiz />} path="/quiz" />
          </Route>

          <Route element={<AppLayout />}>
            <Route element={<NewSession />} path="/sessions/new" />
            <Route element={<Chat />} path="/sessions/:sessionId" />
            <Route element={<Dashboard />} path="/dashboard" />
            <Route element={<History />} path="/history" />
          </Route>
        </Route>

        <Route element={<Navigate replace to={landingPath()} />} path="/" />
        <Route element={<Navigate replace to={landingPath()} />} path="*" />
      </Routes>
    </>
  );
}
