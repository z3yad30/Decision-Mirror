import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter } from "react-router-dom";

import App from "./App";
import { apiBaseUrl } from "./api/client";
import "./index.css";
import "./theme.css";

async function startApp() {
  if (import.meta.env.DEV && import.meta.env.VITE_USE_MOCKS === "true" && apiBaseUrl === "/api") {
    const { worker } = await import("./mocks/browser");
    await worker.start({ onUnhandledFrame: "bypass" });
  }

  ReactDOM.createRoot(document.getElementById("root")!).render(
    <React.StrictMode>
      <BrowserRouter>
        <App />
      </BrowserRouter>
    </React.StrictMode>,
  );
}

void startApp();
