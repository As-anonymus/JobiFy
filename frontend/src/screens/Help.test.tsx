import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";
import { mockFetch, renderAt } from "../test/setup";

const ME = { "/api/me": { email: "o@example.com" } };
const SECTIONS = {
  sections: [
    { id: "review", title: "Review", body: "Review is where new matches wait for you." },
    { id: "tracker", title: "Tracker", body: "The Tracker lists applied jobs.\n\nSwipe to change a status." },
    { id: "pacing", title: "Pacing", body: "Daily caps and active hours." },
  ],
};
const BASE = { ...ME, "/api/help": SECTIONS };

test("search filters sections by title and body, case-insensitively", async () => {
  mockFetch(BASE);
  renderAt("/help");
  await screen.findByRole("button", { name: "Review" });
  await userEvent.type(screen.getByRole("searchbox", { name: "Search help" }), "ACTIVE hours");
  expect(screen.getByRole("button", { name: "Pacing" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Review" })).not.toBeInTheDocument();
});

test("sections collapse and expand on tap", async () => {
  mockFetch(BASE);
  renderAt("/help");
  const head = await screen.findByRole("button", { name: "Tracker" });
  expect(head).toHaveAttribute("aria-expanded", "false");
  expect(screen.queryByText(/lists applied jobs/)).not.toBeInTheDocument();
  await userEvent.click(head);
  expect(head).toHaveAttribute("aria-expanded", "true");
  expect(screen.getByText(/lists applied jobs/)).toBeInTheDocument();
  await userEvent.click(head);
  expect(screen.queryByText(/lists applied jobs/)).not.toBeInTheDocument();
});

test("?topic opens that section", async () => {
  mockFetch(BASE);
  renderAt("/help?topic=pacing");
  const head = await screen.findByRole("button", { name: "Pacing" });
  await waitFor(() => expect(head).toHaveAttribute("aria-expanded", "true"));
  expect(screen.getByRole("button", { name: "Review" })).toHaveAttribute("aria-expanded", "false");
});

test("no matches shows the hint", async () => {
  mockFetch(BASE);
  renderAt("/help");
  await screen.findByRole("button", { name: "Review" });
  await userEvent.type(screen.getByRole("searchbox", { name: "Search help" }), "zzzz");
  expect(screen.getByText("No help matches — try Ask")).toBeInTheDocument();
});

test("Ask shows the answer and links to its source sections", async () => {
  const calls = mockFetch({ ...BASE, "POST /api/help/ask": { answer: "New matches wait in Review.", sources: ["review"] } });
  renderAt("/help");
  await screen.findByRole("button", { name: "Review" });
  await userEvent.type(screen.getByPlaceholderText("Ask how something works…"), "Where are new jobs?");
  await userEvent.click(screen.getByRole("button", { name: "Ask" }));
  expect(await screen.findByText("New matches wait in Review.")).toBeInTheDocument();
  expect(calls.find(([m, u]) => m === "POST" && u === "/api/help/ask")![2]).toEqual({ question: "Where are new jobs?" });
  await userEvent.click(within(screen.getByLabelText("Answer")).getByRole("link", { name: "Review" }));
  await waitFor(() => expect(screen.getByRole("button", { name: "Review" })).toHaveAttribute("aria-expanded", "true"));
});

test("the button reads Asking… while waiting", async () => {
  mockFetch(BASE);
  const inner = globalThis.fetch;
  let release: () => void = () => {};
  const gate = new Promise<void>((r) => { release = r; });
  vi.stubGlobal("fetch", async (input: RequestInfo | URL, init?: RequestInit) => {
    if (init?.method === "POST") {
      await gate;
      return new Response(JSON.stringify({ answer: "ok", sources: [] }), { status: 200 });
    }
    return inner(input, init);
  });
  renderAt("/help");
  await screen.findByRole("button", { name: "Review" });
  await userEvent.type(screen.getByPlaceholderText("Ask how something works…"), "q");
  await userEvent.click(screen.getByRole("button", { name: "Ask" }));
  expect(await screen.findByRole("button", { name: "Asking…" })).toBeDisabled();
  release();
  await screen.findByText("ok");
});

test("409 falls back to search with the question in the box", async () => {
  mockFetch({ ...BASE, "POST /api/help/ask": [409, { detail: "Connect an AI provider in Profile › Connections" }] });
  renderAt("/help");
  await screen.findByRole("button", { name: "Review" });
  await userEvent.type(screen.getByPlaceholderText("Ask how something works…"), "Tracker");
  await userEvent.click(screen.getByRole("button", { name: "Ask" }));
  expect(await screen.findByText("Ask needs an AI key (Profile → Connections). Showing matching help instead.")).toBeInTheDocument();
  expect(screen.getByRole("searchbox", { name: "Search help" })).toHaveValue("Tracker");
  expect(screen.queryByRole("button", { name: "Pacing" })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Tracker" })).toBeInTheDocument();
});

test("an error keeps the question and shows the message", async () => {
  mockFetch({ ...BASE, "POST /api/help/ask": [502, { detail: "AI took too long" }] });
  renderAt("/help");
  await screen.findByRole("button", { name: "Review" });
  const box = screen.getByPlaceholderText("Ask how something works…");
  await userEvent.type(box, "Why?");
  await userEvent.click(screen.getByRole("button", { name: "Ask" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("AI took too long");
  expect(box).toHaveValue("Why?");
});

test("?app shows a removable chip and sends app_id", async () => {
  const card = { id: 7, job: { company: "Acme", title: "Data Scientist" } };
  const calls = mockFetch({ ...BASE, "/api/applications/7": card, "POST /api/help/ask": { answer: "It failed.", sources: [] } });
  renderAt("/help?app=7");
  expect(await screen.findByText("About: Acme – Data Scientist")).toBeInTheDocument();
  await userEvent.type(screen.getByPlaceholderText("Ask how something works…"), "Why?");
  await userEvent.click(screen.getByRole("button", { name: "Ask" }));
  await screen.findByText("It failed.");
  expect(calls.find(([m, u]) => m === "POST" && u === "/api/help/ask")![2]).toEqual({ question: "Why?", app_id: 7 });
  await userEvent.click(screen.getByRole("button", { name: "Remove job" }));
  expect(screen.queryByText(/About:/)).not.toBeInTheDocument();
});

test("entry points: Profile row, and the ? button in the Review header", async () => {
  mockFetch({ ...BASE, "/api/review": { ready: [], needs_answer: [], skipped: [] }, "/api/home": { worker: { paused: false, portals: [] }, today: {}, needs_you: [], pipeline: {}, upcoming: [] } });
  renderAt("/review");
  expect(await screen.findByRole("link", { name: "Help" })).toHaveAttribute("href", "/help");
});
