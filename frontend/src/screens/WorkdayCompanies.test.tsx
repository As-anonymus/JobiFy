import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";
import { WORKDAY_CO } from "../test/fixtures";
import { mockFetch, renderAt } from "../test/setup";

const ME = { "/api/me": { email: "a@b.c" } };

test("lists companies and toggles enabled", async () => {
  const naukriCo = { ...WORKDAY_CO, id: 2, name: "Acme", source: "naukri" as const, last_error: "HTTP 500" };
  const calls = mockFetch({
    ...ME,
    "/api/workday/companies": [WORKDAY_CO, naukriCo],
    "PATCH /api/workday/companies/1": { ...WORKDAY_CO, enabled: false },
  });
  renderAt("/profile/workday");
  expect(await screen.findByText("Deutsche Bank")).toBeInTheDocument();
  expect(screen.getByText("added via Naukri")).toBeInTheDocument();
  expect(screen.getByText("HTTP 500")).toHaveClass("err-text");
  await userEvent.click(screen.getByRole("switch", { name: "Deutsche Bank enabled" }));
  await waitFor(() => expect(calls).toContainEqual(["PATCH", "/api/workday/companies/1", { enabled: false }]));
});

test("add shows server validation error", async () => {
  mockFetch({
    ...ME,
    "/api/workday/companies": [],
    "POST /api/workday/companies": [422, { detail: "Not a Workday careers URL" }],
  });
  renderAt("/profile/workday");
  await userEvent.click(await screen.findByText("+ Add company"));
  await userEvent.type(screen.getByLabelText("Name"), "Foo");
  await userEvent.type(screen.getByLabelText("Careers URL"), "https://foo.com");
  await userEvent.click(screen.getByRole("button", { name: "Add" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Not a Workday careers URL");
});

test("add shows duplicate as already in list", async () => {
  mockFetch({ ...ME, "/api/workday/companies": [], "POST /api/workday/companies": [409, { detail: "Company already added" }] });
  renderAt("/profile/workday");
  await userEvent.click(await screen.findByText("+ Add company"));
  await userEvent.type(screen.getByLabelText("Name"), "Foo");
  await userEvent.type(screen.getByLabelText("Careers URL"), "https://x.wd3.myworkdayjobs.com/S");
  await userEvent.click(screen.getByRole("button", { name: "Add" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Already in your list");
});

test("delete confirms first", async () => {
  const calls = mockFetch({ ...ME, "/api/workday/companies": [WORKDAY_CO], "DELETE /api/workday/companies/1": 204 });
  renderAt("/profile/workday");
  await userEvent.click(await screen.findByRole("button", { name: "Delete Deutsche Bank" }));
  expect(calls.some((c) => c[0] === "DELETE")).toBe(false);
  await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
  expect(calls.some((c) => c[0] === "DELETE")).toBe(false);
  await userEvent.click(screen.getByRole("button", { name: "Delete Deutsche Bank" }));
  await userEvent.click(screen.getByRole("button", { name: "Delete?" }));
  await waitFor(() => expect(calls).toContainEqual(["DELETE", "/api/workday/companies/1"]));
});

test("shows loading then a retryable error when the fetch fails", async () => {
  mockFetch({ ...ME, "/api/workday/companies": [500, { detail: "boom" }] });
  renderAt("/profile/workday");
  expect(screen.getByRole("status", { name: "Loading" })).toBeInTheDocument();
  expect(await screen.findByText("boom")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
});

test("a refused sign-in comes first and takes a new password", async () => {
  const refused = { ...WORKDAY_CO, id: 2, name: "Acme", tenant: "acme", account: "refused" as const, waiting: 2, sign_in_url: "https://acme.example/login" };
  const calls = mockFetch({ ...ME, "/api/workday/companies": [{ ...WORKDAY_CO, account: "ok" }, refused], "PUT /api/workday/accounts/acme/password": {} });
  renderAt("/profile/workday");
  const box = await screen.findByLabelText("Password for Acme");
  expect(box).toHaveAttribute("type", "password");
  expect(document.querySelectorAll(".co-row .co")[0]).toHaveTextContent("Acme");
  expect(screen.getByRole("link", { name: "Open sign-in page" })).toHaveAttribute("href", "https://acme.example/login");
  expect(screen.queryByRole("button", { name: /back in Review/ })).toBeNull();
  await userEvent.type(box, "s3cret");
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(calls).toContainEqual(["PUT", "/api/workday/accounts/acme/password", { password: "s3cret" }]));
  await waitFor(() => expect(box).toHaveValue(""));
});

test("once a password is saved, the stopped jobs can go back to Review", async () => {
  const calls = mockFetch({ ...ME, "/api/workday/companies": [{ ...WORKDAY_CO, account: "saved", waiting: 2 }], "POST /api/workday/accounts/db/review": { count: 2 } });
  renderAt("/profile/workday");
  await userEvent.click(await screen.findByRole("button", { name: "Put 2 jobs back in Review" }));
  expect(await screen.findByText("2 jobs are back in Review")).toBeInTheDocument();
  expect(calls.some((c) => c[1] === "/api/workday/accounts/db/review")).toBe(true);
});
