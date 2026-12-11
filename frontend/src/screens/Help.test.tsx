import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";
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
  expect(screen.getByText("No help matches — try asking in the chat")).toBeInTheDocument();
});

test("the Have a question card opens the chat", async () => {
  mockFetch(BASE);
  renderAt("/help");
  await screen.findByRole("button", { name: "Review" });
  await userEvent.click(screen.getByRole("button", { name: /Have a question/ }));
  expect(await screen.findByRole("dialog", { name: "Ask about the app" })).toBeInTheDocument();
});
