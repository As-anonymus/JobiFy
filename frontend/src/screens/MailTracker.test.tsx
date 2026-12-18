import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";
import type { Mail, MailList } from "../api/types";
import { mockFetch, renderAt } from "../test/setup";

const MAIL: Mail = {
  id: 1, application_id: 9, company: "Acme", role: "Backend Dev", to_addr: "recruiter@example.com", state: "sent",
  sent_at: "2026-12-11T10:00:00Z", followup_due_at: "2026-12-15T10:00:00Z", followup_sent_at: null, followup_state: "due",
  replied_at: null, reply_snippet: null, error: "", gmail_url: null,
};
const COUNTS = { waiting: 3, followed_up: 2, replied: 1, problem: 0, queued: 0 };
const list = (items: Mail[], counts = COUNTS): MailList => ({ items, counts });
const ME = { "/api/me": { email: "o@example.com" } };
const SETTINGS = { daily_mail_cap: 15, tailor_enabled: false, paused: false, mail_enabled: true };

test("shows segment counts and switches segments", async () => {
  mockFetch({
    ...ME, "/api/settings/app": SETTINGS,
    "/api/mail?state=waiting": list([MAIL]),
    "/api/mail?state=replied": list([{ ...MAIL, id: 2, company: "Zed", state: "replied", reply_snippet: "Let's talk" }]),
  });
  renderAt("/tracker/mail");
  expect(await screen.findByText("Acme")).toBeInTheDocument();
  expect(screen.getByText("Backend Dev")).toBeInTheDocument();
  expect(screen.getByText(/Sent 11 Dec · follow-up 15 Dec/)).toBeInTheDocument();
  const waiting = screen.getByRole("button", { name: /Waiting/ });
  expect(waiting).toHaveTextContent("3");
  expect(screen.getByRole("button", { name: /Followed up/ })).toHaveTextContent("2");
  await userEvent.click(screen.getByRole("button", { name: /Replied/ }));
  expect(await screen.findByText("Zed")).toBeInTheDocument();
});

test("shows the off banner when recruiter emails are off", async () => {
  mockFetch({ ...ME, "/api/settings/app": { ...SETTINGS, mail_enabled: false }, "/api/mail?state=waiting": list([]) });
  renderAt("/tracker/mail");
  expect(await screen.findByText(/Recruiter emails are off — turn on in Profile → Email & AI/)).toBeInTheDocument();
});

test("shows the queued line", async () => {
  mockFetch({ ...ME, "/api/settings/app": SETTINGS, "/api/mail?state=waiting": list([], { ...COUNTS, queued: 2 }) });
  renderAt("/tracker/mail");
  expect(await screen.findByText("2 waiting to send (weekdays 9–7)")).toBeInTheDocument();
});

test("a replied card shows the snippet and a Gmail link", async () => {
  mockFetch({
    ...ME, "/api/settings/app": SETTINGS,
    "/api/mail?state=replied": list([{ ...MAIL, state: "replied", reply_snippet: "Can we talk Monday?", gmail_url: "https://mail.google.com/mail/u/0/#all/t1" }]),
  });
  renderAt("/tracker/mail?state=replied");
  expect(await screen.findByText("Can we talk Monday?")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Open in Gmail" })).toHaveAttribute("href", "https://mail.google.com/mail/u/0/#all/t1");
  expect(within(screen.getByRole("article")).getByRole("link", { name: /Acme/ })).toHaveAttribute("href", "/tracker/9");
});
