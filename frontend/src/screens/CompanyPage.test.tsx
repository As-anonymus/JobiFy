import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { expect, test } from "vitest";
import type { CompanyInfo } from "../api/types";
import { ReviewCard } from "../components/JobCard";
import { CARD_92 } from "../test/fixtures";
import { mockFetch, renderAt } from "../test/setup";

const ME = { "/api/me": { email: "a@b.c" } };
const RATED = { key: "accenture", rating: 3.9, rating_count: 12000, tags: ["Global 500", "Foreign MNC"] };
const CO: CompanyInfo = {
  ...RATED, name: "Accenture", rating_url: "https://www.ambitionbox.com/reviews/accenture-reviews",
  auto_tags: ["Global 500", "Foreign MNC"], user_tags: [], removed_tags: [], applications: [{ ...CARD_92, company: RATED }],
};

test("the card shows the rating after the company and the company tags", () => {
  render(<MemoryRouter><ReviewCard card={{ ...CARD_92, company: RATED }} /></MemoryRouter>);
  const card = screen.getByRole("article", { name: CARD_92.job.title });
  expect(within(card).getByLabelText("Rated 3.9 out of 5 from 12000 reviews")).toHaveTextContent("★ 3.9 (12k)");
  expect(within(card).getByLabelText(/Rated 3.9/)).toHaveClass("r-warn");
  const tags = within(card).getByRole("list", { name: "Company tags" });
  expect(within(tags).getAllByRole("listitem").map((li) => li.textContent)).toEqual(["Global 500", "Foreign MNC"]);
});

test("a card without company data shows neither", () => {
  render(<MemoryRouter><ReviewCard card={CARD_92} /></MemoryRouter>);
  expect(screen.queryByRole("list", { name: "Company tags" })).toBeNull();
  expect(screen.queryByLabelText(/^Rated/)).toBeNull();
});

test("company page shows rating, reviews link and jobs; tags can be hidden and added", async () => {
  const calls = mockFetch({
    ...ME,
    "/api/companies/accenture": CO,
    "PUT /api/companies/accenture/tags": { ...CO, tags: ["Foreign MNC"], removed_tags: ["Global 500"] },
  });
  renderAt("/company/accenture");
  expect(await screen.findByRole("heading", { name: "Accenture" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /Read reviews on AmbitionBox/ })).toHaveAttribute("href", CO.rating_url);
  expect(screen.getByRole("heading", { name: "1 job here" })).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Remove Global 500" }));
  await waitFor(() => expect(calls).toContainEqual(["PUT", "/api/companies/accenture/tags", { user_tags: [], removed_tags: ["Global 500"] }]));
  await userEvent.type(screen.getByLabelText("New tag"), "Dream{Enter}");
  await waitFor(() => expect(calls).toContainEqual(["PUT", "/api/companies/accenture/tags", { user_tags: ["Dream"], removed_tags: ["Global 500"] }]));
});
