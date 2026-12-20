import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";
import { mockFetch, renderAt } from "../test/setup";
import { AppUpdates, type UpdateStatus } from "./AppUpdates";

const BASE: UpdateStatus = {
  current_version: "1.9.5", mode: "git", branch: "main", latest_version: "1.10.0", behind: 2, available: true,
  changes: [{ version: "1.10.0", date: "2026-12-20", body: "### Added\n- Update from your phone." }],
  dirty: [], last_checked: "2026-12-19T10:00:00Z", check_error: null, can_update: true, blocked: null, state: null,
  busy: false,
};

test("App updates: shows what's new and starts the update after a confirm", async () => {
  const calls = mockFetch({
    "/api/update": BASE,
    "POST /api/update/start": [202, { phase: "starting", message: "Starting the update", to_version: "1.10.0" }],
  });
  renderAt("/", <AppUpdates />);
  expect(await screen.findByText(/v1\.10\.0 is ready/)).toBeInTheDocument();
  expect(screen.getByText("Update from your phone.")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Update & restart" }));
  const sheet = await screen.findByRole("dialog", { name: "Update to v1.10.0?" });
  await userEvent.click(within(sheet).getByRole("button", { name: "Update & restart" }));
  await waitFor(() => expect(calls).toContainEqual(["POST", "/api/update/start"]));
  expect(await screen.findByText("Starting the update")).toBeInTheDocument();
});

test("App updates: a blocked update says why and offers no button", async () => {
  mockFetch({ "/api/update": { ...BASE, can_update: false, dirty: ["backend/x.py"], blocked: "This copy has local edits, so updating could overwrite them." } });
  renderAt("/", <AppUpdates />);
  expect(await screen.findByText(/local edits/)).toBeInTheDocument();
  expect(screen.getByText("Edited: backend/x.py")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Update & restart" })).toBeDisabled();
});

test("App updates: a copy updated directly shows no buttons", async () => {
  mockFetch({ "/api/update": { ...BASE, mode: "direct", available: false, behind: 0, can_update: false, blocked: "This copy isn't linked to a GitHub branch, so it is updated directly." } });
  renderAt("/", <AppUpdates />);
  expect(await screen.findByText("v1.9.5 · updated directly")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Check now" })).toBeNull();
});

test("App updates: an unlinked copy says so and Check now links it", async () => {
  const calls = mockFetch({
    "/api/update": { ...BASE, mode: "unlinked", branch: "claude/setup", available: false, behind: 0, can_update: false,
      blocked: "This copy's branch (claude/setup) isn't linked to GitHub yet. Tap Check now to link it to origin/main." },
    "POST /api/update/check": { ...BASE, available: false, behind: 0 },
  });
  renderAt("/", <AppUpdates />);
  expect(await screen.findByText("v1.9.5 · not linked to GitHub yet")).toBeInTheDocument();
  expect(screen.getByText(/Tap Check now to link it/)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Check now" }));
  await waitFor(() => expect(calls).toContainEqual(["POST", "/api/update/check"]));
});
