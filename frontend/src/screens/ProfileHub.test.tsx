import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";
import { HOME_FIXTURE, NAUKRI_PORTAL, NEW_PROFILE, PS_DEFAULT } from "../test/fixtures";
import { mockFetch, renderAt } from "../test/setup";

const BASE = { "/api/me": { email: "a@b.c" }, "/api/home": HOME_FIXTURE };
const card = (name: string) => screen.getByRole("region", { name });

test("ProfileHub shows four cards and links to the existing editors", async () => {
  mockFetch({
    ...BASE,
    "/api/profiles": [{ id: 3, ...NEW_PROFILE, name: "Backend · Bengaluru" }],
    "/api/settings/portals/naukri": PS_DEFAULT,
    "/api/connections": { google: true, gmail: { connected: true }, workday_tenants: [] },
  });
  renderAt("/profile");
  expect(await screen.findByRole("heading", { level: 2, name: "Profile" })).toBeInTheDocument();
  const titles = ["Job search", "Job sites", "Email & AI", "App"];
  expect(screen.getAllByRole("region").map((r) => r.querySelector("h3")?.textContent)).toEqual(titles);

  // Search profiles: each profile opens its editor; "New profile" opens a blank one.
  const profile = await within(card("Job search")).findByRole("link", { name: /Backend · Bengaluru/ });
  expect(profile).toHaveAttribute("href", "/profile/search/3");
  expect(profile).toHaveTextContent("Bengaluru · Hybrid · python, fastapi");
  expect(within(card("Job search")).getByRole("link", { name: /New search profile/ })).toHaveAttribute("href", "/profile/search/new");
  expect(within(card("Job search")).getByRole("link", { name: /Answer bank/ })).toHaveAttribute("href", "/profile/answers");
  // Resume: no /api/resume yet (404) shows a dash.
  expect(await within(card("Job search")).findByText("—")).toBeInTheDocument();
  expect(within(card("Job search")).getByRole("link", { name: /^Resume/ })).toHaveAttribute("href", "/profile/resume");

  const sites = card("Job sites");
  expect(within(sites).getByRole("link", { name: /Workday companies/ })).toHaveAttribute("href", "/profile/workday");
  expect(within(sites).getByRole("link", { name: /^Pacing/ })).toHaveAttribute("href", "/profile/pacing");
  expect(within(card("App")).getByRole("group", { name: "Theme" })).toBeInTheDocument();

  // Each site: active hours and cap, and the row opens Pacing.
  expect(within(sites).getByText("Naukri")).toBeInTheDocument();
  expect(await within(sites).findByText(/09:00–21:00/)).toBeInTheDocument();
  expect(within(sites).getByRole("link", { name: /Naukri.*12\/25 today/ })).toHaveAttribute("href", "/profile/pacing");
});

test("profile row opens the existing editor", async () => {
  mockFetch({ ...BASE, "/api/profiles": [{ id: 3, ...NEW_PROFILE }], "/api/profiles/3": { id: 3, ...NEW_PROFILE } });
  renderAt("/profile");
  await userEvent.click(await within(await screen.findByRole("region", { name: "Job search" })).findByRole("link", { name: /Backend/ }));
  expect(await screen.findByRole("heading", { name: "Edit profile" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /Back to Profile/ })).toHaveAttribute("href", "/profile");
});

test("no search profiles shows an empty line", async () => {
  mockFetch({ ...BASE, "/api/profiles": [] });
  renderAt("/profile");
  expect(await screen.findByText("No profiles yet.")).toBeInTheDocument();
});

test("resume card shows file name, size and date from /api/resume", async () => {
  mockFetch({ ...BASE, "/api/resume": { name: "resume.pdf", size_bytes: 245_760, modified_at: "2026-12-01T10:00:00Z" } });
  renderAt("/profile");
  const resume = await screen.findByRole("region", { name: "Job search" });
  expect(await within(resume).findByText(/resume\.pdf · 240 KB · updated 1 Dec 2026/)).toBeInTheDocument();
});

