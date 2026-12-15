import { useCallback, useEffect, useState } from "react";
import { AlertTriangle, FlaskConical, RefreshCw } from "lucide-react";

import { apiBaseUrl, probeApi, usingMock } from "../api/client";

/**
 * Says out loud when the app is not talking to the real API: either it was
 * asked to use fixtures, or the API cannot be reached at all.
 */
export function ApiStatusBanner() {
  const [reachable, setReachable] = useState(true);
  const [checking, setChecking] = useState(false);

  const check = useCallback(async () => {
    setChecking(true);

    try {
      setReachable(await probeApi());
    } finally {
      setChecking(false);
    }
  }, []);

  useEffect(() => {
    if (usingMock) {
      return;
    }

    let cancelled = false;

    void probeApi().then((ok) => {
      if (!cancelled) setReachable(ok);
    });

    return () => {
      cancelled = true;
    };
  }, []);

  if (usingMock) {
    return (
      <div className="fixed inset-x-0 bottom-0 z-50 border-t border-amber-300/70 bg-amber-100/95 px-4 py-2.5 text-amber-900 backdrop-blur dark:border-amber-400/40 dark:bg-amber-500/20 dark:text-amber-100">
        <div className="mx-auto flex max-w-6xl items-center gap-2 text-xs font-semibold sm:text-sm">
          <FlaskConical size={16} className="shrink-0" />
          <span>
            Fixture mode: VITE_USE_MOCK=true. Every profile, answer and message
            here is made up. Unset it and start the API to see your own data.
          </span>
        </div>
      </div>
    );
  }

  if (reachable) {
    return null;
  }

  return (
    <div className="fixed inset-x-0 bottom-0 z-50 border-t border-red-300/70 bg-red-100/95 px-4 py-2.5 text-red-900 backdrop-blur dark:border-red-400/40 dark:bg-red-500/20 dark:text-red-100">
      <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-3 gap-y-2 text-xs font-semibold sm:text-sm">
        <AlertTriangle size={16} className="shrink-0" />
        <span>
          No API at <code className="font-mono">{apiBaseUrl}</code>. Nothing on
          this screen is real until it answers.
        </span>
        <button
          type="button"
          onClick={() => void check()}
          className="ml-auto inline-flex items-center gap-1.5 rounded-lg border border-red-400/60 px-2.5 py-1 text-xs font-bold transition hover:bg-red-200/70 dark:hover:bg-red-500/30"
        >
          <RefreshCw className={checking ? "animate-spin" : ""} size={13} />
          {checking ? "Checking" : "Retry"}
        </button>
      </div>
    </div>
  );
}
