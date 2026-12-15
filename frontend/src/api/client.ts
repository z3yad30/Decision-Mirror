import createClient from "openapi-fetch";

import { setNeedsQuiz, signOut } from "../lib/session";
import type { paths } from "./schema";

export const apiBaseUrl = import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000";

export const api = createClient<paths>({
  baseUrl: apiBaseUrl,
});

api.use({
  onRequest({ request }) {
    const token = localStorage.getItem("access_token");

    if (token) {
      const headers = new Headers(request.headers);

      headers.set("Authorization", `Bearer ${token}`);

      return new Request(request, {
        headers,
      });
    }

    return request;
  },
});

// Keeps the journey guards in step with what the API says.
api.use({
  onResponse({ request, response }) {
    const path = new URL(request.url).pathname;
    if (response.ok && path.endsWith("/auth/register")) setNeedsQuiz(true);
    if (response.ok && path.endsWith("/quiz/answers")) {
      setNeedsQuiz(false);
      window.dispatchEvent(new Event("dm:quiz-done"));
    }
    if (response.status === 401 && !path.includes("/auth/")) signOut();
    return response;
  },
});
