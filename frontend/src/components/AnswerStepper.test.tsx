import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";
import type { PendingQuestion } from "../api/types";
import { AnswerStepper, type Answers, type QuestionAnswer } from "./AnswerStepper";

const QS: PendingQuestion[] = [
  { text: "Notice period?", kind: "choice", options: ["Immediate", "30 days", "60 days"] },
  { text: "Expected CTC (LPA)", kind: "number", options: [] },
  { text: "Skills?", kind: "multi", options: ["Go", "Python"] },
];

const btn = (name: string) => screen.getByRole("button", { name });

describe("AnswerStepper", () => {
  test("stepper validates, keeps answers on back, submits once", async () => {
    // The request never settles, so the stepper stays pending.
    const onSubmit = vi.fn(() => new Promise<void>(() => {}));
    render(<AnswerStepper questions={QS} onSubmit={onSubmit} />);
    expect(screen.getByText("1 of 3")).toBeInTheDocument();
    expect(screen.getByText("Notice period?")).toBeInTheDocument();
    expect(screen.queryByText("Expected CTC (LPA)")).toBeNull(); // one question per step
    expect(btn("Back")).toBeDisabled();
    expect(btn("Next")).toBeDisabled();
    await userEvent.click(btn("30 days"));
    expect(btn("Next")).toBeEnabled();
    await userEvent.click(btn("Next"));

    expect(screen.getByText("2 of 3")).toBeInTheDocument();
    expect(btn("Next")).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Expected CTC (LPA)"), "  ");
    expect(btn("Next")).toBeDisabled(); // blank is not an answer
    await userEvent.clear(screen.getByLabelText("Expected CTC (LPA)"));
    await userEvent.type(screen.getByLabelText("Expected CTC (LPA)"), "40");
    await userEvent.click(btn("Back"));

    expect(screen.getByText("1 of 3")).toBeInTheDocument();
    expect(btn("30 days")).toHaveAttribute("aria-pressed", "true");
    await userEvent.click(btn("Next"));
    expect(screen.getByLabelText("Expected CTC (LPA)")).toHaveValue(40);
    await userEvent.click(btn("Next"));

    expect(screen.getByText("3 of 3")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Next" })).toBeNull();
    const save = btn("Save & apply");
    expect(save).toBeDisabled();
    await userEvent.click(btn("Python"));
    await userEvent.click(btn("Go"));
    expect(save).toBeEnabled();
    await userEvent.dblClick(save);
    expect(onSubmit).toHaveBeenCalledTimes(1);
    // Every answer, in question order.
    expect(onSubmit).toHaveBeenCalledWith([
      { question: "Notice period?", answer: "30 days" },
      { question: "Expected CTC (LPA)", answer: "40" },
      { question: "Skills?", answer: ["Python", "Go"] },
    ] satisfies QuestionAnswer[]);
    expect(save).toBeDisabled(); // while the request is pending
    expect(btn("Back")).toBeDisabled();
  });

  test("a failed submit can be sent again", async () => {
    const onSubmit = vi.fn().mockRejectedValueOnce(new Error("422")).mockResolvedValueOnce(undefined);
    render(<AnswerStepper questions={[QS[1]]} onSubmit={onSubmit} />);
    await userEvent.type(screen.getByLabelText("Expected CTC (LPA)"), "40");
    await userEvent.click(btn("Save & apply"));
    await waitFor(() => expect(btn("Save & apply")).toBeEnabled());
    expect(screen.getByLabelText("Expected CTC (LPA)")).toHaveValue(40); // answers kept
    await userEvent.click(btn("Save & apply"));
    expect(onSubmit).toHaveBeenCalledTimes(2);
  });

  test("held answers survive unmounting and reopen at the first unanswered question", async () => {
    let held: Answers = {};
    const keep = (a: Answers) => {
      held = a;
      rerender(<AnswerStepper questions={QS} answers={held} onAnswersChange={keep} onSubmit={vi.fn(async () => {})} />);
    };
    const { rerender, unmount } = render(<AnswerStepper questions={QS} answers={held} onAnswersChange={keep} onSubmit={vi.fn(async () => {})} />);
    await userEvent.click(btn("30 days"));
    await userEvent.click(btn("Next"));
    await userEvent.type(screen.getByLabelText("Expected CTC (LPA)"), "40");
    unmount();
    render(<AnswerStepper questions={QS} answers={held} onAnswersChange={keep} onSubmit={vi.fn(async () => {})} />);
    expect(screen.getByText("3 of 3")).toBeInTheDocument();
    await userEvent.click(btn("Back"));
    expect(screen.getByLabelText("Expected CTC (LPA)")).toHaveValue(40);
  });

  test("Enter moves to the next question", async () => {
    render(<AnswerStepper questions={QS.slice(1)} onSubmit={vi.fn(async () => {})} />);
    await userEvent.type(screen.getByLabelText("Expected CTC (LPA)"), "40{Enter}");
    expect(screen.getByText("2 of 2")).toBeInTheDocument();
  });

  test("date question uses month picker in stepper", async () => {
    const onSubmit = vi.fn(async () => {});
    const qs: PendingQuestion[] = [
      { text: "Work Experience — From", kind: "date", options: ["month"] },
      { text: "Education — To", kind: "date", options: ["year"] },
    ];
    render(<AnswerStepper questions={qs} onSubmit={onSubmit} />);
    const month = screen.getByLabelText("Work Experience — From") as HTMLInputElement;
    expect(month.type).toBe("month");
    fireEvent.change(month, { target: { value: "2023" } });
    expect(btn("Next")).toBeDisabled(); // not YYYY-MM
    fireEvent.change(month, { target: { value: "2023-07" } });
    await userEvent.click(btn("Next"));
    const year = screen.getByLabelText("Education — To") as HTMLInputElement;
    expect(year.inputMode).toBe("numeric");
    await userEvent.type(year, "201");
    expect(btn("Save & apply")).toBeDisabled(); // a year needs four digits
    await userEvent.type(year, "5");
    await userEvent.click(btn("Save & apply"));
    expect(onSubmit).toHaveBeenCalledWith([
      { question: "Work Experience — From", answer: "2023-07" },
      { question: "Education — To", answer: "2015" },
    ]);
  });
});

describe("Same as a saved answer", () => {
  const Q: PendingQuestion[] = [{ text: "Total years of Python work", kind: "choice", options: ["0-2", "2.5-4", "5+"] }];
  const withSuggestion = (body: unknown) =>
    vi.spyOn(globalThis, "fetch").mockImplementation(async () => new Response(JSON.stringify(body), { status: 200 }));

  test("one tap uses the saved answer and sends same_as with it", async () => {
    const spy = withSuggestion({ entry_id: 7, label: "Years in Python", value: "2.5-4", how: "meaning" });
    const onSubmit = vi.fn().mockResolvedValue(undefined);
    render(<AnswerStepper questions={Q} onSubmit={onSubmit} />);
    expect(await screen.findByText("Same as “Years in Python”?")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Use 2.5-4" }));
    await userEvent.click(screen.getByRole("button", { name: "Save & apply" }));
    expect(onSubmit).toHaveBeenCalledWith([{ question: "Total years of Python work", answer: "2.5-4", same_as: 7 }]);
    spy.mockRestore();
  });

  test("an answer changed after Use is saved as the owner's own (no same_as)", async () => {
    const spy = withSuggestion({ entry_id: 7, label: "Years in Python", value: "2.5-4", how: "meaning" });
    const onSubmit = vi.fn().mockResolvedValue(undefined);
    render(<AnswerStepper questions={Q} onSubmit={onSubmit} />);
    await userEvent.click(await screen.findByRole("button", { name: "Use 2.5-4" }));
    await userEvent.click(screen.getByRole("button", { name: "5+" }));
    await userEvent.click(screen.getByRole("button", { name: "Save & apply" }));
    expect(onSubmit).toHaveBeenCalledWith([{ question: "Total years of Python work", answer: "5+" }]);
    spy.mockRestore();
  });

  test("a common question can be answered once for every wording", async () => {
    const spy = withSuggestion({ topic: { key: "adult", label: "Are you at least 18?" } });
    const onSubmit = vi.fn().mockResolvedValue(undefined);
    render(<AnswerStepper questions={[{ text: "Are you 18 or older?", kind: "choice", options: ["Yes", "No"] }]} onSubmit={onSubmit} />);
    const box = await screen.findByRole("checkbox", { name: /whenever a form asks this: Are you at least 18\?/ });
    expect(box).not.toBeChecked();
    await userEvent.click(box);
    await userEvent.click(screen.getByRole("button", { name: "Yes" }));
    await userEvent.click(screen.getByRole("button", { name: "Save & apply" }));
    expect(onSubmit).toHaveBeenCalledWith([{ question: "Are you 18 or older?", answer: "Yes", always: true }]);
    spy.mockRestore();
  });

  test("no suggestion shows nothing", async () => {
    const spy = withSuggestion({});
    render(<AnswerStepper questions={Q} onSubmit={vi.fn()} />);
    await waitFor(() => expect(spy).toHaveBeenCalled());
    expect(screen.queryByText(/Same as/)).not.toBeInTheDocument();
    spy.mockRestore();
  });
});
