import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter } from "react-router-dom";

import App from "./App";
import { usingMock } from "./api/client";
import "./index.css";

async function startApp() {
  // Fixtures only when they are asked for. A missing backend must fail loudly,
  // never fall back to made-up data.
  if (usingMock) {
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
