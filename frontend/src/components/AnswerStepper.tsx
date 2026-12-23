import { useEffect, useRef, useState, type FormEvent } from "react";
import { apiSend } from "../api/client";
import type { AnswerSuggestion, PendingQuestion } from "../api/types";
import { isAnswered, QuestionInput, type AnswerValue } from "./QuestionInput";

/** Answers so far, keyed by question text. */
export type Answers = Record<string, AnswerValue>;

/** One item of the answers request body (`POST /api/applications/{id}/answers`). */
export interface QuestionAnswer {
  question: string;
  answer: AnswerValue;
  same_as?: number; // "Same as <saved answer>? Use it": the question joins that bank entry instead of a new one
  always?: boolean; // a common question: use this answer for every wording of it
}

const sameValue = (a: AnswerValue | undefined, b: AnswerValue) => JSON.stringify(a ?? "") === JSON.stringify(b);

/** A saved answer that probably means the same as this new question (by wording or, with the local
 * model, by meaning). Offered, never filled by itself: one tap uses it and the bank learns the wording. */
function SameAs({ question, value, onUse, always, onAlways }: {
  question: PendingQuestion;
  value: AnswerValue | undefined;
  onUse: (value: AnswerValue, entryId: number) => void;
  always: boolean;
  onAlways: (on: boolean) => void;
}) {
  const [hint, setHint] = useState<AnswerSuggestion>({});
  useEffect(() => {
    let live = true;
    setHint({});
    apiSend<AnswerSuggestion>("POST", "/api/answers/suggest", { text: question.text, kind: question.kind, options: question.options })
      .then((r) => live && setHint(r ?? {}))
      .catch(() => {}); // no suggestion is fine: the owner just answers
    return () => { live = false; };
  }, [question.text, question.kind, question.options]);
  const topic = hint.topic && (
    <label className="same-as xs always">
      <input type="checkbox" checked={always} onChange={(e) => onAlways(e.target.checked)} />
      <span>Use my answer whenever a form asks this: {hint.topic.label}</span>
    </label>
  );
  if (hint.entry_id === undefined || hint.value === undefined) return topic ?? null;
  const v = hint.value;
  const used = sameValue(value, v);
  return (
    <>
    <div className="same-as xs">
      <span className="muted">Same as “{hint.label}”?</span>{" "}
      <button type="button" className="link-btn" disabled={used} onClick={() => onUse(v, hint.entry_id as number)}>
        {used ? "Using it" : `Use ${Array.isArray(v) ? v.join(", ") : v}`}
      </button>
    </div>
    {topic}
    </>
  );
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
  const [sameAs, setSameAs] = useState<Record<string, { id: number; value: AnswerValue }>>({});
  const [always, setAlways] = useState<Record<string, boolean>>({});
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
    onSubmit(questions.map((x) => {
      const offered = sameAs[x.text];
      // Kept as offered: join that entry. Changed afterwards: saved as the owner's own answer.
      return {
        question: x.text, answer: answers[x.text],
        ...(offered && sameValue(answers[x.text], offered.value) ? { same_as: offered.id } : {}),
        ...(always[x.text] ? { always: true } : {}),
      };
    }))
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
          <>
            <QuestionInput key={q.text} question={q} value={answers[q.text]} onChange={(v) => setAnswers({ ...answers, [q.text]: v })} />
            <SameAs question={q} value={answers[q.text]} always={always[q.text] ?? false}
              onAlways={(on) => setAlways({ ...always, [q.text]: on })} onUse={(v, id) => {
              setAnswers({ ...answers, [q.text]: v });
              setSameAs({ ...sameAs, [q.text]: { id, value: v } });
            }} />
          </>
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
