import { render } from "@testing-library/react";
import { createMemoryHistory } from "@tanstack/react-router";
import { QueryClient } from "@tanstack/react-query";
import { App } from "@/App";
import { setFetchImpl } from "@/lib/api";
import { createAppRouter } from "@/router";
import { createMockFetch, resetMockState } from "@/mocks/handlers";

/** Render the whole app at `path`, backed by the mock API. */
export function renderApp(path: string) {
  resetMockState();
  setFetchImpl(createMockFetch());
  const router = createAppRouter(createMemoryHistory({ initialEntries: [path] }));
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return { router, ...render(<App router={router} queryClient={queryClient} />) };
}

/** Intl fr-BE uses (narrow) no-break spaces; match amounts loosely. */
export const money = (s: string) => new RegExp(s.replace(/ /g, "[\\s\\u00a0\\u202f]").replace(/€/g, "€"));
