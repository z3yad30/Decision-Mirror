const TOKEN_KEY = "access_token";
const QUIZ_DONE_KEY = "decision_mirror_quiz_complete";
const ACCOUNT_KEY = "decision_mirror_has_account";
const QUIZ_INDEX_KEY = "decision_mirror_quiz_index";

export function getToken(): string | null {
  return (
    localStorage.getItem(TOKEN_KEY) ?? localStorage.getItem("token")
  );
}

export function setToken(token: string) {
  localStorage.setItem(TOKEN_KEY, token);
}

/** Signing out keeps the account marker: the next visit is a sign-in, not a sign-up. */
export function clearSession() {
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem("token");
  localStorage.removeItem(QUIZ_DONE_KEY);
  localStorage.removeItem(QUIZ_INDEX_KEY);
}

/** True once an account has been created in this browser. */
export function hasAccount(): boolean {
  return localStorage.getItem(ACCOUNT_KEY) === "true";
}

export function markAccountCreated() {
  localStorage.setItem(ACCOUNT_KEY, "true");
}

export function hasCompletedQuiz(): boolean {
  return localStorage.getItem(QUIZ_DONE_KEY) === "true";
}

export function markQuizComplete() {
  localStorage.setItem(QUIZ_DONE_KEY, "true");
}

/**
 * Where a visitor belongs right now: an account and a token go to their work,
 * a returning visitor without one goes to sign-in, and a first visit goes to
 * sign-up.
 */
export function landingPath(): string {
  if (getToken()) return hasCompletedQuiz() ? "/dashboard" : "/quiz";
  return hasAccount() ? "/login" : "/signup";
}

/** The question the reflection was left on, so returning does not restart it. */
export function savedQuizIndex(): number {
  const stored = Number(localStorage.getItem(QUIZ_INDEX_KEY));

  return Number.isFinite(stored) && stored > 0 ? Math.floor(stored) : 0;
}

export function saveQuizIndex(index: number) {
  localStorage.setItem(QUIZ_INDEX_KEY, String(index));
}

export function clearQuizIndex() {
  localStorage.removeItem(QUIZ_INDEX_KEY);
}
