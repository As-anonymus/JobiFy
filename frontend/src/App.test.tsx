import { screen, waitFor } from "@testing-library/react";
import { expect, test, vi } from "vitest";
import { ApiError, apiGet } from "./api/client";
import { HOME_FIXTURE } from "./test/fixtures";
import { mockFetch, renderAt } from "./test/setup";

test("renders five tabs when signed in", async () => {
  mockFetch({ "/api/me": { email: "owner@example.com" }, "/api/home": HOME_FIXTURE });
  renderAt("/");
  for (const t of ["Home", "Review", "Tracker", "Profiles", "More"]) {
    expect(await screen.findByText(t)).toBeInTheDocument();
  }
  expect(await screen.findByText("3")).toBeInTheDocument(); // review badge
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
