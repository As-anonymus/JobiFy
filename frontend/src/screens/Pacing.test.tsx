import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test } from "vitest";
import { APP_DEFAULT, PS_DEFAULT } from "../test/fixtures";
import { mockFetch, renderAt } from "../test/setup";

const base = { "/api/me": { email: "a@b.c" }, "/api/settings/app": APP_DEFAULT };

describe("Pacing", () => {
  test("pacing switch loads workday settings", async () => {
    const calls = mockFetch({
      ...base,
      "/api/settings/portals/naukri": PS_DEFAULT,
      "/api/settings/portals/workday": { ...PS_DEFAULT, portal: "workday" },
    });
    renderAt("/profile/pacing");
    await userEvent.click(await screen.findByText("Workday"));
    await waitFor(() => expect(calls).toContainEqual(["GET", "/api/settings/portals/workday"]));
    expect(await screen.findByLabelText("Daily apply cap")).toHaveValue(25);
  });

  test("pacing lists LinkedIn, loads its settings and hides the scan fields", async () => {
    const calls = mockFetch({
      ...base,
      "/api/settings/portals/naukri": PS_DEFAULT,
      "/api/settings/portals/linkedin": { ...PS_DEFAULT, portal: "linkedin", daily_apply_cap: 10, gap_min_seconds: 300, gap_max_seconds: 900 },
    });
    renderAt("/profile/pacing");
    await userEvent.click(await screen.findByText("LinkedIn"));
    await waitFor(() => expect(calls).toContainEqual(["GET", "/api/settings/portals/linkedin"]));
    expect(await screen.findByLabelText("Daily apply cap")).toHaveValue(10);
    expect(screen.getByLabelText("Gap between applications min (s)")).toHaveValue(300);
    expect(screen.queryByLabelText("Scan every min (min)")).toBeNull();
  });

  test("pacing shows server validation error", async () => {
    mockFetch({
      ...base,
      "/api/settings/portals/naukri": PS_DEFAULT,
      "PUT /api/settings/portals/naukri": [422, { detail: "scan_min_minutes must be ≤ scan_max_minutes" }],
    });
    renderAt("/profile/pacing");
    await userEvent.click(await screen.findByText("Save"));
    expect(await screen.findByText(/must be ≤/)).toBeInTheDocument();
  });

  test("save sends portal settings without portal, then app settings, and toasts", async () => {
    const calls = mockFetch({
      ...base,
      "/api/settings/portals/naukri": PS_DEFAULT,
      "PUT /api/settings/portals/naukri": PS_DEFAULT,
      "PUT /api/settings/app": APP_DEFAULT,
    });
    renderAt("/profile/pacing");
    const mail = await screen.findByLabelText("Daily mail cap");
    await userEvent.clear(mail);
    await userEvent.type(mail, "20");
    await userEvent.click(screen.getByText("Save"));
    expect(await screen.findByText("Saved")).toBeInTheDocument();
    const puts = calls.filter((c) => c[0] === "PUT");
    const { portal: _p, ...rest } = PS_DEFAULT;
    expect(puts[0]).toEqual(["PUT", "/api/settings/portals/naukri", rest]);
    expect(puts[1]).toEqual(["PUT", "/api/settings/app", { daily_mail_cap: 20, tailor_enabled: false }]);
  });
});
