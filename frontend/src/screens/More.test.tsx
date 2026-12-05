import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";
import { HOME_FIXTURE, NAUKRI_PORTAL } from "../test/fixtures";
import { mockFetch, renderAt } from "../test/setup";

test("shows email, disabled rows, and re-login button only when unhealthy", async () => {
  const sick = { ...HOME_FIXTURE, worker: { paused: false, portals: [{ ...NAUKRI_PORTAL, health: "login_required" }] } };
  const calls = mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": sick, "POST /api/portals/naukri/login-ok": 204 });
  renderAt("/more");
  expect(await screen.findByText("a@b.c")).toBeInTheDocument();
  expect(screen.getByRole("switch", { name: "Tailor resume" })).toBeDisabled();
  await userEvent.click(await screen.findByText("I've logged in again"));
  await waitFor(() => expect(calls).toContainEqual(["POST", "/api/portals/naukri/login-ok"]));
  await waitFor(() => expect(calls.filter((c) => c[1] === "/api/home").length).toBeGreaterThan(1));
});

test("no re-login button when healthy", async () => {
  mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": HOME_FIXTURE });
  renderAt("/more");
  await screen.findByText("Logged in on the Mac");
  expect(screen.queryByText("I've logged in again")).toBeNull();
});

test("answer bank row navigates", async () => {
  mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": HOME_FIXTURE, "/api/answers?q=": [] });
  renderAt("/more");
  await userEvent.click(await screen.findByText("Answer bank"));
  expect(await screen.findByRole("heading", { name: "Answer bank" })).toBeInTheDocument();
});

const CONN_BASE = { "/api/me": { email: "a@b.c" }, "/api/home": HOME_FIXTURE };

test("gmail connect button navigates", async () => {
  mockFetch({ ...CONN_BASE, "/api/connections": { google: true, gmail: { connected: false }, workday_tenants: [] } });
  const assign = vi.fn();
  vi.stubGlobal("location", { ...window.location, assign });
  renderAt("/more");
  await userEvent.click(await screen.findByRole("button", { name: "Connect Gmail" }));
  expect(assign).toHaveBeenCalledWith("/auth/gmail/connect");
});

test("tenant shows account tick without secret", async () => {
  mockFetch({
    ...CONN_BASE,
    "/api/connections": {
      google: true,
      gmail: { connected: true },
      workday_tenants: [{ tenant: "db", has_password: true }, { tenant: "acme", has_password: false }],
    },
  });
  renderAt("/more");
  expect(await screen.findByText("db")).toBeInTheDocument();
  expect(screen.getByText("account ✓")).toBeInTheDocument();
  expect(screen.getByText("no account yet")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Connect Gmail" })).toBeNull();
  expect(screen.getByText("Connected")).toBeInTheDocument();
});

test("workday companies row navigates", async () => {
  mockFetch({ ...CONN_BASE, "/api/connections": { google: true, gmail: { connected: true }, workday_tenants: [] }, "/api/workday/companies": [] });
  renderAt("/more");
  await userEvent.click(await screen.findByText("Workday companies"));
  expect(await screen.findByRole("heading", { name: "Workday companies" })).toBeInTheDocument();
});

test("gmail row still offers connect when /api/connections fails", async () => {
  mockFetch({ ...CONN_BASE, "/api/connections": [500, { detail: "x" }] });
  renderAt("/more");
  expect(await screen.findByText("Couldn't check Gmail")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Connect Gmail" })).toBeInTheDocument();
});
