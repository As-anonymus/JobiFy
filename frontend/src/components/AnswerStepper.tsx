import { useEffect, useRef, useState, type FormEvent } from "react";
import type { PendingQuestion } from "../api/types";
import { isAnswered, QuestionInput, type AnswerValue } from "./QuestionInput";

/** Answers so far, keyed by question text. */
export type Answers = Record<string, AnswerValue>;

/** One item of the answers request body (`POST /api/applications/{id}/answers`). */
export interface QuestionAnswer {
  question: string;
  answer: AnswerValue;
}

/**
 * The portal's pending questions, one per step ("2 of 5") with the right input for each. Next waits for a
 * valid answer (`isAnswered`, so dates need their ISO shape); Back keeps every answer. The last step's
 * **Save & apply** sends all answers together, in question order, once: it stays disabled until `onSubmit`'s
 * promise settles, and a rejection (the caller shows the error) leaves the answers in place to try again.
 * A caller that passes `answers` / `onAnswersChange` holds them, so closing and reopening the stepper keeps
 * them; it then reopens at the first unanswered question.
 */
export function AnswerStepper({ questions, answers: held, onAnswersChange, onSubmit }: {
  questions: PendingQuestion[];
  answers?: Answers;
  onAnswersChange?: (answers: Answers) => void;
  onSubmit: (answers: QuestionAnswer[]) => Promise<unknown>;
}) {
  const [own, setOwn] = useState<Answers>({});
  const answers = held ?? own;
  const setAnswers = onAnswersChange ?? setOwn;
  const [step, setStep] = useState(() => {
    const open = questions.findIndex((x) => !isAnswered(x, answers[x.text]));
    return open < 0 ? Math.max(0, questions.length - 1) : open;
  });
  const [busy, setBusy] = useState(false);
  const inFlight = useRef(false); // set at once, so a double tap cannot send twice before a re-render
  const body = useRef<HTMLDivElement>(null);
  const moved = useRef(false);

  // After Next or Back, put focus on the new question's input (not on first show: the sheet takes it then).
  useEffect(() => {
    if (moved.current) body.current?.querySelector<HTMLElement>("input, button")?.focus();
  }, [step]);

  const total = questions.length;
  const q: PendingQuestion | undefined = questions[step];
  const last = step >= total - 1;
  const valid = !q || isAnswered(q, answers[q.text]);

  const go = (to: number) => {
    moved.current = true;
    setStep(to);
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!valid) return;
    if (!last) return go(step + 1);
    if (inFlight.current || !questions.every((x) => isAnswered(x, answers[x.text]))) return;
    inFlight.current = true;
    setBusy(true);
    onSubmit(questions.map((x) => ({ question: x.text, answer: answers[x.text] })))
      .catch(() => {}) // the caller reports the error; the answers stay for another try
      .finally(() => {
        inFlight.current = false;
        setBusy(false);
      });
  };

  return (
    <form className="stepper" onSubmit={submit}>
      {total > 0 && <div className="t-meta step-count" aria-live="polite">{`${step + 1} of ${total}`}</div>}
      <div ref={body} className="step-q">
        {q ? (
          <QuestionInput key={q.text} question={q} value={answers[q.text]} onChange={(v) => setAnswers({ ...answers, [q.text]: v })} />
        ) : (
          <p className="muted">No questions left to answer.</p>
        )}
      </div>
      <div className="t-meta">Saved to your answer bank</div>
      <div className="btns">
        <button type="button" className="btn sec" disabled={step === 0 || busy} onClick={() => go(step - 1)}>Back</button>
        <button type="submit" className="btn pri" disabled={!valid || busy}>{last ? "Save & apply" : "Next"}</button>
      </div>
    </form>
  );
}
