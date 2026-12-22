import { act, cleanup, createEvent, fireEvent, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import type { ApplicationDetail } from "../api/types";
import { CARD_92, HOME_FIXTURE } from "../test/fixtures";
import { mockFetch, renderAt } from "../test/setup";

class FakeSocket {
  static all: FakeSocket[] = [];
  static OPEN = 1;
  readyState = 1;
  sent: unknown[] = [];
  onmessage: ((e: { data: string }) => void) | null = null;
  onclose: (() => void) | null = null;
  url: string;
  constructor(url: string) {
    this.url = url;
    FakeSocket.all.push(this);
  }
  send(s: string) { this.sent.push(JSON.parse(s)); }
  close() { this.readyState = 3; }
  push(m: unknown) { act(() => this.onmessage?.({ data: JSON.stringify(m) })); }
  drop() { this.readyState = 3; act(() => this.onclose?.()); }
}
const sock = () => FakeSocket.all[FakeSocket.all.length - 1];
const base = { "/api/me": { email: "a@b.c" } };

beforeEach(() => {
  FakeSocket.all = [];
  vi.stubGlobal("WebSocket", FakeSocket);
});
afterEach(() => vi.useRealTimers());

async function open(extra: Record<string, unknown> = {}) {
  const calls = mockFetch({ ...base, ...extra });
  renderAt("/takeover/7");
  await waitFor(() => expect(FakeSocket.all.length).toBe(1));
  return calls;
}
const frame = () => sock().push({ type: "frame", data: "AAAA", w: 1000, h: 500 });
const live = () => { sock().push({ type: "state", state: "live" }); frame(); };

/** The frame <img> with a fixed rect: 1000x500 page drawn at 100x50 from (0,0). */
function frameImg() {
  const el = screen.getByAltText("Live view of the browser tab");
  el.getBoundingClientRect = () => ({ left: 0, top: 0, width: 100, height: 50, right: 100, bottom: 50, x: 0, y: 0, toJSON() {} });
  return el;
}
const ptr = (el: Element, type: string, x: number, y: number, id = 1) => {
  const ev = createEvent[type as "pointerDown"](el, { pointerId: id } as never);
  Object.defineProperty(ev, "clientX", { value: x });
  Object.defineProperty(ev, "clientY", { value: y });
  Object.defineProperty(ev, "pointerId", { value: id });
  fireEvent(el, ev);
};

describe("Take over screen", () => {
  test("connects to the same-origin stream and shows the waiting state with Cancel", async () => {
    const calls = await open({ "POST /api/takeover/7/cancel": 204 });
    expect(sock().url).toBe(`ws://${window.location.host}/api/takeover/7/stream`);
    sock().push({ type: "state", state: "waiting" });
    expect(await screen.findByText("Waiting for the current application to finish")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(calls).toContainEqual(["POST", "/api/takeover/7/cancel"]));
  });

  test("a tap becomes page coordinates", async () => {
    await open();
    live();
    const img = await screen.findByAltText("Live view of the browser tab");
    frameImg();
    ptr(img, "pointerDown", 50, 25);
    ptr(img, "pointerUp", 50, 25);
    expect(sock().sent).toEqual([{ type: "tap", x: 500, y: 250 }]);
  });

  test("a drag is not a tap", async () => {
    await open();
    live();
    const img = await screen.findByAltText("Live view of the browser tab");
    frameImg();
    ptr(img, "pointerDown", 50, 25);
    ptr(img, "pointerMove", 50, 60);
    ptr(img, "pointerUp", 50, 60);
    expect(sock().sent).toEqual([]);
  });

  test("text goes as text and special keys as keys", async () => {
    await open();
    live();
    const input = await screen.findByLabelText("Type into the page");
    fireEvent.change(input, { target: { value: "hi" } });
    fireEvent.keyDown(input, { key: "Enter" });
    fireEvent.keyDown(input, { key: "Backspace" });
    fireEvent.keyDown(input, { key: "a" });
    expect(sock().sent).toEqual([
      { type: "text", text: "hi" },
      { type: "key", key: "Enter" },
      { type: "key", key: "Backspace" },
    ]);
  });

  test("wheel scrolls the page at the pointer", async () => {
    await open();
    live();
    const img = await screen.findByAltText("Live view of the browser tab");
    frameImg();
    fireEvent.wheel(img, { clientX: 10, clientY: 10, deltaY: 40 });
    expect(sock().sent).toEqual([{ type: "wheel", x: 100, y: 100, dy: 40 }]);
  });

  test("I'm done and Cancel call the endpoints; the ended message shows the new status", async () => {
    const calls = await open({ "POST /api/takeover/7/done": 204 });
    live();
    await userEvent.click(await screen.findByRole("button", { name: "I'm done" }));
    await waitFor(() => expect(calls).toContainEqual(["POST", "/api/takeover/7/done"]));
    sock().push({ type: "state", state: "ended", reason: "done", status: "applied" });
    expect(await screen.findByText(/Finished/)).toBeInTheDocument();
    expect(screen.getByText("Status: applied")).toBeInTheDocument();
  });

  describe("company site", () => {
    const siteLive = () => { sock().push({ type: "state", state: "live", site: true }); frame(); };

    test("an off-site page shows its host and Allow, which sends allow", async () => {
      await open();
      siteLive();
      sock().push({ type: "state", state: "offhost", host: "sso.other.org", site: true, can_allow: true });
      expect(await screen.findByText("This page left the company site (sso.other.org)")).toBeInTheDocument();
      await userEvent.click(screen.getByRole("button", { name: "Allow" }));
      expect(sock().sent).toEqual([{ type: "allow", host: "sso.other.org" }]);
    });

    test("a portal session's off-host page has no Allow", async () => {
      await open();
      live();
      sock().push({ type: "state", state: "offhost", host: "evil.example" });
      expect(await screen.findByText(/Finish on the laptop or Cancel/)).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Allow" })).toBeNull();
    });

    test("a notice message shows as a toast", async () => {
      await open();
      siteLive();
      sock().push({ type: "notice", text: "Resume attached" });
      expect(await screen.findByText("Resume attached")).toBeInTheDocument();
    });

    test("I submitted it asks first and calls done only on Yes", async () => {
      const calls = await open({ "POST /api/takeover/7/done": 204 });
      siteLive();
      await userEvent.click(await screen.findByRole("button", { name: "I submitted it" }));
      expect(await screen.findByText("Mark this job as applied?")).toBeInTheDocument();
      await userEvent.click(screen.getByRole("button", { name: "Not yet" }));
      expect(calls).not.toContainEqual(["POST", "/api/takeover/7/done"]);
      await userEvent.click(screen.getByRole("button", { name: "I submitted it" }));
      await userEvent.click(await screen.findByRole("button", { name: "Yes, mark applied" }));
      await waitFor(() => expect(calls).toContainEqual(["POST", "/api/takeover/7/done"]));
    });
  });

  test("Cancel while live calls cancel", async () => {
    const calls = await open({ "POST /api/takeover/7/cancel": 204 });
    live();
    await userEvent.click(await screen.findByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(calls).toContainEqual(["POST", "/api/takeover/7/cancel"]));
  });

  test("the idle warning shows and input dismisses it", async () => {
    await open();
    live();
    sock().push({ type: "state", state: "warning" });
    expect(await screen.findByRole("alert")).toHaveTextContent("2 minutes");
    fireEvent.keyDown(screen.getByLabelText("Type into the page"), { key: "Tab" });
    await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
  });

  test("off-allowlist host blanks the view and drops input", async () => {
    await open();
    live();
    sock().push({ type: "state", state: "offhost", host: "example.org" });
    expect(await screen.findByText("This step is on example.org. Finish on the laptop or Cancel.")).toBeInTheDocument();
    fireEvent.keyDown(screen.getByLabelText("Type into the page"), { key: "Enter" });
    expect(sock().sent).toEqual([]);
  });

  test("a dropped socket shows Reconnect with Retry, which opens a new socket", async () => {
    await open();
    live();
    sock().drop();
    await userEvent.click(await screen.findByRole("button", { name: "Retry" }));
    await waitFor(() => expect(FakeSocket.all.length).toBe(2));
  });

  test("nothing typed or framed is logged or stored", async () => {
    const spies = [vi.spyOn(console, "log"), vi.spyOn(console, "error"), vi.spyOn(console, "warn"), vi.spyOn(Storage.prototype, "setItem")];
    await open();
    live();
    fireEvent.change(await screen.findByLabelText("Type into the page"), { target: { value: "secret" } });
    spies.forEach((s) => expect(s).not.toHaveBeenCalled());
    spies.forEach((s) => s.mockRestore());
  });
});

describe("Take over button", () => {
  const detail = (over: Partial<ApplicationDetail>): ApplicationDetail => ({
    ...CARD_92, id: 5, events: [], description: "d", ...over,
  });
  const show = async (d: ApplicationDetail, extra: Record<string, unknown> = {}) => {
    cleanup();
    const calls = mockFetch({ ...base, "/api/home": HOME_FIXTURE, [`/api/applications/${d.id}`]: d, ...extra });
    renderAt(`/job/${d.id}`);
    await screen.findByRole("heading", { name: d.job.title });
    return calls;
  };

  test("shown only when can_takeover is true", async () => {
    await show(detail({ status: "needs_answer", can_takeover: true }));
    expect(screen.getByRole("button", { name: "Take over" })).toBeInTheDocument();
    await show(detail({ status: "needs_answer", can_takeover: false }));
    expect(screen.queryByRole("button", { name: "Take over" })).toBeNull();
    await show(detail({ status: "needs_answer" }));
    expect(screen.queryByRole("button", { name: "Take over" })).toBeNull();
  });

  test("also on an eligible failed application", async () => {
    await show(detail({ status: "failed", last_error: "boom", can_takeover: true }));
    expect(screen.getByRole("button", { name: "Take over" })).toBeInTheDocument();
  });

  test("tapping it posts and opens the live view", async () => {
    const calls = await show(detail({ status: "needs_answer", can_takeover: true }), { "POST /api/applications/5/takeover": [202, { status: "takeover_queued" }] });
    await userEvent.click(screen.getByRole("button", { name: "Take over" }));
    await waitFor(() => expect(calls).toContainEqual(["POST", "/api/applications/5/takeover"]));
    await waitFor(() => expect(FakeSocket.all.length).toBe(1));
    expect(sock().url).toMatch(/\/api\/takeover\/5\/stream$/);
  });

  test("a 409 shows the reason and stays", async () => {
    await show(detail({ status: "needs_answer", can_takeover: true }), { "POST /api/applications/5/takeover": [409, { detail: "Another take-over is live" }] });
    await userEvent.click(screen.getByRole("button", { name: "Take over" }));
    expect(await screen.findByText("Another take-over is live")).toBeInTheDocument();
    expect(FakeSocket.all.length).toBe(0);
  });
});

describe("Sign in from the phone", () => {
  test("a sign-in session says so, offers I'm signed in, and ends back on Profile", async () => {
    const calls = mockFetch({ ...base, "POST /api/takeover/-102/done": 204 });
    renderAt("/takeover/-102");
    await waitFor(() => expect(FakeSocket.all.length).toBe(1));
    expect(sock().url).toBe(`ws://${window.location.host}/api/takeover/-102/stream`);
    sock().push({ type: "state", state: "waiting" });
    expect(await screen.findByText("Opening the sign-in page…")).toBeInTheDocument();
    live();
    await userEvent.click(await screen.findByRole("button", { name: "I'm signed in" }));
    await waitFor(() => expect(calls).toContainEqual(["POST", "/api/takeover/-102/done"]));
    sock().push({ type: "state", state: "ended", reason: "done", status: "signed_in" });
    expect(await screen.findByText(/Signed in\. Waiting jobs on this site carry on now/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to Profile" })).toHaveAttribute("href", "/profile");
  });

  test("Open Mac screen keeps the sign-in open and hands over to the phone's screen-sharing app", async () => {
    const { leave } = await import("./Takeover");
    const go = vi.spyOn(leave, "to").mockImplementation(() => {});
    const realMedia = window.matchMedia;
    const stub = (q: string) => ({ matches: q === "(pointer: coarse)", media: q, addEventListener() {}, removeEventListener() {},
      addListener() {}, removeListener() {} }) as unknown as MediaQueryList;
    window.matchMedia = realMedia ? ((q: string) => (q === "(pointer: coarse)" ? stub(q) : realMedia(q))) : stub;
    const calls = mockFetch({ ...base, "POST /api/takeover/-102/mac-screen": 204 });
    renderAt("/takeover/-102");
    await waitFor(() => expect(FakeSocket.all.length).toBe(1));
    live();
    await userEvent.click(await screen.findByRole("button", { name: "Open Mac screen" }));
    await waitFor(() => expect(calls).toContainEqual(["POST", "/api/takeover/-102/mac-screen"]));
    expect(go).toHaveBeenCalledWith(`vnc://${window.location.hostname}`);
    go.mockRestore();
    window.matchMedia = realMedia;
  });

  test("on the Mac itself it brings the real Chrome window forward and stays on this page", async () => {
    const { leave } = await import("./Takeover");
    const go = vi.spyOn(leave, "to").mockImplementation(() => {});
    const calls = mockFetch({ ...base, "POST /api/takeover/-101/mac-screen": 204 });
    renderAt("/takeover/-101");
    await waitFor(() => expect(FakeSocket.all.length).toBe(1));
    live();
    await userEvent.click(await screen.findByRole("button", { name: "Use the real Chrome window" }));
    await waitFor(() => expect(calls).toContainEqual(["POST", "/api/takeover/-101/mac-screen"]));
    expect(await screen.findByText(/open in the app's Chrome window on this Mac/)).toBeInTheDocument();
    expect(go).not.toHaveBeenCalled();
    go.mockRestore();
  });

  test("a job's take over has no Open Mac screen", async () => {
    mockFetch({ ...base });
    renderAt("/takeover/7");
    await waitFor(() => expect(FakeSocket.all.length).toBe(1));
    live();
    await screen.findByRole("button", { name: "I'm done" });
    expect(screen.queryByRole("button", { name: "Open Mac screen" })).not.toBeInTheDocument();
  });
});

describe("A job outside the live view", () => {
  const SITE = { type: "state", state: "live", site: true, url: "https://jobs.example.com/1" };

  test("Open in Chrome window: the live view gives way to I submitted it and Cancel", async () => {
    const calls = await open({ "POST /api/takeover/7/mac-screen": 204, "POST /api/takeover/7/done": 204 });
    sock().push(SITE);
    frame();
    expect(screen.queryByRole("link", { name: /phone's browser/ })).toBeNull(); // on a computer
    await userEvent.click(await screen.findByRole("button", { name: "Open in Chrome window" }));
    await waitFor(() => expect(calls).toContainEqual(["POST", "/api/takeover/7/mac-screen"]));
    sock().push({ ...SITE, where: "window" });
    expect(await screen.findByText(/page is open in Chrome on the Mac/)).toBeInTheDocument();
    expect(screen.queryByAltText("Live view of the browser tab")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "I submitted it" }));
    await userEvent.click(await screen.findByRole("button", { name: "Yes, mark applied" }));
    await waitFor(() => expect(calls).toContainEqual(["POST", "/api/takeover/7/done"]));
  });

  test("a closed page asks whether it was submitted", async () => {
    await open();
    sock().push({ ...SITE, where: "window", closed: true });
    expect(await screen.findByText("The page was closed")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "I submitted it" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Cancel" })).toBeEnabled();
  });

  test("on a phone the company page also opens in its own browser, and the take over waits", async () => {
    const before = window.matchMedia;
    window.matchMedia = ((q: string) => ({ matches: q.includes("coarse"), addEventListener() {}, removeEventListener() {} })) as never;
    try {
      const calls = await open({ "POST /api/takeover/7/own-browser": 204 });
      sock().push(SITE);
      const link = await screen.findByRole("link", { name: "Open in this phone's browser" });
      expect(link).toHaveAttribute("href", "https://jobs.example.com/1");
      fireEvent.click(link);
      await waitFor(() => expect(calls).toContainEqual(["POST", "/api/takeover/7/own-browser"]));
      sock().push({ ...SITE, where: "phone" });
      expect(await screen.findByText("Finish it in this phone's browser")).toBeInTheDocument();
    } finally {
      window.matchMedia = before;
    }
  });

  test("Home and the job lead back to an open take over", async () => {
    mockFetch({ ...base, "/api/home": { ...HOME_FIXTURE, takeover: { id: 7, title: "Data Engineer", company: "Acme" } } });
    renderAt("/");
    expect(await screen.findByRole("link", { name: /Take over is open/ })).toHaveAttribute("href", "/takeover/7");
    cleanup();
    mockFetch({ ...base, "/api/applications/7": { ...CARD_92, id: 7, status: "takeover", events: [], description: "" } });
    renderAt("/job/7");
    expect(await screen.findByRole("link", { name: "Continue Take over" })).toHaveAttribute("href", "/takeover/7");
  });
});
