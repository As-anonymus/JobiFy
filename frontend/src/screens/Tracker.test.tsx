import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";
import type { ApplicationCard } from "../api/types";
import { CARD_92, DETAIL_APPLIED, HOME_FIXTURE, TRACKER_LIST } from "../test/fixtures";
import { mockFetch, renderAt, type Call } from "../test/setup";

const ME = { "/api/me": { email: "o@example.com" } };
const EMPTY = { items: [], counts: TRACKER_LIST.counts };
const LIST = "/api/applications?filter=all&q=";

afterEach(() => {
  vi.useRealTimers();
});

const item = (id: number, status: string, company: string): ApplicationCard => ({
  ...CARD_92,
  id,
  status,
  chips: [status],
  job: { ...CARD_92.job, company, title: `${company} role` },
});
const list = (...items: ApplicationCard[]) => ({ items, counts: { all: items.length, replied: 0, interview: 0, failed: 0 } });

/** A swipe left by `dx` px on the element (the browser's click after a mouse drag included). */
function swipe(el: HTMLElement, dx: number) {
  fireEvent.pointerDown(el, { pointerId: 1, clientX: 200, clientY: 20, button: 0 });
  fireEvent.pointerMove(el, { pointerId: 1, clientX: 200 - dx / 2, clientY: 22 });
  fireEvent.pointerMove(el, { pointerId: 1, clientX: 200 - dx, clientY: 22 });
  fireEvent.pointerUp(el, { pointerId: 1, clientX: 200 - dx, clientY: 22 });
  fireEvent.click(el);
}

const group = (name: string) => screen.getByRole("region", { name: new RegExp(`^${name} \\d+$`) });
const sheetButtons = () => within(screen.getByRole("dialog")).getAllByRole("button").map((b) => b.textContent);

// ---- ported list behaviour ----

test("lists cards with chips, applied date, last activity and filter counts", async () => {
  mockFetch({ ...ME, [LIST]: TRACKER_LIST });
  renderAt("/tracker");
  const zeta = (await screen.findByText("Zeta")).closest(".tr-card") as HTMLElement;
  expect(within(zeta).getByText("Senior Python Engineer")).toBeInTheDocument();
  expect(within(zeta).getByText("Mail sent")).toBeInTheDocument(); // chip from chips_for
  expect(within(zeta).getByText("Applied 4 Dec")).toBeInTheDocument();
  // The time sits on the right of the row ("4m"); the event it belongs to is read out with it.
  expect(zeta.querySelector(".tr-when")).toHaveTextContent(/^Mail sent · \d+[mhd]$/);
  // No events from an older backend: the last update stands in.
  const kite = screen.getByText("Kite Labs").closest(".tr-card") as HTMLElement;
  expect(kite.querySelector(".tr-when")).toHaveTextContent(/^Updated · \d+[mhd]$/);
  expect(screen.getByRole("button", { name: "Interview 1" })).toBeInTheDocument();
});

test("reply and viewed indicators show as chips", async () => {
  mockFetch({ ...ME, [LIST]: list({ ...item(7, "applied", "Zeta"), chips: ["applied", "viewed", "replied"] }) });
  renderAt("/tracker");
  const zeta = (await screen.findByText("Zeta")).closest(".tr-card") as HTMLElement;
  expect(within(zeta).getByText("Viewed")).toBeInTheDocument();
  expect(within(zeta).getByText("Replied ✉")).toBeInTheDocument();
});

test("filter chip refetches with filter param", async () => {
  const calls = mockFetch({ ...ME, [LIST]: TRACKER_LIST, "/api/applications?filter=interview&q=": EMPTY });
  renderAt("/tracker");
  await userEvent.click(await screen.findByRole("button", { name: /^Interview/ }));
  await waitFor(() => expect(calls).toContainEqual(["GET", "/api/applications?filter=interview&q="]));
  expect(await screen.findByText("No applications found.")).toBeInTheDocument();
});

test("search is debounced and URL-encoded", async () => {
  const calls = mockFetch({ ...ME, [LIST]: TRACKER_LIST, "/api/applications?filter=all&q=a%20b": EMPTY });
  renderAt("/tracker");
  await screen.findByText("Zeta");
  await userEvent.type(screen.getByLabelText("Search company or role"), "a b");
  expect(calls).not.toContainEqual(["GET", "/api/applications?filter=all&q=a"]);
  await waitFor(() => expect(calls).toContainEqual(["GET", "/api/applications?filter=all&q=a%20b"]));
  expect(calls.filter(([, p]) => p.includes("q=a"))).toHaveLength(1);
});

