import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";
import { mockFetch, renderAt } from "../test/setup";
import { toMonth } from "./WorkHistory";

const ME = { "/api/me": { email: "a@b.c" } };
const EMPTY = { work: [], education: [] };
const JOB = { title: "Engineer", company: "Acme", location: "", start: "2021-07", end: "", current: true, description: "" };
const SCHOOL = { school: "Example Institute", degree: "B.Tech", field: "", start: "", end: "2018", grade: "" };
const puts = (calls: unknown[][]) => calls.filter((c) => c[0] === "PUT");

test("months are accepted either way round", () => {
  expect([toMonth("7/2021"), toMonth("07-2021"), toMonth("2021-7"), toMonth("2021-07"), toMonth("July")])
    .toEqual(["2021-07", "2021-07", "2021-07", "2021-07", "July"]);
});

test("suggestions from the resume are shown to check and saved only on Save", async () => {
  const both = { work: [JOB], education: [SCHOOL] };
  const calls = mockFetch({ ...ME, "/api/history": EMPTY, "/api/history/suggestions": both, "PUT /api/history": both });
  renderAt("/profile/history");
  await userEvent.click(await screen.findByRole("button", { name: "Read them from my resume" }));
  expect(await screen.findByDisplayValue("Acme")).toBeInTheDocument();
  expect(screen.getByRole("status")).toHaveTextContent("Check every line");
  expect(puts(calls)).toEqual([]);
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(puts(calls)).toEqual([["PUT", "/api/history", both]]));
});

test("a job is added by hand; a wrong date is explained and not sent", async () => {
  const calls = mockFetch({ ...ME, "/api/history": EMPTY, "PUT /api/history": { work: [JOB], education: [] } });
  renderAt("/profile/history");
  await userEvent.click(await screen.findByRole("button", { name: "+ Add job" }));
  const job = within(screen.getByRole("group", { name: "Job 1" }));
  await userEvent.type(job.getByLabelText("Job title"), "Engineer");
  await userEvent.type(job.getByLabelText("Company"), "Acme");
  await userEvent.type(job.getByLabelText("From"), "July 2021");
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Acme: write dates as month/year");
  expect(puts(calls)).toEqual([]);
  await userEvent.clear(job.getByLabelText("From"));
  await userEvent.type(job.getByLabelText("From"), "7/2021");
  await userEvent.click(job.getByLabelText("I work here now"));
  expect(job.queryByLabelText("To")).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(puts(calls)).toEqual([["PUT", "/api/history", { work: [JOB], education: [] }]]));
});

test("a saved school can be removed", async () => {
  const calls = mockFetch({ ...ME, "/api/history": { work: [JOB], education: [SCHOOL] }, "PUT /api/history": { work: [JOB], education: [] } });
  renderAt("/profile/history");
  await userEvent.click(await screen.findByRole("button", { name: "Remove school 1" }));
  expect(screen.queryByRole("button", { name: "Read them from my resume" })).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(puts(calls)).toEqual([["PUT", "/api/history", { work: [JOB], education: [] }]]));
});
