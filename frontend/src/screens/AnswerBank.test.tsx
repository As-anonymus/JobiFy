import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";
import { ANSWERS } from "../test/fixtures";
import { mockFetch, renderAt } from "../test/setup";

const base = { "/api/me": { email: "a@b.c" } };

test("lists and masks sensitive", async () => {
  mockFetch({ ...base, "/api/answers?q=": ANSWERS });
  renderAt("/more/answers");
  expect(await screen.findByText("Notice period")).toBeInTheDocument();
  expect(screen.getByText("30 days")).toBeInTheDocument();
  expect(screen.getByText(/Used 4×/)).toHaveTextContent("matches “notice”, “joining time”");
  expect(screen.getByText("••••")).toBeInTheDocument();
  expect(screen.queryByText("28")).toBeNull();
  expect(screen.getByText("Not answered yet")).toBeInTheDocument();
});

test("reveal on tap", async () => {
  mockFetch({ ...base, "/api/answers?q=": ANSWERS });
  renderAt("/more/answers");
  await userEvent.click(await screen.findByText("••••"));
  expect(screen.getByText("28")).toBeInTheDocument();
});

test("edit saves via PUT", async () => {
  const calls = mockFetch({ ...base, "/api/answers?q=": ANSWERS, "PUT /api/answers/1": { ...ANSWERS[0], answer: "60 days" } });
  renderAt("/more/answers");
  await userEvent.click(await screen.findByLabelText("Edit Notice period"));
  const ans = screen.getByLabelText("Answer");
  await userEvent.clear(ans);
  await userEvent.type(ans, "60 days");
  await userEvent.click(screen.getByText("Save"));
  await waitFor(() => expect(calls.find((c) => c[0] === "PUT")).toBeTruthy());
  expect(calls.find((c) => c[0] === "PUT")![2]).toEqual({
    label: "Notice period", answer: "60 days", aliases: ["notice", "joining time"], kind: "text", sensitive: false,
  });
});

test("add posts a new answer", async () => {
  const calls = mockFetch({ ...base, "/api/answers?q=": ANSWERS, "POST /api/answers": ANSWERS[0] });
  renderAt("/more/answers");
  await userEvent.click(await screen.findByText("+ Add"));
  await userEvent.type(screen.getByLabelText("Label"), "PAN");
  await userEvent.click(screen.getByText("Save"));
  await waitFor(() => expect(calls.find((c) => c[0] === "POST")).toBeTruthy());
  expect((calls.find((c) => c[0] === "POST")![2] as { label: string }).label).toBe("PAN");
});

test("delete confirms then deletes", async () => {
  const calls = mockFetch({ ...base, "/api/answers?q=": ANSWERS, "DELETE /api/answers/1": 204 });
  renderAt("/more/answers");
  await userEvent.click(await screen.findByLabelText("Edit Notice period"));
  await userEvent.click(screen.getByText("Delete"));
  expect(calls.some((c) => c[0] === "DELETE")).toBe(false);
  await userEvent.click(screen.getByText("Confirm delete"));
  await waitFor(() => expect(calls).toContainEqual(["DELETE", "/api/answers/1"]));
});

test("search queries server", async () => {
  const calls = mockFetch({ ...base, "/api/answers?q=": ANSWERS, "/api/answers?q=notice": [ANSWERS[0]] });
  renderAt("/more/answers");
  await userEvent.type(await screen.findByLabelText("Search answers"), "notice");
  await waitFor(() => expect(calls).toContainEqual(["GET", "/api/answers?q=notice"]));
  await waitFor(() => expect(screen.queryByText("Willing to relocate?")).toBeNull());
});
