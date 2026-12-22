import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";
import { mockFetch, renderAt } from "../test/setup";

const LIST = [
  { label: "Which shift suits you?", kind: "choice", options: ["Day", "Night"], companies: ["Acme"] },
  { label: "Graduation year", kind: "number", options: [], companies: [] },
];

test("a missing answer is saved once and leaves the list", async () => {
  const calls = mockFetch({
    "/api/me": { email: "o@example.com" }, "/api/answers?q=": [], "/api/answers/similar": [],
    "/api/answers/missing": LIST, "POST /api/answers/missing": [LIST[1]], "POST /api/answers/missing/dismiss": [],
  });
  renderAt("/profile/answers");
  await userEvent.click(await screen.findByRole("button", { name: /2 answers are missing/ }));
  expect(screen.getByText("Asked by Acme")).toBeInTheDocument();
  await userEvent.selectOptions(screen.getByLabelText("Which shift suits you?"), "Night");
  await userEvent.click(screen.getAllByRole("button", { name: "Save" })[0]);
  await waitFor(() => expect(screen.queryByLabelText("Which shift suits you?")).toBeNull());
  expect(calls.find(([m, u]) => m === "POST" && u === "/api/answers/missing")?.[2]).toMatchObject({ label: "Which shift suits you?", answer: "Night" });
  await userEvent.click(screen.getByRole("button", { name: "Not needed" }));
  await waitFor(() => expect(screen.queryByText(/missing/)).toBeNull());
});