test("tapping a card opens the detail", async () => {
  mockFetch({ ...ME, [LIST]: TRACKER_LIST, "/api/applications/7": DETAIL_APPLIED });
  renderAt("/tracker");
  await userEvent.click(await screen.findByText("Senior Python Engineer"));
  expect(await screen.findByText("Timeline")).toBeInTheDocument();
});

// ---- groups ----

test("groups with counts", async () => {
  mockFetch({
    ...ME,
    [LIST]: list(
      item(1, "applied", "A1"),
      item(2, "queued", "Q1"),
      item(3, "interview", "I1"),
      item(4, "applied", "A2"),
      item(5, "rejected", "R1"),
      item(6, "failed", "F1"),
      item(9, "needs_answer", "N1"),
    ),
  });
  renderAt("/tracker");
  await screen.findByText("A1");
  const headings = screen.getAllByRole("heading", { level: 3 }).map((h) => h.textContent);
  expect(headings).toEqual(["Failed 1", "In progress 2", "Applied 2", "Interviewing 1", "Offer 0", "Rejected 1"]);
  expect(within(group("In progress")).getAllByText(/^[QN]1$/)).toHaveLength(2);
  expect(within(group("Failed")).getByText("F1")).toBeInTheDocument();
  expect(within(group("Applied")).getByText("A2")).toBeInTheDocument();
  expect(within(group("Interviewing")).getByText("I1")).toBeInTheDocument();
  expect(within(group("Rejected")).getByText("R1")).toBeInTheDocument();
});

test("queued jobs are split into applying now, up next (in site order), on hold and trying again", async () => {
  const q = (id: number, company: string, queue: ApplicationCard["queue"]) => ({ ...item(id, "queued", company), queue });
  mockFetch({
    ...ME,
    [LIST]: list(
      { ...item(1, "applying", "Now Co"), queue: { state: "applying", site: "Naukri" } },
      q(2, "Second Co", { state: "next", site: "Naukri", position: 2 }),
      q(3, "First Co", { state: "next", site: "Naukri", position: 1, at: null }),
      q(4, "Held Co", { state: "hold", site: "LinkedIn", note: "Stopped after 3 failures in a row. Tap Resume on Home" }),
      q(5, "Retry Co", { state: "retry", site: "Naukri", at: null }),
    ),
  });
  renderAt("/tracker");
  await screen.findByText("Now Co");
  const headings = screen.getAllByRole("heading", { level: 3 }).map((h) => h.textContent);
  expect(headings.slice(0, 4)).toEqual(["Applying now 1", "Up next 2", "On hold 1", "Trying again soon 1"]);
  const next = within(group("Up next")).getAllByText(/ Co$/).map((e) => e.textContent);
  expect(next).toEqual(["First Co", "Second Co"]);
  expect(within(group("Up next")).getByText("Next on Naukri · starting now")).toBeInTheDocument();
  expect(within(group("Up next")).getByText("#2 in line on Naukri")).toBeInTheDocument();
  expect(within(group("On hold")).getByText(/LinkedIn on hold: Stopped after 3 failures in a row/)).toBeInTheDocument();
  expect(within(group("Applying now")).getByText("Applying now on Naukri")).toBeInTheDocument();
});

test("the In progress group is left out when empty", async () => {
  mockFetch({ ...ME, [LIST]: TRACKER_LIST });
  renderAt("/tracker");
  await screen.findByText("Zeta");
  expect(screen.queryByRole("region", { name: /In progress/ })).not.toBeInTheDocument();
  expect(within(group("Applied")).getByText("Zeta")).toBeInTheDocument();
  expect(within(group("Interviewing")).getByText("Kite Labs")).toBeInTheDocument();
});

test("query status filters", async () => {
  mockFetch({ ...ME, [LIST]: list(item(1, "applied", "A1"), item(2, "queued", "Q1"), item(3, "interview", "I1")) });
  renderAt("/tracker?status=interview");
  expect(await screen.findByText("I1")).toBeInTheDocument();
  expect(screen.getAllByRole("heading", { level: 3 }).map((h) => h.textContent)).toEqual(["Interviewing 1"]);
  expect(screen.queryByText("A1")).not.toBeInTheDocument();
  expect(screen.queryByText("Q1")).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Show all" }));
  expect(await screen.findByText("A1")).toBeInTheDocument();
  expect(screen.getByText("Q1")).toBeInTheDocument();
});

