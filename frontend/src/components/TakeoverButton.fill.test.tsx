import { expect, test } from "vitest";
import type { ApplicationCard } from "../api/types";
import { fillsForm } from "./TakeoverButton";

const card = (over: object) => ({ can_takeover: true, status: "matched", effort: "form", ...over }) as ApplicationCard;

test("only a waiting company-site form is offered for filling", () => {
  expect(fillsForm(card({}))).toBe(true);
  expect(fillsForm(card({ effort: "account" }))).toBe(true);
  expect(fillsForm(card({ effort: "hand" }))).toBe(false);
  expect(fillsForm(card({ status: "failed" }))).toBe(false);
  expect(fillsForm(card({ can_takeover: false }))).toBe(false);
});
