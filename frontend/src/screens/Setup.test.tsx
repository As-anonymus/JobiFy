import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, test, vi } from "vitest";
import { HOME_FIXTURE } from "../test/fixtures";
import { mockFetch, renderAt } from "../test/setup";

const FIRST = { mode: "pin", needs_setup: true, here: true };
const LEFT = { pin: true, installed: true, email: "a@b.c", chrome: true, resume: false, name: true, search: false, gmail: false };
const ME = { "/api/me": { email: "a@b.c" }, "/api/home": HOME_FIXTURE };

const stubAssign = () => {
  const assign = vi.fn();
  vi.stubGlobal("location", { ...window.location, assign });
  return assign;
};
const type = (label: string | RegExp, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });

test("first start: name, email and PIN, then the checklist; no sign-in needed to see it", async () => {
  const assign = stubAssign();
  const calls = mockFetch({ "/api/setup": FIRST, "POST /api/setup": 204 });
  renderAt("/sign-in");
  await screen.findByText("Welcome to JobiFy");
  const go = screen.getByRole("button", { name: "Continue" });
  type("First name", "Asha"); type("Last name", "Rao"); type("Email for job applications", "a@b.c");
  type(/Choose a PIN/, "48x2913"); type("PIN again", "482914");
  expect(screen.getByRole("alert")).toHaveTextContent("different");
  expect(go).toBeDisabled();
  type("PIN again", "482913");
  fireEvent.click(go);
  await waitFor(() => expect(assign).toHaveBeenCalledWith("/setup"));
  expect(calls).toContainEqual(["POST", "/api/setup", { first_name: "Asha", last_name: "Rao", email: "a@b.c", pin: "482913" }]);
  expect(calls.some(([, p]) => p === "/api/me")).toBe(false);
});

test("a wrong PIN is said, not redirected", async () => {
  const assign = stubAssign();
  mockFetch({ "/api/setup": { ...FIRST, needs_setup: false }, "POST /api/setup/sign-in": [429, { detail: "Too many wrong tries. Try again in 1 minute." }] });
  renderAt("/sign-in");
  fireEvent.change(await screen.findByLabelText("PIN"), { target: { value: "111222" } });
  fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Try again in 1 minute");
  expect(assign).not.toHaveBeenCalled();
});

test("a phone can't do the first setup", async () => {
  mockFetch({ "/api/setup": { ...FIRST, here: false } });
  renderAt("/sign-in");
  expect(await screen.findByText(/Finish the setup on the/)).toBeInTheDocument();
  expect(screen.queryByLabelText("First name")).toBeNull();
});

test("the checklist shows what is left and uploads the resume as it is", async () => {
  mockFetch({ ...ME, "/api/setup/steps": LEFT });
  renderAt("/setup");
  expect(await screen.findByText(/2 steps left/)).toBeInTheDocument();
  expect(within(screen.getByRole("region", { name: "Your resume" })).getByText("To do")).toBeInTheDocument();
  const put = vi.fn(async (_url: RequestInfo | URL, _init?: RequestInit) => new Response(null, { status: 204 }));
  vi.stubGlobal("fetch", put);
  const file = new File(["%PDF-1.7"], "cv.pdf", { type: "application/pdf" });
  fireEvent.change(screen.getByLabelText("Choose PDF"), { target: { files: [file] } });
  await waitFor(() => expect(put).toHaveBeenCalledWith("/api/setup/resume", expect.objectContaining({ method: "PUT", body: file })));
});

test("Gmail connects with an app password and shows why it failed", async () => {
  const calls = mockFetch({ ...ME, "/api/setup/steps": LEFT, "PUT /api/connections/gmail": [400, { detail: "Gmail didn't accept that." }] });
  renderAt("/setup");
  fireEvent.change(await screen.findByLabelText("App password"), { target: { value: "abcd efgh ijkl mnop" } });
  fireEvent.click(screen.getByRole("button", { name: "Connect Gmail" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("didn't accept");
  expect(calls).toContainEqual(["PUT", "/api/connections/gmail", { app_password: "abcd efgh ijkl mnop" }]);
});

test("Home reminds until it is done; Google sign-in never sees it", async () => {
  mockFetch({ ...ME, "/api/setup/steps": LEFT });
  const { unmount } = renderAt("/");
  expect(await screen.findByRole("link", { name: /Finish setting up/ })).toHaveAttribute("href", "/setup");
  unmount();
  const calls = mockFetch({ ...ME, "/api/setup/steps": { ...LEFT, pin: false } });
  renderAt("/");
  await waitFor(() => expect(calls.some(([, p]) => p === "/api/setup/steps")).toBe(true));
  expect(screen.queryByText("Finish setting up")).toBeNull();
});

test("Profile: app password instead of Google, change PIN, quit and the download page", async () => {
  const calls = mockFetch({
    ...ME, "/api/setup/steps": LEFT, "/api/connections": { google: false, gmail: { connected: false, can_send: false }, workday_tenants: [] },
    "/api/update": { current_version: "1.22.0", mode: "app", available: false, changes: [], dirty: [], state: null }, "POST /api/setup/quit": [202, { closing: true }],
  });
  renderAt("/profile");
  expect(await screen.findByLabelText("App password")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /App updates/ })).toHaveAttribute("href", expect.stringContaining("releases/tag/installer"));
  expect(screen.getByLabelText("Current PIN")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Quit" }));
  expect(await screen.findByText(/JobiFy is closed/)).toBeInTheDocument();
  expect(calls.some(([m, p]) => m === "POST" && p === "/api/setup/quit")).toBe(true);
});
