const TOKEN_KEY = "access_token";
const QUIZ_DONE_KEY = "decision_mirror_quiz_complete";

export function getToken(): string | null {
  return (
    localStorage.getItem(TOKEN_KEY) ?? localStorage.getItem("token")
  );
}

export function setToken(token: string) {
  localStorage.setItem(TOKEN_KEY, token);
}

export function clearSession() {
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem("token");
  localStorage.removeItem(QUIZ_DONE_KEY);
}

export function hasCompletedQuiz(): boolean {
  return localStorage.getItem(QUIZ_DONE_KEY) === "true";
}

export function markQuizComplete() {
  localStorage.setItem(QUIZ_DONE_KEY, "true");
}

/** Where a visitor belongs right now: account, then reflection, then profile. */
export function landingPath(): string {
  if (!getToken()) return "/signup";
  return hasCompletedQuiz() ? "/dashboard" : "/quiz";
}
