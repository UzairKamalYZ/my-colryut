import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "@/App";
import { setFetchImpl } from "@/lib/api";
import "@/styles.css";

async function start() {
  // VITE_MOCK=1 serves fixture JSON instead of calling the backend. The check is
  // statically replaced at build time, so the mocks are not shipped otherwise.
  if (import.meta.env.VITE_MOCK === "1") {
    const { createMockFetch } = await import("@/mocks/handlers");
    setFetchImpl(createMockFetch({ latencyMs: 250 }));
    console.info("[colruyt-intel] mock API enabled (VITE_MOCK=1)");
  }
  createRoot(document.getElementById("root")!).render(
    <StrictMode>
      <App />
    </StrictMode>,
  );
}

void start();
