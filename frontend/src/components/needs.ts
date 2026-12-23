import type { ApplicationCard } from "../api/types";

/** What a job waiting for the owner is called, and why: the same words on Home, Review and the job page.
 * "Needs answer" only when there is a question to answer; otherwise something else stopped it. */
type Waiting = Pick<ApplicationCard, "pending_questions" | "last_error">;

export const hasQuestions = (c: Waiting): boolean => c.pending_questions.length > 0;
export const needsLabel = (c: Waiting): string => (hasQuestions(c) ? "Needs answer" : "Needs you");

/** "2 questions", the reason it stopped, or both. */
export function needsWhy(c: Waiting): string {
  const n = c.pending_questions.length;
  const count = n === 0 ? "" : n === 1 ? "1 question" : `${n} questions`;
  return [count, c.last_error].filter(Boolean).join(" · ") || "Stopped before it was finished";
}
