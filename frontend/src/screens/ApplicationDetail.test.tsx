import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test } from "vitest";
import { DETAIL_FAILED, HOME_FIXTURE, NAUKRI_PORTAL } from "../test/fixtures";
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

describe("ApplicationDetail failed", () => {
  test("offers Mark applied next to Retry", async () => {
    const calls = mockFetch({
      "/api/me": { email: "a@b.c" },
      "/api/applications/9": DETAIL_FAILED,
      "POST /api/applications/9/mark-applied": { ...DETAIL_FAILED, status: "applied" },
    });
    renderAt("/tracker/9");
    expect(await screen.findByText("Retry")).toBeInTheDocument();
    await userEvent.click(screen.getByText("Mark applied"));
    await waitFor(() => expect(calls).toContainEqual(["POST", "/api/applications/9/mark-applied"]));
    expect(await screen.findByText("Marked applied")).toBeInTheDocument();
  });

  test("retry toast reflects a stopped portal", async () => {
    const msg = "Stopped after 3 failures in a row: Unexpected error: x";
    mockFetch({
      "/api/me": { email: "a@b.c" },
      "/api/home": { ...HOME_FIXTURE, worker: { paused: false, portals: [{ ...NAUKRI_PORTAL, health: "error", queued: 1, queue_wait: msg }] } },
      "/api/applications/9": DETAIL_FAILED,
      "POST /api/applications/9/apply": { ...DETAIL_FAILED, status: "queued" },
    });
    renderAt("/tracker/9");
    await userEvent.click(await screen.findByText("Retry"));
    expect(await screen.findByText(`Queued — on hold: ${msg}`)).toBeInTheDocument();
  });
});

describe("ApplicationDetail invite", () => {
  const invite = { kind: "direct" as const, source: "pro", form_url: null, message: "", reply_to: null };

  test("invite without external url has no Open job link", async () => {
    mockFetch({
      "/api/me": { email: "a@b.c" },
      "/api/applications/9": { ...DETAIL_FAILED, invite, job: { ...DETAIL_FAILED.job, url: "https://www.naukri.com/mnjuser/inbox", external_url: null } },
    });
    renderAt("/tracker/9");
    expect(await screen.findByText("Apply button not found")).toBeInTheDocument();
    expect(screen.queryByText("Open job")).toBeNull();
  });

  test("search job marked by an invite keeps Open job", async () => {
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/applications/9": { ...DETAIL_FAILED, invite } });
    renderAt("/tracker/9");
    expect(await screen.findByText("Open job")).toBeInTheDocument();
  });

  test("non-invite keeps Open job", async () => {
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/applications/9": DETAIL_FAILED });
    renderAt("/tracker/9");
    expect(await screen.findByText("Open job")).toBeInTheDocument();
  });
});
