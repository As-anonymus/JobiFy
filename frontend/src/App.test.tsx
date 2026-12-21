import { render, screen, waitFor, within } from "@testing-library/react";
import { QueryClientProvider } from "@tanstack/react-query";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router-dom";
import { expect, test, vi } from "vitest";
import { AppRoutes, makeQueryClient, shouldRetry } from "./App";
import { ApiError, apiGet } from "./api/client";
import { APP_DEFAULT, HOME_FIXTURE, NEW_PROFILE, PS_DEFAULT } from "./test/fixtures";
import { mockFetch, renderAt } from "./test/setup";

test("TabBar renders exactly Home, Review, Tracker, Analytics, Resume, Profile", async () => {
  mockFetch({ "/api/me": { email: "owner@example.com" }, "/api/home": HOME_FIXTURE });
  renderAt("/");
  const nav = await screen.findByRole("navigation", { name: "Main" });
  const links = within(nav).getAllByRole("link");
  expect(links.map((a) => a.getAttribute("href"))).toEqual(["/", "/review", "/tracker", "/analytics", "/resume", "/profile"]);
  expect(links.map((a) => a.querySelector(".lbl")?.textContent)).toEqual(["Home", "Review", "Tracker", "Analytics", "Resume", "Profile"]);
  expect(within(nav).queryByText("More")).toBeNull();
  expect(within(nav).queryByText("Profiles")).toBeNull();
  await waitFor(() => expect(nav.querySelector(".badge")).toHaveTextContent("3")); // review badge
});

function Where() {
  return <output data-testid="where">{useLocation().pathname}</output>;
}

test("redirects old More and Profiles routes", async () => {
  const cases: [string, string, string][] = [
    ["/more", "/profile", "Profile"],
    ["/more/pacing", "/profile/pacing", "Pacing"],
    ["/more/answers", "/profile/answers", "Answer bank"],
    ["/more/workday", "/profile/workday", "Workday companies"],
    ["/profiles", "/profile", "Profile"],
    ["/profiles/new", "/profile/search/new", "New profile"],
    ["/profiles/3", "/profile/search/3", "Edit profile"],
  ];
  for (const [from, to, heading] of cases) {
    mockFetch({
      "/api/me": { email: "a@b.c" },
      "/api/home": HOME_FIXTURE,
      "/api/profiles": [],
      "/api/profiles/3": { id: 3, ...NEW_PROFILE },
      "/api/answers?q=": [],
      "/api/workday/companies": [],
      "/api/settings/portals/naukri": PS_DEFAULT,
      "/api/settings/app": APP_DEFAULT,
    });
    const { unmount } = renderAt(from, <><AppRoutes /><Where /></>);
    expect(await screen.findByRole("heading", { level: 2, name: heading })).toBeInTheDocument();
    expect(screen.getByTestId("where")).toHaveTextContent(to);
    unmount();
  }
});

test("an unknown path redirects to Home", async () => {
  mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": HOME_FIXTURE });
  renderAt("/no/such/page", <><AppRoutes /><Where /></>);
  await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent(/^\/$/));
  expect(await screen.findByRole("region", { name: "Needs you" })).toBeInTheDocument();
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
