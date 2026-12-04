import { expect, test } from "vitest";
import { mockFetch } from "./setup";

test("mockFetch records calls and 404s unmatched method+path", async () => {
  const calls = mockFetch({ "/api/a?x=1": { ok: 1 }, "POST /api/b": [201, { id: 1 }], "/api/c": 204 });
  expect((await fetch("/api/a?x=1")).status).toBe(200);
  expect((await fetch("/api/a?x=1", { method: "POST", body: "{}" })).status).toBe(404);
  const created = await fetch("/api/b", { method: "POST", body: JSON.stringify({ n: 1 }) });
  expect(created.status).toBe(201);
  expect(await created.json()).toEqual({ id: 1 });
  expect((await fetch("/api/c")).status).toBe(204);
  expect((await fetch("/api/nope")).status).toBe(404);
  expect(calls).toContainEqual(["POST", "/api/b", { n: 1 }]);
  expect(calls).toContainEqual(["GET", "/api/nope"]);
});

test("a two-element array body that is not a status pair is returned as JSON", async () => {
  mockFetch({ "/api/l": ["a", "b"], "/api/n": [1, 2] });
  expect(await (await fetch("/api/l")).json()).toEqual(["a", "b"]);
  expect((await fetch("/api/n")).status).toBe(200);
});
