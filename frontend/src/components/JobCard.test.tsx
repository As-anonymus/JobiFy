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
