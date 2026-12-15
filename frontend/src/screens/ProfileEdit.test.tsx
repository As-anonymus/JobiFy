import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test } from "vitest";
import { NEW_PROFILE } from "../test/fixtures";
import { mockFetch, renderAt } from "../test/setup";

const base = { "/api/me": { email: "a@b.c" } };

describe("ProfileEdit", () => {
  test("profile save posts tag lists and modes", async () => {
    const calls = mockFetch({ ...base, "POST /api/profiles": { id: 1, ...NEW_PROFILE }, "/api/profiles": [] });
    renderAt("/profile/search/new");
    await userEvent.type(await screen.findByLabelText("Name"), "Data Scientist · Pune");
    await userEvent.type(screen.getByLabelText("Keywords"), "Data Scientist{enter}GenAI{enter}genai{enter}  {enter}");
    await userEvent.type(screen.getByLabelText("Locations"), "Pune,Mumbai,");
    await userEvent.click(screen.getByText("Remote"));
    await userEvent.click(screen.getByText("Save"));
    await waitFor(() => expect(calls.find((c) => c[0] === "POST")).toBeTruthy());
    const body = calls.find((c) => c[0] === "POST")![2] as typeof NEW_PROFILE;
    expect(body.keywords).toEqual(["Data Scientist", "GenAI"]);
    expect(body.locations).toEqual(["Pune", "Mumbai"]);
    expect(body.work_modes).toEqual(["remote"]);
    expect(body.portal_auto_apply).toEqual({ workday: false, greenhouse: false, instahyre: false });
    expect(await screen.findByRole("heading", { level: 2, name: "Profile" })).toBeInTheDocument();
  });

  test("min ctc sends number and empty sends null", async () => {
    const calls = mockFetch({ ...base, "POST /api/profiles": { id: 1, ...NEW_PROFILE }, "/api/profiles": [] });
    renderAt("/profile/search/new");
    await userEvent.type(await screen.findByLabelText("Name"), "A");
    await userEvent.type(screen.getByLabelText("Keywords"), "py{enter}");
    await userEvent.type(screen.getByLabelText("Minimum CTC (LPA)"), "25");
    expect(screen.getByText(/'Not disclosed' always passes/)).toBeInTheDocument();
    await userEvent.click(screen.getByText("Save"));
    await waitFor(() => expect(calls.find((c) => c[0] === "POST")).toBeTruthy());
    expect((calls.find((c) => c[0] === "POST")![2] as typeof NEW_PROFILE).min_ctc_lpa).toBe(25);
  });

  test("empty min ctc is null", async () => {
    const calls = mockFetch({ ...base, "/api/profiles/3": { id: 3, ...NEW_PROFILE, min_ctc_lpa: 20 }, "PUT /api/profiles/3": { id: 3, ...NEW_PROFILE }, "/api/profiles": [] });
    renderAt("/profile/search/3");
    const input = await screen.findByLabelText("Minimum CTC (LPA)");
    expect(input).toHaveValue(20);
    await userEvent.clear(input);
    await userEvent.click(screen.getByText("Save"));
    await waitFor(() => expect(calls.find((c) => c[0] === "PUT")).toBeTruthy());
    expect((calls.find((c) => c[0] === "PUT")![2] as typeof NEW_PROFILE).min_ctc_lpa).toBeNull();
  });

  test("company type pills toggle and preselect case-insensitively", async () => {
    const calls = mockFetch({ ...base, "/api/profiles/3": { id: 3, ...NEW_PROFILE, company_types: ["Startup", "foreign mnc"] }, "PUT /api/profiles/3": { id: 3, ...NEW_PROFILE }, "/api/profiles": [] });
    renderAt("/profile/search/3");
    const pill = async (n: string) => within_group("Company types", n);
    await screen.findByLabelText("Name");
    expect((await pill("Startup")).getAttribute("aria-pressed")).toBe("true");
    expect((await pill("Foreign MNC")).getAttribute("aria-pressed")).toBe("true");
    expect((await pill("Others")).getAttribute("aria-pressed")).toBe("false");
    await userEvent.click(await pill("Startup"));
    await userEvent.click(await pill("Others"));
    await userEvent.click(screen.getByText("Save"));
    await waitFor(() => expect(calls.find((c) => c[0] === "PUT")).toBeTruthy());
    expect((calls.find((c) => c[0] === "PUT")![2] as typeof NEW_PROFILE).company_types).toEqual(["foreign mnc", "others"]);
  });

  test("tag can be removed and overrides map to true/false/absent", async () => {
    const calls = mockFetch({ ...base, "/api/profiles/3": { id: 3, ...NEW_PROFILE }, "PUT /api/profiles/3": { id: 3, ...NEW_PROFILE }, "/api/profiles": [] });
    renderAt("/profile/search/3");
    await userEvent.click(await screen.findByLabelText("Remove fastapi"));
    await userEvent.click(within_group("Naukri auto-apply", "Auto"));
    await userEvent.click(within_group("Workday auto-apply", "Follow"));
    await userEvent.click(screen.getByText("Save"));
    await waitFor(() => expect(calls.find((c) => c[0] === "PUT")).toBeTruthy());
    const body = calls.find((c) => c[0] === "PUT")![2] as typeof NEW_PROFILE;
    expect(body.keywords).toEqual(["python"]);
    expect(body.portal_auto_apply).toEqual({ naukri: true });
  });

  test("Greenhouse has no Follow choice and shows Review until turned on", async () => {
    mockFetch({ ...base, "/api/profiles/3": { id: 3, ...NEW_PROFILE, portal_auto_apply: { workday: false } }, "/api/profiles": [] });
    renderAt("/profile/search/3");
    const group = await screen.findByRole("group", { name: "Greenhouse auto-apply" });
    expect(within(group).queryByRole("button", { name: "Follow" })).toBeNull();
    expect(within(group).getByRole("button", { name: "Review" })).toHaveAttribute("aria-pressed", "true");
  });

  test("reopening a saved profile shows the saved values, not stale cache", async () => {
    const saved = { id: 3, ...NEW_PROFILE, keywords: ["python", "newtag"] };
    mockFetch({
      ...base,
      "/api/profiles/3": { id: 3, ...NEW_PROFILE },
      "PUT /api/profiles/3": saved,
      "/api/profiles": [{ id: 3, ...NEW_PROFILE }],
    });
    renderAt("/profile/search/3");
    await userEvent.type(await screen.findByLabelText("Keywords"), "newtag{enter}");
    await userEvent.click(screen.getByText("Save"));
    await userEvent.click(await screen.findByText("Backend"));
    expect(await screen.findByLabelText("Remove newtag")).toBeInTheDocument();
  });

  test("shows 422 list errors with field names", async () => {
    mockFetch({
      ...base,
      "POST /api/profiles": [422, { detail: [{ loc: ["body", "keywords"], msg: "Value error, at least one keyword is required" }] }],
    });
    renderAt("/profile/search/new");
    await userEvent.click(await screen.findByText("Save"));
    expect(await screen.findByText(/keywords: Value error, at least one keyword/)).toBeInTheDocument();
  });

  test("delete asks for confirmation then navigates to the list", async () => {
    const calls = mockFetch({ ...base, "/api/profiles/3": { id: 3, ...NEW_PROFILE }, "DELETE /api/profiles/3": 204, "/api/profiles": [] });
    renderAt("/profile/search/3");
    await userEvent.click(await screen.findByText("Delete"));
    expect(calls.some((c) => c[0] === "DELETE")).toBe(false);
    await userEvent.click(screen.getByText("Cancel"));
    await userEvent.click(screen.getByText("Delete"));
    await userEvent.click(screen.getByText("Delete"));
    expect(await screen.findByText("No profiles yet.")).toBeInTheDocument();
    expect(calls).toContainEqual(["DELETE", "/api/profiles/3"]);
  });
});

function within_group(group: string, name: string): HTMLElement {
  const g = screen.getByRole("group", { name: group });
  return Array.from(g.querySelectorAll("button")).find((b) => b.textContent === name)!;
}

describe("ProfileEdit whole numbers", () => {
  test("min ctc and experience are rounded and never negative when sent", async () => {
    const calls = mockFetch({ ...base, "POST /api/profiles": { id: 1, ...NEW_PROFILE }, "/api/profiles": [] });
    renderAt("/profile/search/new");
    await userEvent.type(await screen.findByLabelText("Name"), "A");
    await userEvent.type(screen.getByLabelText("Keywords"), "py{enter}");
    const ctc = screen.getByLabelText("Minimum CTC (LPA)");
    expect(ctc).toHaveAttribute("step", "1");
    await userEvent.type(ctc, "12.6");
    await userEvent.type(screen.getByLabelText(/Experience min/i), "-2");
    await userEvent.click(screen.getByText("Save"));
    await waitFor(() => expect(calls.find((c) => c[0] === "POST")).toBeTruthy());
    const body = calls.find((c) => c[0] === "POST")![2] as typeof NEW_PROFILE;
    expect(body.min_ctc_lpa).toBe(13);
    expect(body.exp_min).toBe(0);
  });
});
