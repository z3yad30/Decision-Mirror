export const token = () => localStorage.getItem("access_token") ?? localStorage.getItem("token");
export const needsQuiz = () => localStorage.getItem("dm_needs_quiz") === "1";
export const setNeedsQuiz = (on: boolean) =>
  on ? localStorage.setItem("dm_needs_quiz", "1") : localStorage.removeItem("dm_needs_quiz");

export function signOut() {
  ["access_token", "token", "dm_needs_quiz"].forEach((key) => localStorage.removeItem(key));
  Object.keys(localStorage)
    .filter((key) => /quiz|session|ready/i.test(key))
    .forEach((key) => localStorage.removeItem(key));
  window.location.assign("/login");
}