test("an unknown query status shows every group", async () => {
  mockFetch({ ...ME, [LIST]: list(item(1, "applied", "A1"), item(3, "interview", "I1")) });
  renderAt("/tracker?status=bogus");
  expect(await screen.findByText("A1")).toBeInTheDocument();
  expect(screen.getByText("I1")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Show all" })).not.toBeInTheDocument();
});

// ---- swipe, long-press and the status sheet ----

test("swipe opens sheet without navigating; options per status", async () => {
  mockFetch({
    ...ME,
    [LIST]: list(item(1, "applied", "A1"), item(2, "interview", "I1"), item(3, "offer", "O1"), item(4, "rejected", "R1"), item(5, "queued", "Q1")),
    "/api/applications/1": DETAIL_APPLIED,
  });
  renderAt("/tracker");
  const cases: [string, string[]][] = [
    ["A1", ["Interview", "Rejected", "Offer"]],
    ["I1", ["Offer", "Rejected"]],
    ["O1", ["Back to applied"]],
    ["R1", ["Back to applied"]],
  ];
  for (const [company, options] of cases) {
    swipe(await screen.findByText(company), 80);
    expect(screen.getByRole("dialog", { name: "Change status" })).toBeInTheDocument();
    expect(sheetButtons()).toEqual(options);
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  }
  // Still on the Tracker: no swipe navigated.
  expect(screen.getByRole("heading", { name: "Applied 1" })).toBeInTheDocument();
  expect(screen.queryByText("Timeline")).not.toBeInTheDocument();
  // A short swipe opens nothing and does not navigate either.
  swipe(screen.getByText("A1"), 40);
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Applied 1" })).toBeInTheDocument();
  // In-progress cards have no status actions.
  swipe(screen.getByText("Q1"), 80);
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  // A plain tap after a swipe navigates as normal.
  await userEvent.click(screen.getByText("A1"));
  expect(await screen.findByText("Timeline")).toBeInTheDocument();
});

test("long-press opens the sheet at 500ms and does not navigate", async () => {
  mockFetch({ ...ME, [LIST]: list(item(1, "applied", "A1")) });
  renderAt("/tracker");
  const card = await screen.findByText("A1");
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
  fireEvent.pointerDown(card, { pointerId: 1, clientX: 100, clientY: 20, button: 0 });
  act(() => vi.advanceTimersByTime(499));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  act(() => vi.advanceTimersByTime(1));
  expect(screen.getByRole("dialog", { name: "Change status" })).toBeInTheDocument();
  fireEvent.pointerUp(card, { pointerId: 1, clientX: 100, clientY: 20 });
  fireEvent.click(card);
  vi.useRealTimers();
  await userEvent.keyboard("{Escape}");
  expect(screen.getByRole("heading", { name: "Applied 1" })).toBeInTheDocument();
});

test("a press that moves is not a long-press", async () => {
  mockFetch({ ...ME, [LIST]: list(item(1, "applied", "A1")) });
  renderAt("/tracker");
  const card = await screen.findByText("A1");
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
  fireEvent.pointerDown(card, { pointerId: 1, clientX: 100, clientY: 20, button: 0 });
  fireEvent.pointerMove(card, { pointerId: 1, clientX: 100, clientY: 60 }); // a scroll
  act(() => vi.advanceTimersByTime(600));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

test("the status button opens the sheet too", async () => {
  mockFetch({ ...ME, [LIST]: list(item(1, "applied", "A1"), item(5, "queued", "Q1")) });
  renderAt("/tracker");
  await userEvent.click(await screen.findByRole("button", { name: "Change status: A1" }));
  expect(sheetButtons()).toEqual(["Interview", "Rejected", "Offer"]);
  expect(screen.queryByRole("button", { name: "Change status: Q1" })).not.toBeInTheDocument();
});

// ---- status change and Undo (a server that keeps state) ----

function server(opts: { failFrom?: string } = {}) {
  const status: Record<number, string> = { 7: "applied" };
  let calls: Call[] = [];
  const routes = {
    ...ME,
    "/api/home": HOME_FIXTURE,
    get [LIST]() {
      return list(item(7, status[7], "Zeta"));
    },
    get ["POST /api/applications/7/status"]() {
      const next = (calls[calls.length - 1][2] as { status: string }).status;
      if (opts.failFrom && status[7] === opts.failFrom) return [409, { detail: `Cannot change from ${status[7]}` }];
      status[7] = next;
      return item(7, next, "Zeta");
    },
  };
  calls = mockFetch(routes);
  return calls;
}

test("status change shows Undo and undo restores", async () => {
  const calls = server();
  renderAt("/tracker");
  swipe(await screen.findByText("Zeta"), 80);
  await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Interview" }));
  await waitFor(() => expect(calls).toContainEqual(["POST", "/api/applications/7/status", { status: "interview" }]));
  const toast = await screen.findByRole("status");
  expect(toast).toHaveTextContent("Moved to Interviewing");
  expect(await within(group("Interviewing")).findByText("Zeta")).toBeInTheDocument();
  await userEvent.click(within(toast).getByRole("button", { name: "Undo" }));
  await waitFor(() => expect(calls).toContainEqual(["POST", "/api/applications/7/status", { status: "applied" }]));
  expect(await within(group("Applied")).findByText("Zeta")).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Interviewing 0" })).toBeInTheDocument();
});

test("undo failure shows a toast and keeps state", async () => {
  const calls = server({ failFrom: "offer" });
  renderAt("/tracker");
  swipe(await screen.findByText("Zeta"), 80);
  await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Offer" }));
  expect(await within(group("Offer")).findByText("Zeta")).toBeInTheDocument();
  await userEvent.click(within(await screen.findByRole("status")).getByRole("button", { name: "Undo" }));
  expect(await screen.findByText("Can't undo")).toBeInTheDocument();
  expect(calls.filter(([m]) => m === "POST")).toHaveLength(2);
  expect(within(group("Offer")).getByText("Zeta")).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Applied 0" })).toBeInTheDocument();
});

test("a failed status change shows the error and offers no Undo", async () => {
  mockFetch({ ...ME, [LIST]: list(item(7, "applied", "Zeta")), "POST /api/applications/7/status": [409, { detail: "Cannot change from queued" }] });
  renderAt("/tracker");
  swipe(await screen.findByText("Zeta"), 80);
  await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Rejected" }));
  const toast = await screen.findByRole("status");
  expect(toast).toHaveTextContent("Cannot change from queued");
  expect(within(toast).queryByRole("button", { name: "Undo" })).not.toBeInTheDocument();
});

// ---- the detail route (/tracker/:id renders Job details) ----

test("detail shows labelled timeline newest first and sets interview status", async () => {
  const detail = {
    ...DETAIL_APPLIED,
    events: [
      { kind: "applied", source: "manual", detail: "", at: "2026-12-04T08:00:00Z" },
      { kind: "status_set", source: "owner", detail: "interview", at: "2026-12-04T09:00:00Z" },
    ],
  };
  const calls = mockFetch({
    ...ME,
    "/api/applications/7": detail,
    "POST /api/applications/7/status": { ...detail, status: "interview" },
    "/api/home": HOME_FIXTURE,
  });
  renderAt("/tracker/7");
  await userEvent.click(await screen.findByText("Set status"));
  const rows = screen.getByText("Timeline").nextElementSibling!.children;
  expect(rows[0]).toHaveTextContent("Status set · owner — interview");
  expect(rows[1]).toHaveTextContent("Applied · manual");
  await userEvent.click(within(screen.getByRole("menu")).getByText("Interview"));
  await waitFor(() => expect(calls).toContainEqual(["POST", "/api/applications/7/status", { status: "interview" }]));
});

test("set status is hidden for non-trackable statuses", async () => {
  mockFetch({ ...ME, "/api/applications/7": { ...DETAIL_APPLIED, status: "ready" } });
  renderAt("/tracker/7");
  await screen.findByText("Timeline");
  expect(screen.queryByText("Set status")).not.toBeInTheDocument();
});

test("a failed status change on the detail shows a toast", async () => {
  mockFetch({ ...ME, "/api/applications/7": DETAIL_APPLIED, "POST /api/applications/7/status": [409, { detail: "Cannot set" }] });
  renderAt("/tracker/7");
  await userEvent.click(await screen.findByText("Set status"));
  await userEvent.click(within(screen.getByRole("menu")).getByText("Offer"));
  expect(await screen.findByRole("status")).toHaveTextContent("Cannot set");
});

test("unknown id shows not found with a link back", async () => {
  mockFetch({ ...ME });
  renderAt("/tracker/99");
  expect(await screen.findByText("Application not found")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /Back to Tracker/ })).toHaveAttribute("href", "/tracker");
});

test("filter and search survive opening a job and Back", async () => {
  const interview = list({ ...item(8, "interview", "Kite Labs") });
  const calls = mockFetch({
    ...ME,
    [LIST]: TRACKER_LIST,
    "/api/applications?filter=interview&q=": interview,
    "/api/applications?filter=interview&q=kite": interview,
    "/api/applications/8": { ...DETAIL_APPLIED, id: 8, status: "interview", job: { ...DETAIL_APPLIED.job, company: "Kite Labs", title: "Kite Labs role" } },
    "/api/home": HOME_FIXTURE,
  });
  renderAt("/tracker");
  await screen.findByText("Zeta");
  await userEvent.click(screen.getByRole("button", { name: /^Interview/ }));
  await userEvent.type(screen.getByLabelText("Search company or role"), "kite");
  await waitFor(() => expect(calls).toContainEqual(["GET", "/api/applications?filter=interview&q=kite"]));
  await userEvent.click(await screen.findByText("Kite Labs role"));
  expect(await screen.findByText("Timeline")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("link", { name: /Back to Tracker/ }));
  expect(await screen.findByLabelText("Search company or role")).toHaveValue("kite");
  expect(screen.getByRole("button", { name: /^Interview/ })).toHaveAttribute("aria-pressed", "true");
  expect(screen.queryByText("Zeta")).toBeNull();
});

// ---- Kanban board (900px and wider) ----

function wide() {
  vi.stubGlobal("matchMedia", (q: string) => ({ matches: q.includes("900px"), addEventListener() {}, removeEventListener() {} }));
}
const dt = () => ({ dataTransfer: { setData() {}, effectAllowed: "" } });
const col = (name: string) => screen.getByRole("region", { name: new RegExp(`^${name} \\d+$`) });
const card7 = () => screen.getByText("Zeta").closest(".kb-card") as HTMLElement;

afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
});

