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
