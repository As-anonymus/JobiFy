import type { PendingQuestion } from "../api/types";

export type AnswerValue = string | string[];

export const hasValue = (v: AnswerValue | undefined): boolean =>
  Array.isArray(v) ? v.length > 0 : (v ?? "").trim() !== "";

export function QuestionInput({
  question,
  value,
  onChange,
}: {
  question: PendingQuestion;
  value: AnswerValue | undefined;
  onChange: (v: AnswerValue) => void;
}) {
  const { kind, options, text } = question;
  return (
    <div style={{ marginTop: 10 }}>
      <div className="sm"><b>{text}</b></div>
      {kind === "choice" || kind === "multi" ? (
        <div className="pills" role="group" aria-label={text}>
          {options.map((o) => {
            const chosen = kind === "multi" ? Array.isArray(value) && value.includes(o) : value === o;
            return (
              <button
                key={o}
                type="button"
                aria-pressed={chosen}
                onClick={() => {
                  if (kind === "choice") return onChange(o);
                  const cur = Array.isArray(value) ? value : [];
                  onChange(chosen ? cur.filter((x) => x !== o) : [...cur, o]);
                }}
              >
                {o}
              </button>
            );
          })}
        </div>
      ) : (
        <input
          className="search"
          type={kind === "number" ? "number" : "text"}
          inputMode={kind === "number" ? "decimal" : undefined}
          aria-label={text}
          value={typeof value === "string" ? value : ""}
          onChange={(e) => onChange(e.target.value)}
        />
      )}
    </div>
  );
}
