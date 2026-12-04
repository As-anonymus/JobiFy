import { expect, test } from "vitest";
import { ApiError, apiSend } from "./client";
import { mockFetch } from "../test/setup";

test("string detail becomes the message", async () => {
  mockFetch({ "PUT /x": [422, { detail: "bad range" }] });
  await expect(apiSend("PUT", "/x", {})).rejects.toThrow("bad range");
});

test("list detail is joined with field names", async () => {
  mockFetch({
    "PUT /x": [
      422,
      {
        detail: [
          { loc: ["body", "keywords"], msg: "Value error, at least one keyword is required" },
          { loc: ["body", "min_score"], msg: "Input should be less than or equal to 100" },
        ],
      },
    ],
  });
  const err = await apiSend("PUT", "/x", {}).catch((e: unknown) => e) as ApiError;
  expect(err).toBeInstanceOf(ApiError);
  expect(err.message).toBe(
    "keywords: Value error, at least one keyword is required; min_score: Input should be less than or equal to 100",
  );
});
