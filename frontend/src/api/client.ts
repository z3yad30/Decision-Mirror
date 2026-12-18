import createClient from "openapi-fetch";

import type { paths } from "./schema";

/**
 * Where the real API lives. There is no silent fallback: if this address is
 * wrong the app says so on screen instead of quietly serving fixtures.
 */
const configuredBaseUrl = import.meta.env.VITE_API_BASE_URL?.trim();

export const apiBaseUrl = (
  configuredBaseUrl && configuredBaseUrl.length > 0
    ? configuredBaseUrl
    : "http://127.0.0.1:8000"
).replace(/\/+$/, "");

/**
 * Fixtures are opt-in only. Set `VITE_USE_MOCK=true` to run the app without a
 * backend; everything the app shows is then made up, and it says so.
 */
export const usingMock = import.meta.env.VITE_USE_MOCK === "true";

export const api = createClient<paths>({
  baseUrl: apiBaseUrl,
});

/**
 * The draft a person was typing, kept across a forced sign-in.
 *
 * A 401 clears the token and sends them to Login; without this, the message
 * they were in the middle of writing would be gone when they came back.
 */
export const DRAFT_PREFIX = "draft:chat:";

export function saveDraft(sessionId: string, text: string): void {
  try {
    if (text.trim()) {
      sessionStorage.setItem(DRAFT_PREFIX + sessionId, text);
    } else {
      sessionStorage.removeItem(DRAFT_PREFIX + sessionId);
    }
  } catch {
    // A browser that refuses sessionStorage must not break the screen.
  }
}

export function takeDraft(sessionId: string): string {
  try {
    const text = sessionStorage.getItem(DRAFT_PREFIX + sessionId) ?? "";
    sessionStorage.removeItem(DRAFT_PREFIX + sessionId);
    return text;
  } catch {
    return "";
  }
}

/** Where a signed-out person is sent, and where they go back to. */
export const SIGNED_OUT_PATH = "/login";
export const RETURN_TO_KEY = "after-sign-in";

/**
 * A 401 means the session ended: forget the token, remember the page, and send
 * the person to sign in again with one plain sentence.
 */
function endSession(): void {
  localStorage.removeItem("access_token");
  localStorage.removeItem("token");
  if (
    typeof window !== "undefined" &&
    !window.location.pathname.startsWith(SIGNED_OUT_PATH)
  ) {
    sessionStorage.setItem(
      RETURN_TO_KEY,
      window.location.pathname + window.location.search,
    );
    window.location.assign(`${SIGNED_OUT_PATH}?ended=1`);
  }
}

api.use({
  onResponse({ response }) {
    if (response.status === 401) {
      endSession();
    }
    return response;
  },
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

/**
 * Ask the API whether it is there. Any HTTP answer counts, including the 401
 * an unauthenticated request gets; only a network failure means "not running".
 */
export async function probeApi(signal?: AbortSignal): Promise<boolean> {
  if (usingMock) {
    return true;
  }

  try {
    await fetch(`${apiBaseUrl}/quiz`, {
      method: "GET",
      headers: { Accept: "application/json" },
      signal,
    });

    return true;
  } catch {
    return false;
  }
}

/**
 * The message the API sent, if it sent a usable one. FastAPI puts a string in
 * `detail` for its own errors and a list of issues for a rejected body.
 */
/**
 * One plain sentence for each status the API can answer with. The API sends a
 * usable sentence of its own for all of these, so these are the fallback for a
 * response that arrives without one: a proxy error page, an older server, or a
 * detail this app does not expect.
 */
const STATUS_SENTENCES: Record<number, string> = {
  400: "Something in that request was not right. Check what you entered and try again.",
  401: "You are signed out. Sign in again to carry on.",
  404: "That is not here any more. It may have been removed.",
  409: "That has already been done, or the conversation has moved on. Reload to see where it stands.",
  422: "That choice was not one of the options on this decision.",
  429: "Too many requests just now. Wait a moment and try again.",
  503: "The assistant is not answering right now. Nothing was saved. Try again in a moment.",
};

/** Details that say nothing to a person, so the status sentence is better. */
const BARE_DETAILS = new Set(["Not found", "This feature is not available on this server"]);

/**
 * The sentence to show for a failed request: the API's own when it sent one,
 * otherwise a plain sentence for its status, otherwise the caller's fallback.
 */
export function errorMessage(
  status: number | undefined,
  error: unknown,
  fallback: string,
): string {
  const detail = errorDetail(error, "");

  if (detail && !BARE_DETAILS.has(detail)) {
    return detail;
  }

  const byStatus = status === undefined ? undefined : STATUS_SENTENCES[status];

  return byStatus ?? fallback;
}

export function errorDetail(error: unknown, fallback: string): string {
  const detail = (error as { detail?: unknown } | undefined)?.detail;

  if (typeof detail === "string" && detail.trim()) {
    return detail;
  }

  if (Array.isArray(detail) && detail.length > 0) {
    const first = detail[0] as { msg?: string };

    if (typeof first?.msg === "string") {
      return first.msg;
    }
  }

  return fallback;
}
