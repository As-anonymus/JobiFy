import { fireEvent, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";
import { ANSWERS } from "../test/fixtures";
import { mockFetch, renderAt } from "../test/setup";

const base = { "/api/me": { email: "a@b.c" } };

test("lists and masks sensitive", async () => {
  mockFetch({ ...base, "/api/answers?q=": ANSWERS });
  renderAt("/profile/answers");
  expect(await screen.findByText("Notice period")).toBeInTheDocument();
  expect(screen.getByText("30 days")).toBeInTheDocument();
  expect(screen.getByText(/Used 4×/)).toHaveTextContent("matches “notice”, “joining time”");
  expect(screen.getByText("••••")).toBeInTheDocument();
  expect(screen.queryByText("28")).toBeNull();
  expect(screen.getByText("Not answered yet")).toBeInTheDocument();
});

test("reveal on tap", async () => {
  mockFetch({ ...base, "/api/answers?q=": ANSWERS });
  renderAt("/profile/answers");
  await userEvent.click(await screen.findByText("••••"));
  expect(screen.getByText("28")).toBeInTheDocument();
});

test("edit saves via PUT", async () => {
  const calls = mockFetch({ ...base, "/api/answers?q=": ANSWERS, "PUT /api/answers/1": { ...ANSWERS[0], answer: "60 days" } });
  renderAt("/profile/answers");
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
  renderAt("/profile/answers");
  await userEvent.click(await screen.findByText("+ Add"));
  await userEvent.type(screen.getByLabelText("Label"), "PAN");
  await userEvent.click(screen.getByText("Save"));
  await waitFor(() => expect(calls.find((c) => c[0] === "POST")).toBeTruthy());
  expect((calls.find((c) => c[0] === "POST")![2] as { label: string }).label).toBe("PAN");
});

test("delete confirms then deletes", async () => {
  const calls = mockFetch({ ...base, "/api/answers?q=": ANSWERS, "DELETE /api/answers/1": 204 });
  renderAt("/profile/answers");
  await userEvent.click(await screen.findByLabelText("Edit Notice period"));
  await userEvent.click(screen.getByText("Delete"));
  expect(calls.some((c) => c[0] === "DELETE")).toBe(false);
  await userEvent.click(screen.getByText("Confirm delete"));
  await waitFor(() => expect(calls).toContainEqual(["DELETE", "/api/answers/1"]));
});

test("search queries server", async () => {
  const calls = mockFetch({ ...base, "/api/answers?q=": ANSWERS, "/api/answers?q=notice": [ANSWERS[0]] });
  renderAt("/profile/answers");
  await userEvent.type(await screen.findByLabelText("Search answers"), "notice");
  await waitFor(() => expect(calls).toContainEqual(["GET", "/api/answers?q=notice"]));
  await waitFor(() => expect(screen.queryByText("Willing to relocate?")).toBeNull());
});

test.each([
  ["month", "month", "2023-07"],
  ["date", "date", "2023-07-07"],
])("a %s answer is edited with a %s picker and saved as ISO", async (kind, type, value) => {
  const entry = { ...ANSWERS[0], id: 7, label: "Work Experience — From", answer: "", aliases: [], kind };
  const calls = mockFetch({ ...base, "/api/answers?q=": [entry], "PUT /api/answers/7": { ...entry, answer: value } });
  renderAt("/profile/answers");
  await userEvent.click(await screen.findByLabelText("Edit Work Experience — From"));
  const ans = screen.getByLabelText("Answer") as HTMLInputElement;
  expect(ans.type).toBe(type);
  fireEvent.change(ans, { target: { value } });
  await userEvent.click(screen.getByText("Save"));
  await waitFor(() => expect(calls.find((c) => c[0] === "PUT")).toBeTruthy());
  expect(calls.find((c) => c[0] === "PUT")![2]).toMatchObject({ answer: value, kind });
});

test("a year answer is edited as four digits", async () => {
  const entry = { ...ANSWERS[0], id: 8, label: "Education — To", answer: "", aliases: [], kind: "year" };
  const calls = mockFetch({ ...base, "/api/answers?q=": [entry], "PUT /api/answers/8": { ...entry, answer: "2015" } });
  renderAt("/profile/answers");
  await userEvent.click(await screen.findByLabelText("Edit Education — To"));
  const ans = screen.getByLabelText("Answer") as HTMLInputElement;
  expect(ans.inputMode).toBe("numeric");
  await userEvent.type(ans, "2015x7");
  expect(ans.value).toBe("2015");
  await userEvent.click(screen.getByText("Save"));
  await waitFor(() => expect(calls.find((c) => c[0] === "PUT")).toBeTruthy());
  expect(calls.find((c) => c[0] === "PUT")![2]).toMatchObject({ answer: "2015", kind: "year" });
});

test("the editor opens in place of the row being edited, and only one is open at a time", async () => {
  mockFetch({ ...base, "/api/answers?q=": ANSWERS });
  renderAt("/profile/answers");
  await userEvent.click(await screen.findByLabelText("Edit Current CTC (LPA)"));
  const editor = screen.getByRole("dialog", { name: "Edit answer" });
  const rows = [...document.querySelectorAll(".card.list > *")];
  expect(rows.indexOf(editor)).toBe(1);  // the second row's place, not above the list
  expect(screen.queryByLabelText("Edit Current CTC (LPA)")).not.toBeInTheDocument();
  await userEvent.click(screen.getByLabelText("Edit Notice period"));
  expect(screen.getAllByRole("dialog")).toHaveLength(1);
  expect([...document.querySelectorAll(".card.list > *")].indexOf(screen.getByRole("dialog"))).toBe(0);
  expect(screen.getByLabelText("Edit Current CTC (LPA)")).toBeInTheDocument();
});
