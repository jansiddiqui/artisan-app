import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router";
import { ensureAwake } from "./api";
import App from "./App";
import "./index.css";
import { AppProvider } from "./state";

// Start waking a sleeping backend right away, while the first screen renders.
ensureAwake().catch(() => { /* the first real request will show the error */ });

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <AppProvider>
      <BrowserRouter>
        <App />
      </BrowserRouter>
    </AppProvider>
  </StrictMode>,
);
