import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";
import { HOME_FIXTURE } from "../test/fixtures";
import { mockFetch, renderAt } from "../test/setup";

const STATUS = {
  backups: [{ name: "2026-12-22.zip", at: "2026-12-22T04:00:00Z", size_bytes: 1_200_000, before_restore: false }],
  last_at: "2026-12-22T04:00:00Z", error: "", folder_error: "", stale: false, keep: 14, folder: null,
};
const BASE = { "/api/me": { email: "a@b.c" }, "/api/home": HOME_FIXTURE };

test("Backups: restores a day only after a confirm that says what is kept", async () => {
  const calls = mockFetch({ ...BASE, "/api/backups": STATUS, "POST /api/backups/2026-12-22.zip/restore": { kept_applications: 2 } });
  renderAt("/profile");
  await userEvent.click(await screen.findByText("Backups"));
  await userEvent.click(screen.getByRole("button", { name: /^Restore / }));
  expect(calls.some((c) => c[0] === "POST")).toBe(false);
  const sheet = await screen.findByRole("dialog");
  expect(sheet).toHaveTextContent("nothing is sent twice");
  await userEvent.click(within(sheet).getByRole("button", { name: "Restore" }));
  await waitFor(() => expect(calls).toContainEqual(["POST", "/api/backups/2026-12-22.zip/restore"]));
  expect(await screen.findByText(/JobiFy is paused/)).toBeInTheDocument();
});

test("Backups: a failed backup shows on the row without opening it", async () => {
  mockFetch({ ...BASE, "/api/backups": { ...STATUS, error: "The last backup failed: No space left on device" } });
  renderAt("/profile");
  expect(await screen.findByText("The last backup failed: No space left on device")).toBeInTheDocument();
});

test("Backups: a wrong second folder says why", async () => {
  mockFetch({ ...BASE, "/api/backups": STATUS, "PUT /api/backups/folder": [422, { detail: "That folder isn't on this computer. Enter its full path." }] });
  renderAt("/profile");
  await userEvent.click(await screen.findByText("Backups"));
  await userEvent.type(screen.getByLabelText(/second folder/), "/nope");
  await userEvent.click(screen.getByRole("button", { name: "Save folder" }));
  expect(await screen.findByText(/isn't on this computer/)).toBeInTheDocument();
});
