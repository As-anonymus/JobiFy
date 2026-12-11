import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";
import { mockFetch, renderAt } from "../test/setup";
import { openChat } from "./ChatWidget";

const ME = { "/api/me": { email: "o@example.com" } };
const SECTIONS = {
  sections: [
    { id: "review", title: "Review", body: "Review is where new matches wait for you." },
    { id: "tracker", title: "Tracker", body: "The Tracker lists applied jobs." },
    { id: "pacing", title: "Pacing", body: "Daily caps and active hours." },
  ],
};
const HOME = { worker: { paused: false, portals: [] }, today: {}, needs_you: [], pipeline: {}, upcoming: [] };
const BASE = { ...ME, "/api/help": SECTIONS, "/api/home": HOME, "/api/review": { ready: [], needs_answer: [], skipped: [] } };
const asks = (calls: unknown[][]) => calls.filter(([m, u]) => m === "POST" && u === "/api/help/ask");

async function openBubble(path = "/review") {
  renderAt(path);
  await userEvent.click(await screen.findByRole("button", { name: "Ask a question" }));
  return screen.findByRole("dialog", { name: "Ask about the app" });
}

test("the bubble opens a chat; an answer shows with its source sections", async () => {
  const calls = mockFetch({ ...BASE, "POST /api/help/ask": { answer: "New matches wait in Review.", sources: ["review"] } });
  const chat = await openBubble();
  await userEvent.type(within(chat).getByRole("textbox", { name: "Your question" }), "Where are new jobs?{Enter}");
  expect(within(chat).getByText("Where are new jobs?")).toBeInTheDocument();
  expect(await within(chat).findByText("New matches wait in Review.")).toBeInTheDocument();
  expect(asks(calls)[0][2]).toEqual({ question: "Where are new jobs?" });
  const src = within(within(chat).getByLabelText("Sources")).getByRole("link", { name: "Review" });
  expect(src).toHaveAttribute("href", "/help?topic=review");
});

test("a suggestion sends straight away", async () => {
  const calls = mockFetch({ ...BASE, "POST /api/help/ask": { answer: "ok", sources: [] } });
  const chat = await openBubble();
  await userEvent.click(within(chat).getByRole("button", { name: "How do follow-up emails work?" }));
  await within(chat).findByText("ok");
  expect(asks(calls)[0][2]).toEqual({ question: "How do follow-up emails work?" });
});

test("shows typing dots and blocks Send while waiting", async () => {
  mockFetch(BASE);
  const inner = globalThis.fetch;
  let release: () => void = () => {};
  const gate = new Promise<void>((r) => { release = r; });
  vi.stubGlobal("fetch", async (input: RequestInfo | URL, init?: RequestInit) => {
    if (init?.method === "POST") {
      await gate;
      return new Response(JSON.stringify({ answer: "done", sources: [] }), { status: 200 });
    }
    return inner(input, init);
  });
  const chat = await openBubble();
  await userEvent.type(within(chat).getByRole("textbox", { name: "Your question" }), "q{Enter}");
  expect(await within(chat).findByLabelText("Thinking")).toBeInTheDocument();
  await userEvent.type(within(chat).getByRole("textbox", { name: "Your question" }), "again");
  expect(within(chat).getByRole("button", { name: "Send" })).toBeDisabled();
  release();
  await within(chat).findByText("done");
});

test("no AI key: suggests matching help sections", async () => {
  mockFetch({ ...BASE, "POST /api/help/ask": [409, { detail: "Connect an AI provider" }] });
  const chat = await openBubble();
  await userEvent.type(within(chat).getByRole("textbox", { name: "Your question" }), "how does the tracker work{Enter}");
  expect(await within(chat).findByText(/Ask needs an AI key/)).toBeInTheDocument();
  const links = within(within(chat).getByLabelText("Sources")).getAllByRole("link");
  expect(links.map((l) => l.textContent)).toEqual(["Tracker"]);
});

