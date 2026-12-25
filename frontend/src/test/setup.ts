import "@testing-library/jest-dom/vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render } from "@testing-library/react";
import { createElement, type ReactElement } from "react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, vi } from "vitest";
import { AppRoutes } from "../App";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

/** A route value is a JSON body, a bare status number (empty body), or `[status, body]` where status is 100-599. */
type Route = unknown;
export type Call = [string, string] | [string, string, unknown];

const isStatusPair = (v: unknown): v is [number, unknown] =>
  Array.isArray(v) && v.length === 2 && typeof v[0] === "number" && v[0] >= 100 && v[0] <= 599;

/** Keys: "/path?query" (GET) or "METHOD /path". Unmatched requests (including a non-GET to a GET-only key) return 404. */
export function mockFetch(routes: Record<string, Route>): Call[] {
  const calls: Call[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const method = (init?.method ?? "GET").toUpperCase();
      const path = String(input);
      const body = init?.body instanceof Blob ? init.body : init?.body ? JSON.parse(String(init.body)) : undefined;
      calls.push(body === undefined ? [method, path] : [method, path, body]);
      const key = method === "GET" && path in routes ? path : `${method} ${path}`;
      if (!(key in routes)) return new Response("{}", { status: 404 });
      const hit = routes[key];
      let status = 200;
      let payload: unknown = hit;
      if (typeof hit === "number") {
        status = hit;
        payload = undefined;
      } else if (isStatusPair(hit)) {
        [status, payload] = hit;
      }
      return new Response(payload === undefined ? null : JSON.stringify(payload), {
        status,
        headers: { "Content-Type": "application/json" },
      });
    }),
  );
  return calls;
}

export function renderAt(path: string, ui?: ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    createElement(
      QueryClientProvider,
      { client },
      createElement(MemoryRouter, { initialEntries: [path] }, ui ?? createElement(AppRoutes)),
    ),
  );
}
