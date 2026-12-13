import { expect, test } from "vitest";
import { CARD_92 } from "../test/fixtures";
import { isChallengeFailure } from "./apply";

const failed = (last_error: string) => ({ ...CARD_92, status: "failed", last_error });

test("the backend's CAPTCHA and email-verification failures are challenges", () => {
  // Written by backend/jobapp/portals/workday/adapter.py (_captcha and _verify).
  for (const reason of [
    "CAPTCHA on Deutsche Bank — apply manually",
    "Workday still asks to verify the email for Deutsche Bank",
    "Verify your email for Deutsche Bank: no Workday email within 3 min",
    "Verification link didn't work for Deutsche Bank",
  ]) {
    expect(isChallengeFailure(failed(reason)), reason).toBe(true);
  }
});

test("other failures, and jobs that did not fail, are not challenges", () => {
  for (const reason of [
    "Apply button not found",
    "Unexpected error: apply timed out after 600 s",
    "Connect Gmail in More → Connections to finish Deutsche Bank sign-up",
    "Workday sign-in failed for Deutsche Bank",
    "",
  ]) {
    expect(isChallengeFailure(failed(reason)), reason).toBe(false);
  }
  expect(isChallengeFailure({ ...CARD_92, status: "applied", last_error: "CAPTCHA on X — apply manually" })).toBe(false);
});

test("a Greenhouse job is applied by the app, like Workday", async () => {
  const { applyKind, appliesHere } = await import("./apply");
  const gh = { ...CARD_92, job: { ...CARD_92.job, portal: "naukri", external_kind: "greenhouse", external_url: "https://job-boards.greenhouse.io/capco/jobs/1" } };
  expect(applyKind(gh)).toBe("workday");
  expect(appliesHere(gh)).toBe(true);
});