test("an error shows as an alert bubble", async () => {
  mockFetch({ ...BASE, "POST /api/help/ask": [502, { detail: "AI took too long" }] });
  const chat = await openBubble();
  await userEvent.type(within(chat).getByRole("textbox", { name: "Your question" }), "Why?{Enter}");
  expect(await within(chat).findByRole("alert")).toHaveTextContent("AI took too long");
});

test("close button and Escape close the chat; the conversation stays", async () => {
  mockFetch({ ...BASE, "POST /api/help/ask": { answer: "kept", sources: [] } });
  const chat = await openBubble();
  await userEvent.type(within(chat).getByRole("textbox", { name: "Your question" }), "q{Enter}");
  await within(chat).findByText("kept");
  await userEvent.click(within(chat).getByRole("button", { name: "Close" }));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Ask a question" }));
  expect(await screen.findByText("kept")).toBeInTheDocument();
  await userEvent.keyboard("{Escape}");
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

test("openChat(id) asks about that job; the chip can be removed", async () => {
  const calls = mockFetch({ ...BASE, "/api/applications/7": { id: 7, job: { company: "Acme", title: "Data Scientist" } }, "POST /api/help/ask": { answer: "a", sources: [] } });
  renderAt("/review");
  await screen.findByRole("button", { name: "Ask a question" });
  act(() => openChat(7));
  const chat = await screen.findByRole("dialog", { name: "Ask about the app" });
  expect(await within(chat).findByText("About: Acme – Data Scientist")).toBeInTheDocument();
  await userEvent.type(within(chat).getByRole("textbox", { name: "Your question" }), "Why?{Enter}");
  await within(chat).findByText("a");
  expect(asks(calls)[0][2]).toEqual({ question: "Why?", app_id: 7 });
  await userEvent.click(within(chat).getByRole("button", { name: "Remove job" }));
  expect(within(chat).queryByText(/About:/)).not.toBeInTheDocument();
  await userEvent.type(within(chat).getByRole("textbox", { name: "Your question" }), "And?{Enter}");
  await waitFor(() => expect(asks(calls)).toHaveLength(2));
  expect(asks(calls)[1][2]).toEqual({ question: "And?" });
});

test("no bubble on the Take over screen", async () => {
  mockFetch(BASE);
  renderAt("/takeover/7");
  await waitFor(() => expect(document.querySelector(".shell")).not.toBeNull());
  expect(screen.queryByRole("button", { name: "Ask a question" })).not.toBeInTheDocument();
});

test("the bubble can be dragged; it snaps to the nearer side, remembers it, and a drag doesn't open the chat", async () => {
  localStorage.removeItem("chat-bubble-pos");
  mockFetch(BASE);
  renderAt("/review");
  const fab = await screen.findByRole("button", { name: "Ask a question" });
  fireEvent.pointerDown(fab, { button: 0, clientX: 900, clientY: 600, pointerId: 1 });
  fireEvent.pointerMove(fab, { clientX: 700, clientY: 300, pointerId: 1 });
  expect(fab).toHaveClass("dragging");
  fireEvent.pointerUp(fab, { clientX: 700, clientY: 300, pointerId: 1 });
  fireEvent.click(fab);
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  // Started at the rect's (0,0) in jsdom, moved by (-200,-300) → clamped, then snapped to the left edge.
  expect(fab.style.left).toBe("12px");
  expect(JSON.parse(localStorage.getItem("chat-bubble-pos")!)).toEqual({ x: 12, y: 12 });
  // A small wobble is still a tap.
  fireEvent.pointerDown(fab, { button: 0, clientX: 100, clientY: 100, pointerId: 1 });
  fireEvent.pointerMove(fab, { clientX: 102, clientY: 101, pointerId: 1 });
  fireEvent.pointerUp(fab, { clientX: 102, clientY: 101, pointerId: 1 });
  fireEvent.click(fab);
  expect(await screen.findByRole("dialog", { name: "Ask about the app" })).toBeInTheDocument();
  localStorage.removeItem("chat-bubble-pos");
});
