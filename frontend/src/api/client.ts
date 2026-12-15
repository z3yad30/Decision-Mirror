import createClient from "openapi-fetch";

import type { paths } from "./schema";

export const apiBaseUrl = import.meta.env.VITE_API_BASE_URL ?? "/api";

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