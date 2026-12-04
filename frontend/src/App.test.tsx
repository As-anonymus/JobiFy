import { render, screen, waitFor } from "@testing-library/react";
import { QueryClientProvider } from "@tanstack/react-query";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { expect, test, vi } from "vitest";
import { AppRoutes, makeQueryClient, shouldRetry } from "./App";
import { ApiError, apiGet } from "./api/client";
import { HOME_FIXTURE } from "./test/fixtures";
import { mockFetch, renderAt } from "./test/setup";

test("renders five tabs when signed in", async () => {
  mockFetch({ "/api/me": { email: "owner@example.com" }, "/api/home": HOME_FIXTURE });
  renderAt("/");
  for (const t of ["Home", "Review", "Tracker", "Profiles", "More"]) {
    expect(await screen.findByText(t)).toBeInTheDocument();
  }
  await waitFor(() => expect(document.querySelector(".badge")).toHaveTextContent("3")); // review badge
});

test("redirects to login on 401", async () => {
  const assign = vi.fn();
  vi.stubGlobal("location", { ...window.location, assign });
  mockFetch({ "/api/me": 401 });
  renderAt("/");
  await waitFor(() => expect(assign).toHaveBeenCalledWith("/auth/login"));
  expect(screen.queryByText("Tracker")).not.toBeInTheDocument();
});

test("non-401 errors throw ApiError with detail", async () => {
  mockFetch({ "/api/x": [409, { detail: "nope" }] });
  await expect(apiGet("/api/x")).rejects.toMatchObject({ status: 409, message: "nope" });
  await expect(apiGet("/api/x")).rejects.toBeInstanceOf(ApiError);
});

test("shows an error state and Retry refetches /api/me", async () => {
  const calls = mockFetch({ "/api/me": [500, { detail: "boom" }], "/api/home": HOME_FIXTURE });
  renderAt("/");
  expect(await screen.findByText("Can't reach the Mac")).toBeInTheDocument();
  expect(screen.getByText("boom")).toBeInTheDocument();
  mockFetch({ "/api/me": { email: "owner@example.com" }, "/api/home": HOME_FIXTURE });
  await userEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(await screen.findByText("Tracker")).toBeInTheDocument();
  expect(calls.filter(([, p]) => p === "/api/me")).toHaveLength(1);
});

test("a 401 in a query is not retried", async () => {
  const assign = vi.fn();
  vi.stubGlobal("location", { ...window.location, assign });
  mockFetch({ "/api/me": { email: "o@example.com" }, "/api/home": 401 });
  const client = makeQueryClient();
  client.setDefaultOptions({ queries: { ...client.getDefaultOptions().queries, retryDelay: 0 } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <AppRoutes />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  await waitFor(() => expect(assign).toHaveBeenCalledTimes(1));
  await new Promise((r) => setTimeout(r, 100));
  expect(assign).toHaveBeenCalledTimes(1);
});

test("shouldRetry never retries a 4xx and retries 5xx or network errors at most twice", () => {
  for (const status of [400, 401, 403, 404, 409, 422]) {
    expect(shouldRetry(0, new ApiError(status, "x"))).toBe(false);
  }
  for (const err of [new ApiError(500, "x"), new ApiError(503, "x"), new TypeError("Failed to fetch")]) {
    expect(shouldRetry(0, err)).toBe(true);
    expect(shouldRetry(1, err)).toBe(true);
    expect(shouldRetry(2, err)).toBe(false);
  }
});
