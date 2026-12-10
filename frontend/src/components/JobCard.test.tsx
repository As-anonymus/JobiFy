import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, test, vi } from "vitest";
import type { ApplicationCard } from "../api/types";
import { JobCard, postingUrl, ReviewCard } from "./JobCard";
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

describe("ReviewCard", () => {
  const renderCard = (card: ApplicationCard, props: Partial<Parameters<typeof ReviewCard>[0]> = {}) =>
    render(
      <MemoryRouter>
        <ReviewCard card={card} {...props} />
      </MemoryRouter>,
    );
  const tags = () => within(screen.getByRole("list", { name: "Tags" })).getAllByRole("listitem").map((li) => li.textContent);

  test("shows a letter logo, title linking to job details, company · location and when posted", () => {
    const posted = new Date(Date.now() - 3 * 3600_000).toISOString();
    renderCard({ ...CARD_92, job: { ...CARD_92.job, posted_at: posted } });
    const card = screen.getByRole("article", { name: CARD_92.job.title });
    expect(within(card).getByText("Z")).toBeInTheDocument();
    expect(within(card).getByRole("link", { name: CARD_92.job.title })).toHaveAttribute("href", "/job/1");
    expect(within(card).getByText("Zeta · Bengaluru · 3h ago")).toBeInTheDocument();
  });

  test("shows up to 3 tags: portal, source and work mode", () => {
    renderCard(CARD_92);
    expect(tags()).toEqual(["Naukri", "Search", "Hybrid"]);
  });

  test("shows the Naukri → Workday label", () => {
    renderCard({ ...CARD_92, portal_label: "Naukri → Workday" });
    expect(tags()[0]).toBe("Naukri → Workday");
  });

  test("falls back to the portal name when portal_label is empty", () => {
    renderCard({ ...CARD_92, portal_label: "" });
    expect(tags()[0]).toBe("Naukri");
  });

  test("shows where a recommended job came from", () => {
    renderCard({ ...CARD_92, found_via: "reco_handpicked", found_label: "Handpicked" });
    expect(tags()).toContain("Handpicked");
  });

  test("an invite shows one Invite tag in place of its source", () => {
    const invite = { kind: "direct" as const, source: "pro", form_url: null, message: "", reply_to: null };
    renderCard({ ...CARD_92, invite, found_via: "invite", found_label: "Invite" });
    expect(tags()).toEqual(["Naukri", "Invite", "Hybrid"]);
  });

  test("drops empty tags", () => {
    renderCard({ ...CARD_92, job: { ...CARD_92.job, work_mode: null } });
    expect(tags()).toEqual(["Naukri", "Search"]);
  });

  test("renders the quick action, the ⋯ button and extra blocks", async () => {
    const onMore = vi.fn();
    renderCard(CARD_92, { action: <button type="button">Apply</button>, onMore, children: <p>Block</p> });
    expect(screen.getByRole("button", { name: "Apply" })).toBeInTheDocument();
    expect(screen.getByText("Block")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "More actions" }));
    expect(onMore).toHaveBeenCalledOnce();
  });

  test("no ⋯ button without onMore", () => {
    renderCard(CARD_92);
    expect(screen.queryByRole("button", { name: "More actions" })).toBeNull();
  });
});

describe("postingUrl", () => {
  const INVITE = { kind: "direct" as const, source: "pro", form_url: null, message: "", reply_to: null };
  test("prefers the external url, then the job url", () => {
    expect(postingUrl(CARD_92)).toBe(CARD_92.job.url);
    expect(postingUrl({ ...CARD_92, job: { ...CARD_92.job, external_url: "https://x.example/j" } })).toBe("https://x.example/j");
  });
  test("is null for an invite whose only url is the Naukri inbox", () => {
    expect(postingUrl({ ...CARD_92, invite: INVITE, job: { ...CARD_92.job, url: "https://www.naukri.com/mnjuser/inbox", external_url: null } })).toBeNull();
  });
});
