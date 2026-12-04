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

type Route = unknown | number | [number, unknown];
export type Call = [string, string] | [string, string, unknown];

/** Keys: "/path?query" (GET) or "METHOD /path". Values: JSON body, status number, or [status, body]. */
export function mockFetch(routes: Record<string, Route>): Call[] {
  const calls: Call[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const method = (init?.method ?? "GET").toUpperCase();
      const path = String(input);
      const body = init?.body ? JSON.parse(String(init.body)) : undefined;
      calls.push(body === undefined ? [method, path] : [method, path, body]);
      const hit = method === "GET" ? (routes[path] ?? routes[`GET ${path}`]) : routes[`${method} ${path}`];
      const found = path in routes || `${method} ${path}` in routes;
      if (!found) return new Response("{}", { status: 404 });
      let status = 200;
      let payload: unknown = hit;
      if (typeof hit === "number") {
        status = hit;
        payload = undefined;
      } else if (Array.isArray(hit) && hit.length === 2 && typeof hit[0] === "number") {
        [status, payload] = hit as [number, unknown];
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
