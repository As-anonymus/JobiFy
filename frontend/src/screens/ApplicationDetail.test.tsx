import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test } from "vitest";
import { DETAIL_FAILED } from "../test/fixtures";
import { mockFetch, renderAt } from "../test/setup";

describe("ApplicationDetail", () => {
  test("failed shows reason screenshot and retry", async () => {
    const calls = mockFetch({
      "/api/me": { email: "a@b.c" },
      "/api/applications/9": DETAIL_FAILED,
      "POST /api/applications/9/apply": { ...DETAIL_FAILED, status: "queued" },
    });
    renderAt("/tracker/9");
    expect(await screen.findByText("Apply button not found")).toBeInTheDocument();
    expect(screen.getByRole("img")).toHaveAttribute("src", "/api/applications/9/screenshot");
    await userEvent.click(screen.getByText("Retry"));
    await waitFor(() => expect(calls).toContainEqual(["POST", "/api/applications/9/apply"]));
    expect(await screen.findByText("Queued — applying on the Mac")).toBeInTheDocument();
  });
});
