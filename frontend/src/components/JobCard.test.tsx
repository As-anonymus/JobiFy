import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, test, vi } from "vitest";
import type { ApplicationCard } from "../api/types";
import { postingUrl, ReviewCard } from "./JobCard";
import { CARD_92 } from "../test/fixtures";

// The detail header tests (portal label, source, Invite) moved to screens/JobDetails.test.tsx with the old JobCard.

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

  test("shows resume fit and the skills the resume is missing", () => {
    renderCard({ ...CARD_92, fit: 60, missing_skills: ["dbt", "Kubernetes"] });
    const card = screen.getByRole("article", { name: CARD_92.job.title });
    expect(within(card).getByText("Fit 60%")).toBeInTheDocument();
    expect(within(card).getByText("Missing: dbt, Kubernetes")).toBeInTheDocument();
  });

  test("shows no fit line when the backend sent none", () => {
    renderCard({ ...CARD_92, fit: null, missing_skills: [] });
    expect(screen.queryByText(/^Fit /)).toBeNull();
    expect(screen.queryByText(/^Missing:/)).toBeNull();
  });

  test("shows the match ring, salary and up to 3 matched skills", () => {
    renderCard({ ...CARD_92, matched_keywords: ["python", "fastapi", "sql", "aws"] });
    const card = screen.getByRole("article", { name: CARD_92.job.title });
    expect(within(card).getByRole("img", { name: "Match 92%" })).toBeInTheDocument();
    expect(within(card).getByText("₹30-40 LPA")).toBeInTheDocument();
    expect(within(within(card).getByRole("list", { name: "Matched skills" })).getAllByRole("listitem").map((li) => li.textContent)).toEqual(["python", "fastapi", "sql"]);
  });

  test("says when a job was sent back because it is not Easy Apply", () => {
    renderCard({ ...CARD_92, status: "matched", last_error: "Not Easy Apply \u2014 apply on the company site" });
    expect(screen.getByText("Sent back: not Easy Apply — apply on the company site")).toBeInTheDocument();
  });

  test("warns that an unchecked LinkedIn job may apply on the company site", () => {
    renderCard({ ...CARD_92, status: "matched", linkedin_unchecked: true });
    expect(screen.getByText("Easy Apply not confirmed yet — may open the company site")).toBeInTheDocument();
  });

  test("shows no warning on an ordinary card", () => {
    renderCard(CARD_92);
    expect(screen.queryByText(/Sent back|not confirmed/)).not.toBeInTheDocument();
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