test("resume card shows a dash when the network fails", async () => {
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
    const path = String(input);
    if (path === "/api/resume") throw new TypeError("Failed to fetch");
    const body = path === "/api/me" ? { email: "a@b.c" } : path === "/api/home" ? HOME_FIXTURE : {};
    return new Response(JSON.stringify(body), { status: path === "/api/me" || path === "/api/home" ? 200 : 404 });
  }));
  renderAt("/profile");
  const resume = await screen.findByRole("region", { name: "Job search" });
  expect(await within(resume).findByText("—")).toBeInTheDocument();
});

// Ported from More.test.tsx: Connections and portal status moved here.

test("shows email, disabled rows, and re-login button only when unhealthy", async () => {
  const sick = { ...HOME_FIXTURE, worker: { paused: false, portals: [{ ...NAUKRI_PORTAL, health: "needs_login" }] } };
  const calls = mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": sick, "POST /api/portals/naukri/login-ok": 204 });
  renderAt("/profile");
  expect(await screen.findByText(/Signed in as a@b\.c/)).toBeInTheDocument();
  expect(await screen.findByText(/Needs attention ·/)).toBeInTheDocument();
  await userEvent.click(await screen.findByText("I've logged in again"));
  await waitFor(() => expect(calls).toContainEqual(["POST", "/api/portals/naukri/login-ok"]));
  await waitFor(() => expect(calls.filter((c) => c[1] === "/api/home").length).toBeGreaterThan(1));
});

test("a site error offers Try again, not a login, Workday too", async () => {
  const portals = [{ ...NAUKRI_PORTAL, health: "offline", last_error: "No internet, waiting" },
    { ...NAUKRI_PORTAL, portal: "workday", health: "error", last_error: "All Workday companies failed" }];
  mockFetch({ ...BASE, "/api/home": { ...HOME_FIXTURE, worker: { paused: false, portals } },
    "POST /api/portals/workday/retry": [202, { started: true, reason: "started" }] });
  renderAt("/profile");
  await userEvent.click(await screen.findByRole("button", { name: "Try Workday again" }));
  expect(screen.getByRole("button", { name: "Try Naukri again" })).toBeInTheDocument();
  expect(screen.getByText("No internet")).toBeInTheDocument();
  expect(screen.queryByText("I've logged in again")).toBeNull();
  expect(await screen.findByText("Trying again now")).toBeInTheDocument();
});

test("no re-login button when healthy", async () => {
  mockFetch(BASE);
  renderAt("/profile");
  await screen.findByText("Naukri");
  expect(screen.queryByText("I've logged in again")).toBeNull();
});

test("answer bank row navigates", async () => {
  mockFetch({ ...BASE, "/api/answers?q=": [] });
  renderAt("/profile");
  await userEvent.click(within(await screen.findByRole("region", { name: "Job search" })).getByRole("link", { name: /Answer bank/ }));
  expect(await screen.findByRole("heading", { level: 2, name: "Answer bank" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /Back to Profile/ })).toHaveAttribute("href", "/profile");
});

test("pacing link navigates", async () => {
  mockFetch({ ...BASE, "/api/settings/portals/naukri": PS_DEFAULT, "/api/settings/app": { daily_mail_cap: 15, tailor_enabled: false, paused: false } });
  renderAt("/profile");
  await userEvent.click(within(await screen.findByRole("region", { name: "Job sites" })).getByRole("link", { name: /^Pacing/ }));
  expect(await screen.findByRole("heading", { level: 2, name: "Pacing" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /Back to Profile/ })).toHaveAttribute("href", "/profile");
});

test("gmail connect button navigates", async () => {
  mockFetch({ ...BASE, "/api/connections": { google: true, gmail: { connected: false }, workday_tenants: [] } });
  const assign = vi.fn();
  vi.stubGlobal("location", { ...window.location, assign });
  renderAt("/profile");
  await userEvent.click(await screen.findByRole("button", { name: "Connect Gmail" }));
  expect(assign).toHaveBeenCalledWith("/auth/gmail/connect");
});

