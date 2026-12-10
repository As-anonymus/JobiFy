import { cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";
import { fromLocalInput, toLocalInput } from "./api/format";
import type { ApplicationDetail } from "./api/types";
import { CARD_92, HOME_FIXTURE } from "./test/fixtures";
import { mockFetch, renderAt } from "./test/setup";

const BASE = { "/api/me": { email: "a@b.c" }, "/api/home": HOME_FIXTURE, "/api/resume": { name: "R.pdf", size_bytes: 1, modified_at: "2026-01-01T00:00:00Z" } };
const INTERVIEW: ApplicationDetail = { ...CARD_92, id: 7, status: "interview", events: [], interview_at: "2026-12-20T09:30:00Z", interview_note: "Round 2" };

afterEach(() => {
  vi.unstubAllGlobals();
  Object.defineProperty(navigator, "standalone", { value: undefined, configurable: true });
});

test("local time round-trips through UTC", () => {
  const iso = fromLocalInput("2026-12-20T15:00");
  expect(iso).toBe(new Date(2026, 11, 20, 15, 0).toISOString());
  expect(toLocalInput(iso)).toBe("2026-12-20T15:00");
  expect(fromLocalInput("")).toBeNull();
});

test("the Interview row shows only in the Interview status, and Save sends the PUT in UTC", async () => {
  const calls = mockFetch({ ...BASE, "/api/applications/7": INTERVIEW, "PUT /api/applications/7/interview": INTERVIEW });
  renderAt("/job/7");
  const region = await screen.findByRole("region", { name: "Interview" });
  const when = within(region).getByLabelText("Date and time") as HTMLInputElement;
  expect(when.value).toBe(toLocalInput("2026-12-20T09:30:00Z"));
  const save = within(region).getByRole("button", { name: "Save interview" });
  expect(save).toBeDisabled();
  await userEvent.clear(within(region).getByLabelText("Note"));
  await userEvent.type(within(region).getByLabelText("Note"), "Final");
  await userEvent.click(save);
  await waitFor(() => expect(calls.find(([m]) => m === "PUT")).toBeTruthy());
  expect(calls.find(([m]) => m === "PUT")![2]).toEqual({ interview_at: "2026-12-20T09:30:00.000Z", note: "Final" });

  cleanup();
  mockFetch({ ...BASE, "/api/applications/8": { ...INTERVIEW, id: 8, status: "applied" } });
  renderAt("/job/8");
  await screen.findByRole("heading", { name: INTERVIEW.job.title });
  expect(screen.queryByRole("region", { name: "Interview" })).toBeNull();
});

test("Home lists Upcoming interviews and hides the section when there are none", async () => {
  localStorage.removeItem("home.upcoming");
  const up = { app_id: 7, company: "Acme", title: "Backend Engineer", interview_at: "2026-12-20T09:30:00Z", note: "Round 2" };
  mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": { ...HOME_FIXTURE, upcoming: [up] } });
  renderAt("/");
  const sec = await screen.findByRole("region", { name: "Upcoming" });
  expect(within(sec).getByRole("link", { name: /Acme/ })).toHaveAttribute("href", "/job/7");
  expect(within(sec).getByText("Round 2")).toBeInTheDocument();

  cleanup();
  mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": { ...HOME_FIXTURE, upcoming: [] } });
  renderAt("/");
  await screen.findByRole("region", { name: "Live activity" });
  expect(screen.queryByRole("region", { name: "Upcoming" })).toBeNull();
});

function mockPush(existing: unknown = null) {
  const sub = { endpoint: "https://push.example/1", toJSON: () => ({ endpoint: "https://push.example/1", keys: { p256dh: "P", auth: "A" } }), unsubscribe: vi.fn(async () => true) };
  const pushManager = { getSubscription: vi.fn(async () => existing), subscribe: vi.fn(async () => sub) };
  Object.defineProperty(navigator, "serviceWorker", { value: { ready: Promise.resolve({ pushManager }) }, configurable: true });
  vi.stubGlobal("PushManager", class {});
  vi.stubGlobal("Notification", { requestPermission: vi.fn(async () => "granted") });
  return { pushManager, sub };
}

test("Enable asks permission, subscribes with the server key and posts the subscription", async () => {
  const { pushManager } = mockPush();
  const calls = mockFetch({ ...BASE, "/api/profiles": [], "/api/push/key": { key: "AQID" }, "POST /api/push/subscribe": 204 });
  renderAt("/profile");
  await userEvent.click(await screen.findByRole("button", { name: "Enable" }));
  await waitFor(() => expect(pushManager.subscribe).toHaveBeenCalled());
  const arg = pushManager.subscribe.mock.calls[0] as unknown as [{ userVisibleOnly: boolean; applicationServerKey: Uint8Array }];
  expect(arg[0].userVisibleOnly).toBe(true);
  expect(Array.from(arg[0].applicationServerKey)).toEqual([1, 2, 3]);
  await waitFor(() => expect(calls.find(([m, p]) => m === "POST" && p === "/api/push/subscribe")).toBeTruthy());
  expect(calls.find(([m, p]) => m === "POST" && p === "/api/push/subscribe")![2]).toEqual({ endpoint: "https://push.example/1", keys: { p256dh: "P", auth: "A" } });
});

test("a subscribed device offers Send test and Disable", async () => {
  const { sub } = mockPush({ endpoint: "https://push.example/1", unsubscribe: vi.fn(async () => true) });
  void sub;
  const calls = mockFetch({
    ...BASE,
    "/api/profiles": [],
    "/api/push/status?endpoint=https%3A%2F%2Fpush.example%2F1": { subscribed: true },
    "POST /api/push/test": { sent: 1 },
  });
  renderAt("/profile");
  await userEvent.click(await screen.findByRole("button", { name: "Send test" }));
  await waitFor(() => expect(calls.some(([m, p]) => m === "POST" && p === "/api/push/test")).toBe(true));
  expect(screen.getByRole("button", { name: "Disable" })).toBeInTheDocument();
});

test("outside the home-screen app on iOS a hint replaces the Enable button", async () => {
  mockPush();
  Object.defineProperty(navigator, "standalone", { value: false, configurable: true });
  mockFetch({ ...BASE, "/api/profiles": [] });
  renderAt("/profile");
  expect(await screen.findByText(/add the app to your Home Screen/i)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Enable" })).toBeNull();
});