test("the board shows a column per group, with the toggle defaulting to Board", async () => {
  wide();
  server();
  renderAt("/tracker");
  await screen.findByText("Zeta");
  expect(screen.getByRole("button", { name: "Board" })).toHaveAttribute("aria-pressed", "true");
  expect(within(col("Applied")).getByText("Zeta")).toBeInTheDocument();
  for (const n of ["Interviewing", "Offer", "Rejected"]) expect(col(n)).toBeInTheDocument();
});

test("the List/Board choice is remembered", async () => {
  wide();
  server();
  const first = renderAt("/tracker");
  await screen.findByText("Zeta");
  await userEvent.click(screen.getByRole("button", { name: "List" }));
  expect(localStorage.getItem("tracker-view")).toBe("list");
  expect(document.querySelector(".kb")).toBeNull();
  first.unmount();
  renderAt("/tracker");
  await screen.findByText("Zeta");
  expect(screen.getByRole("button", { name: "List" })).toHaveAttribute("aria-pressed", "true");
  expect(document.querySelector(".kb")).toBeNull();
  expect(group("Applied")).toBeInTheDocument();
});

test("dragging to a NEXT column moves the card, shows Undo, and Undo restores it", async () => {
  wide();
  const calls = server();
  renderAt("/tracker");
  await screen.findByText("Zeta");
  fireEvent.dragStart(card7(), dt());
  expect(col("Rejected")).not.toHaveClass("dim");
  fireEvent.dragOver(col("Interviewing"), dt());
  fireEvent.drop(col("Interviewing"), dt());
  await waitFor(() => expect(calls).toContainEqual(["POST", "/api/applications/7/status", { status: "interview" }]));
  expect(await screen.findByText("Moved to Interviewing")).toBeInTheDocument();
  expect(await within(col("Interviewing")).findByText("Zeta")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Undo" }));
  await waitFor(() => expect(calls).toContainEqual(["POST", "/api/applications/7/status", { status: "applied" }]));
  expect(await within(col("Applied")).findByText("Zeta")).toBeInTheDocument();
});

test("a drop on a column NEXT does not allow is refused and the card stays", async () => {
  wide();
  const calls = server();
  renderAt("/tracker");
  await screen.findByText("Zeta");
  fireEvent.dragStart(card7(), dt());
  // Applied -> Back to applied is not a move; the column is dimmed while dragging.
  expect(col("Applied")).toHaveClass("dim");
  const ok = fireEvent.dragOver(col("Applied"), dt());
  expect(ok).toBe(true); // not default-prevented: the browser shows a no-drop cursor
  fireEvent.drop(col("Applied"), dt());
  expect(calls.filter(([m]) => m === "POST")).toHaveLength(0);
  expect(within(col("Applied")).getByText("Zeta")).toBeInTheDocument();
});

test("a board card has a status button that opens the same sheet, with Undo", async () => {
  wide();
  const calls = server();
  renderAt("/tracker");
  await screen.findByText("Zeta");
  await userEvent.click(screen.getByRole("button", { name: "Change status: Zeta" }));
  expect(sheetButtons()).toEqual(["Interview", "Rejected", "Offer"]);
  await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Offer" }));
  await waitFor(() => expect(calls).toContainEqual(["POST", "/api/applications/7/status", { status: "offer" }]));
  expect(await within(col("Offer")).findByText("Zeta")).toBeInTheDocument();
  await userEvent.click(await screen.findByRole("button", { name: "Undo" }));
  await waitFor(() => expect(calls).toContainEqual(["POST", "/api/applications/7/status", { status: "applied" }]));
  expect(await within(col("Applied")).findByText("Zeta")).toBeInTheDocument();
});

test("a board card shows chips, the applied date and the last event like the list card", async () => {
  wide();
  mockFetch({ ...ME, [LIST]: TRACKER_LIST });
  renderAt("/tracker");
  const zeta = (await screen.findByText("Zeta")).closest(".kb-card") as HTMLElement;
  expect(within(zeta).getByText("Mail sent")).toBeInTheDocument();
  expect(within(zeta).getByText("Applied 4 Dec")).toBeInTheDocument();
  expect(zeta.querySelector(".tr-when")).toHaveTextContent(/^Mail sent · \d+[mhd]$/);
});

test("an Offer card dropped on Interviewing or Rejected is refused with no request", async () => {
  wide();
  const offer = { ...item(7, "offer", "Zeta") };
  const calls = mockFetch({ ...ME, [LIST]: list(offer) });
  renderAt("/tracker");
  const card = (await screen.findByText("Zeta")).closest(".kb-card") as HTMLElement;
  fireEvent.dragStart(card, dt());
  expect(col("Interviewing")).toHaveClass("dim");
  expect(col("Applied")).not.toHaveClass("dim"); // Offer may go back to applied
  for (const n of ["Interviewing", "Rejected"]) {
    expect(fireEvent.dragOver(col(n), dt())).toBe(true); // not default-prevented
    fireEvent.drop(col(n), dt());
  }
  expect(calls.filter(([m]) => m === "POST")).toHaveLength(0);
  expect(within(col("Offer")).getByText("Zeta")).toBeInTheDocument();
});

test("a move the server refuses leaves the card put and shows the error", async () => {
  wide();
  mockFetch({ ...ME, [LIST]: list(item(7, "applied", "Zeta")), "POST /api/applications/7/status": [409, { detail: "Cannot change from applied" }] });
  renderAt("/tracker");
  const card = (await screen.findByText("Zeta")).closest(".kb-card") as HTMLElement;
  fireEvent.dragStart(card, dt());
  fireEvent.drop(col("Interviewing"), dt());
  expect(await screen.findByText("Cannot change from applied")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Undo" })).not.toBeInTheDocument();
  expect(within(col("Applied")).getByText("Zeta")).toBeInTheDocument();
});

test("the drop highlight clears when a drag is cancelled", async () => {
  wide();
  mockFetch({ ...ME, [LIST]: list(item(7, "applied", "Zeta")) });
  renderAt("/tracker");
  const card = (await screen.findByText("Zeta")).closest(".kb-card") as HTMLElement;
  fireEvent.dragStart(card, dt());
  fireEvent.dragOver(col("Interviewing"), dt());
  expect(col("Interviewing")).toHaveClass("over");
  fireEvent.dragEnd(card);
  fireEvent.dragStart(card, dt());
  expect(col("Interviewing")).not.toHaveClass("over");
});

test("header has a Mail pill with the waiting + followed-up count", async () => {
  mockFetch({
    ...ME, [LIST]: TRACKER_LIST,
    "/api/mail": { items: [], counts: { waiting: 3, followed_up: 2, replied: 1, problem: 0, queued: 0 } },
  });
  renderAt("/tracker");
  const pill = await screen.findByRole("link", { name: "Mail 5" });
  expect(pill).toHaveAttribute("href", "/tracker/mail");
});
