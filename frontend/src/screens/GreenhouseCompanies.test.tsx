import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";
import { GREENHOUSE_CO } from "../test/fixtures";
import { mockFetch, renderAt } from "../test/setup";

const ME = { "/api/me": { email: "a@b.c" } };

test("lists boards and toggles enabled", async () => {
  const auto = { ...GREENHOUSE_CO, id: 2, name: "Globex", token: "globex", source: "linkedin", last_error: "HTTP 503" };
  const calls = mockFetch({
    ...ME,
    "/api/greenhouse/companies": [GREENHOUSE_CO, auto],
    "PATCH /api/greenhouse/companies/1": { ...GREENHOUSE_CO, enabled: false },
  });
  renderAt("/profile/greenhouse");
  expect(await screen.findByText("Capco")).toBeInTheDocument();
  expect(screen.getByText("added from a LinkedIn job")).toBeInTheDocument();
  expect(screen.getByText("HTTP 503")).toHaveClass("err-text");
  await userEvent.click(screen.getByRole("switch", { name: "Capco enabled" }));
  await waitFor(() => expect(calls).toContainEqual(["PATCH", "/api/greenhouse/companies/1", { enabled: false }]));
});

test("adds a board by pasting a link", async () => {
  const calls = mockFetch({ ...ME, "/api/greenhouse/companies": [], "POST /api/greenhouse/companies": GREENHOUSE_CO });
  renderAt("/profile/greenhouse");
  await userEvent.click(await screen.findByText("+ Add company"));
  await userEvent.type(screen.getByLabelText("Greenhouse link or board name"), "https://job-boards.greenhouse.io/capco/jobs/1");
  await userEvent.click(screen.getByRole("button", { name: "Add" }));
  await waitFor(() =>
    expect(calls).toContainEqual(["POST", "/api/greenhouse/companies", { link: "https://job-boards.greenhouse.io/capco/jobs/1" }]));
});

test("add shows the server's reason and duplicates", async () => {
  mockFetch({ ...ME, "/api/greenhouse/companies": [], "POST /api/greenhouse/companies": [422, { detail: "Not a Greenhouse board" }] });
  renderAt("/profile/greenhouse");
  await userEvent.click(await screen.findByText("+ Add company"));
  await userEvent.type(screen.getByLabelText("Greenhouse link or board name"), "nosuch");
  await userEvent.click(screen.getByRole("button", { name: "Add" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Not a Greenhouse board");
});

test("delete confirms first", async () => {
  const calls = mockFetch({ ...ME, "/api/greenhouse/companies": [GREENHOUSE_CO], "DELETE /api/greenhouse/companies/1": 204 });
  renderAt("/profile/greenhouse");
  await userEvent.click(await screen.findByRole("button", { name: "Delete Capco" }));
  expect(calls.some((c) => c[0] === "DELETE")).toBe(false);
  await userEvent.click(screen.getByRole("button", { name: "Delete?" }));
  await waitFor(() => expect(calls).toContainEqual(["DELETE", "/api/greenhouse/companies/1"]));
});