test("tenant shows account tick without secret", async () => {
  mockFetch({
    ...BASE,
    "/api/connections": {
      google: true,
      gmail: { connected: true },
      workday_tenants: [{ tenant: "db", has_password: true }, { tenant: "acme", has_password: false }],
    },
  });
  renderAt("/profile");
  expect(await screen.findByText("2 career sites · 1 with an account")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Connect Gmail" })).toBeNull();
  expect(screen.getByText(/^Connected/)).toBeInTheDocument();
});

test("workday companies row navigates", async () => {
  mockFetch({ ...BASE, "/api/connections": { google: true, gmail: { connected: true }, workday_tenants: [] }, "/api/workday/companies": [] });
  renderAt("/profile");
  await userEvent.click(within(await screen.findByRole("region", { name: "Job sites" })).getByRole("link", { name: /Workday companies/ }));
  expect(await screen.findByRole("heading", { level: 2, name: "Workday companies" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /Back to Profile/ })).toHaveAttribute("href", "/profile");
});

test("gmail row still offers connect when /api/connections fails", async () => {
  mockFetch({ ...BASE, "/api/connections": [500, { detail: "x" }] });
  renderAt("/profile");
  expect(await screen.findByText("Couldn't check Gmail")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Connect Gmail" })).toBeInTheDocument();
});

test("shows the app version", async () => {
  mockFetch(BASE);
  renderAt("/profile");
  expect(await screen.findByText(/JobiFy v/)).toBeInTheDocument();
});

const APIFY_SOURCES = [
  { portal: "linkedin", label: "LinkedIn", used_usd: 0.5, sub_budget_usd: 0.5, health: "ok", last_error: "", last_scan_at: null, next_scan_at: null },
  { portal: "careers", label: "Company careers", used_usd: 0.73, sub_budget_usd: 2, health: "ok", last_error: "", last_scan_at: null, next_scan_at: null },
  { portal: "linkedin_posts", label: "LinkedIn post", used_usd: 0, sub_budget_usd: 2, health: "ok", last_error: "", last_scan_at: null, next_scan_at: null },
];

test("Apify row: not connected shows a token field; saving shows usage and a row per source", async () => {
  let connected = false;
  const calls = mockFetch({
    ...BASE,
    get "/api/connections"() {
      return {
        google: true, gmail: { connected: true }, workday_tenants: [],
        apify: { connected, cap_usd: 4.5, used_usd: connected ? 1.23 : 0, sources: APIFY_SOURCES },
      };
    },
    "PUT /api/connections/apify": 204,
    "POST /api/portals/careers/scan": [202, { started: true, reason: "started" }],
  });
  renderAt("/profile");
  const conn = await screen.findByRole("region", { name: "Job sites" });
  expect(await within(conn).findByText("Not connected")).toBeInTheDocument();
  const field = within(conn).getByLabelText("Apify token");
  expect(field).toHaveAttribute("type", "password");
  expect(field).toHaveAttribute("autocomplete", "off");
  expect(within(conn).queryByRole("button", { name: "Scan now" })).toBeNull();

  await userEvent.type(field, "apify_api_secret");
  connected = true;
  await userEvent.click(within(conn).getByRole("button", { name: "Save token" }));
  expect(await within(conn).findByText("$1.23 of $4.50 this month")).toBeInTheDocument();
  expect(calls).toContainEqual(["PUT", "/api/connections/apify", { token: "apify_api_secret" }]);
  expect(within(conn).queryByLabelText("Apify token")).toBeNull();
  const replace = within(conn).getByLabelText("Replace Apify token");
  expect(replace).toHaveAttribute("type", "password");
  expect(within(conn).getByRole("button", { name: "Replace token" })).toBeInTheDocument();
  const scans = within(conn).getAllByRole("button", { name: "Scan now" });
  expect(scans).toHaveLength(3);
  expect(within(conn).getByText("Company careers")).toBeInTheDocument();
  await userEvent.click(scans[1]);
  await waitFor(() => expect(calls).toContainEqual(["POST", "/api/portals/careers/scan"]));
  expect(document.body.textContent).not.toContain("apify_api_secret");
});

test("an older backend without the apify block still renders the Job sites card", async () => {
  mockFetch({ ...BASE, "/api/connections": { google: true, gmail: { connected: true }, workday_tenants: [] } });
  renderAt("/profile");
  expect(await within(await screen.findByRole("region", { name: "Job sites" })).findByText("0 career sites · 0 with an account")).toBeInTheDocument();
});

test("Job sites leaves the Apify sources out of the apply sites", async () => {
  const src = { ...NAUKRI_PORTAL, portal: "linkedin" };
  mockFetch({ ...BASE, "/api/home": { ...HOME_FIXTURE, worker: { paused: false, portals: [NAUKRI_PORTAL, src] } },
    "/api/settings/portals/naukri": PS_DEFAULT });
  renderAt("/profile");
  const portals = await screen.findByRole("region", { name: "Job sites" });
  expect(await within(portals).findByText("Naukri")).toBeInTheDocument();
  expect(within(portals).queryByText("Linkedin")).toBeNull();
});

test("LinkedIn shows as an apply portal with its sign-in message and a login-ok button", async () => {
  const li = { ...NAUKRI_PORTAL, portal: "linkedin", health: "needs_login", applied_today: 2, daily_apply_cap: 10 };
  const home = { ...HOME_FIXTURE, worker: { paused: false, portals: [NAUKRI_PORTAL, li] } };
  const calls = mockFetch({
    ...BASE, "/api/home": home,
    "/api/settings/portals/naukri": PS_DEFAULT, "/api/settings/portals/linkedin": PS_DEFAULT,
    "POST /api/portals/linkedin/login-ok": 204,
  });
  renderAt("/profile");
  const portals = within(await screen.findByRole("region", { name: "Job sites" }));
  expect(await portals.findByText("LinkedIn")).toBeInTheDocument();
  expect(portals.getByText(/LinkedIn needs you to sign in or verify: tap Sign in · .*2\/10 today/)).toBeInTheDocument();
  await userEvent.click(portals.getByRole("button", { name: "I've logged in again" }));
  await waitFor(() => expect(calls).toContainEqual(["POST", "/api/portals/linkedin/login-ok"]));
});

test("Sign in opens the site's login page as a live view on the phone", async () => {
  const li = { ...NAUKRI_PORTAL, portal: "linkedin", health: "needs_login" };
  const calls = mockFetch({
    ...BASE, "/api/home": { ...HOME_FIXTURE, worker: { paused: false, portals: [li] } },
    "/api/settings/portals/linkedin": PS_DEFAULT,
    "POST /api/portals/linkedin/sign-in": [202, { id: -102 }],
  });
  vi.stubGlobal("WebSocket", class { onmessage = null; onclose = null; readyState = 0; close() {} send() {} });
  renderAt("/profile");
  const sites = within(await screen.findByRole("region", { name: "Job sites" }));
  await userEvent.click(await sites.findByRole("button", { name: "Sign in" }));
  await waitFor(() => expect(calls).toContainEqual(["POST", "/api/portals/linkedin/sign-in"]));
});

test("owner name loads, saves through the settings endpoint and refreshes the greeting", async () => {
  const calls = mockFetch({
    ...BASE,
    "/api/settings/app": { daily_mail_cap: 15, tailor_enabled: false, paused: false, owner_name: "Jane" },
    "PUT /api/settings/app": { daily_mail_cap: 15, tailor_enabled: false, paused: false, owner_name: "Adi" },
  });
  renderAt("/profile");
  const input = await screen.findByLabelText("Owner name");
  await waitFor(() => expect(input).toHaveValue("Jane"));
  expect(screen.getByRole("button", { name: "Save name" })).toBeDisabled();
  await userEvent.clear(input);
  await userEvent.type(input, " Adi ");
  await userEvent.click(screen.getByRole("button", { name: "Save name" }));
  await waitFor(() => expect(calls).toContainEqual(["PUT", "/api/settings/app", { daily_mail_cap: 15, tailor_enabled: false, owner_name: "Adi" }]));
  expect(await screen.findByText("Name saved")).toBeInTheDocument();
});

test("gmail without send permission shows reconnect", async () => {
  mockFetch({ ...BASE, "/api/connections": { google: true, gmail: { connected: true, can_send: false }, workday_tenants: [] } });
  renderAt("/profile");
  const conns = await screen.findByRole("region", { name: "Email & AI" });
  expect(await within(conns).findByText("Read only — reconnect to send")).toBeInTheDocument();
  expect(within(conns).getByRole("link", { name: "Reconnect" })).toHaveAttribute("href", "/auth/gmail/connect");
});

test("the recruiter emails switch PUTs mail_enabled", async () => {
  const calls = mockFetch({
    ...BASE,
    "/api/connections": { google: true, gmail: { connected: true, can_send: true }, workday_tenants: [] },
    "/api/settings/app": { daily_mail_cap: 15, tailor_enabled: false, paused: false, mail_enabled: false, followup_days: 4, followup_template: "Hi again" },
    "PUT /api/settings/app": { daily_mail_cap: 15, tailor_enabled: false, paused: false, mail_enabled: true },
  });
  renderAt("/profile");
  const sw = await screen.findByRole("switch", { name: "Recruiter emails" });
  await waitFor(() => expect(sw).toBeEnabled());
  await userEvent.click(sw);
  await waitFor(() => expect(calls.find(([m, p]) => m === "PUT" && p === "/api/settings/app")?.[2]).toMatchObject({ mail_enabled: true, daily_mail_cap: 15 }));
  expect(screen.getByText("4 days")).toBeInTheDocument();
});

const LOCAL_ON = { google: true, gmail: { connected: true }, workday_tenants: [],
  ai: { provider: null, model: null, connected: false, local: { use: true, model: null } } };
const SETUP = { ollama: true, missing: ["hf.co/a/writer:Q4", "hf.co/a/embed:latest"], size: "about 3.6 GB",
  install_hint: "winget install Ollama.Ollama", pull: { running: false, label: null, completed: 0, total: 0, done: [], error: null } };

test("Local AI names the PC and downloads the missing models with one tap", async () => {
  localStorage.removeItem("jobapp-machine");
  const calls = mockFetch({
    ...BASE,
    "/api/health": { ok: true, version: "1.15.0", machine: "PC" },
    "/api/connections": LOCAL_ON,
    "/api/connections/ai/local/models": { models: [] },
    "/api/connections/ai/local/setup": SETUP,
    "POST /api/connections/ai/local/pull": [202, { ...SETUP, pull: { ...SETUP.pull, running: true, label: "writing model", completed: 42, total: 100 } }],
  });
  renderAt("/profile");
  expect(await screen.findByRole("button", { name: "Local (this PC)" })).toBeInTheDocument();
  expect(await screen.findByText(/Local AI needs two models on this PC \(about 3\.6 GB\)/)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Download models" }));
  await waitFor(() => expect(calls).toContainEqual(["POST", "/api/connections/ai/local/pull"]));
  expect(await screen.findByText("Downloading the writing model… 42%")).toBeInTheDocument();
  localStorage.removeItem("jobapp-machine");
});

test("Local AI without Ollama shows how to install it", async () => {
  mockFetch({ ...BASE, "/api/connections": LOCAL_ON, "/api/connections/ai/local/models": [503, { detail: "x" }],
    "/api/connections/ai/local/setup": { ...SETUP, ollama: false, install_hint: "Download Ollama from ollama.com/download and open it" } });
  renderAt("/profile");
  expect(await screen.findByText(/isn't running on this Mac/)).toBeInTheDocument();
  expect(screen.getByText("Download Ollama from ollama.com/download and open it")).toBeInTheDocument();
});
