import { render, screen } from "@testing-library/react";
import { expect, test } from "vitest";
import { JobCard } from "./JobCard";
import { CARD_92 } from "../test/fixtures";

test("job card shows Naukri → Workday label", () => {
  render(<JobCard card={{ ...CARD_92, portal_label: "Naukri → Workday" }} />);
  expect(screen.getByText("Naukri → Workday")).toBeInTheDocument();
});

test("job card falls back to the portal chip when portal_label is empty", () => {
  render(<JobCard card={{ ...CARD_92, portal_label: "" }} />);
  expect(screen.getByText("Naukri")).toBeInTheDocument();
});

test("shows Invite chip", () => {
  const invite = { kind: "direct" as const, source: "pro", form_url: null, message: "", reply_to: null };
  render(<JobCard card={{ ...CARD_92, invite }} />);
  expect(screen.getByText("Invite")).toBeInTheDocument();
});

test("no Invite chip without an invite", () => {
  render(<JobCard card={CARD_92} />);
  expect(screen.queryByText("Invite")).toBeNull();
});

const INBOX = "https://www.naukri.com/mnjuser/inbox";
const INVITE = { kind: "direct" as const, source: "pro", form_url: null, message: "", reply_to: null };

test("invite job without an external url renders the title as plain text", () => {
  const card = { ...CARD_92, invite: INVITE, job: { ...CARD_92.job, url: INBOX, external_url: null } };
  render(<JobCard card={card} />);
  expect(screen.getByText(card.job.title)).toBeInTheDocument();
  expect(screen.queryByRole("link")).toBeNull();
});

test("search job marked by an invite keeps its real job link", () => {
  render(<JobCard card={{ ...CARD_92, invite: INVITE }} />);
  expect(screen.getByRole("link", { name: new RegExp(CARD_92.job.title) })).toHaveAttribute("href", CARD_92.job.url);
});

test("non-invite job title still links to the job", () => {
  render(<JobCard card={CARD_92} />);
  expect(screen.getByRole("link", { name: new RegExp(CARD_92.job.title) })).toHaveAttribute("href", CARD_92.job.url);
});

test("shows where a recommended job came from", () => {
  render(<JobCard card={{ ...CARD_92, found_via: "reco_handpicked", found_label: "Handpicked" }} />);
  expect(screen.getByText("Handpicked")).toBeInTheDocument();
});

test("shows Search for search jobs and no source chip for invites", () => {
  const { unmount } = render(<JobCard card={{ ...CARD_92, found_via: "search", found_label: "Search" }} />);
  expect(screen.getByText("Search")).toBeInTheDocument();
  unmount();
  const invite = { kind: "direct" as const, source: "pro", form_url: null, message: "", reply_to: null };
  render(<JobCard card={{ ...CARD_92, invite, found_via: "invite", found_label: "Invite" }} />);
  expect(screen.getAllByText("Invite")).toHaveLength(1);
  expect(screen.queryByText("Search")).toBeNull();
});
