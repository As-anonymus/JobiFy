import type { PendingQuestion } from "../api/types";

export type AnswerValue = string | string[];

export const hasValue = (v: AnswerValue | undefined): boolean =>
  Array.isArray(v) ? v.length > 0 : (v ?? "").trim() !== "";

// Round 7: a site's date field is answered with a picker of its granularity, saved as ISO
// (YYYY-MM-DD, YYYY-MM, or YYYY) so the Mac can type it into the widget.
export type DateGranularity = "date" | "month" | "year";
const ISO: Record<DateGranularity, RegExp> = { date: /^\d{4}-\d{2}-\d{2}$/, month: /^\d{4}-\d{2}$/, year: /^\d{4}$/ };

export const granularityOf = (q: PendingQuestion): DateGranularity | null => {
  if (q.kind !== "date") return null;
  const g = q.options[0];
  return g === "month" || g === "year" ? g : "date";
};

/** A complete answer: any value for most questions; an ISO date of the right shape for dates. */
export const isAnswered = (q: PendingQuestion, v: AnswerValue | undefined): boolean => {
  const g = granularityOf(q);
  return g ? typeof v === "string" && ISO[g].test(v) : hasValue(v);
};

export function DateInput({ granularity, label, value, onChange }: {
  granularity: DateGranularity;
  label: string;
  value: string;
  onChange: (v: string) => void;
}) {
  if (granularity === "year") {
    return (
      <input className="search" type="text" inputMode="numeric" pattern="[0-9]{4}" placeholder="YYYY" aria-label={label}
        value={value} onChange={(e) => onChange(e.target.value.replace(/\D/g, "").slice(0, 4))} />
    );
  }
  return <input className="search" type={granularity} aria-label={label} value={value} onChange={(e) => onChange(e.target.value)} />;
}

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
  const granularity = granularityOf(question);
  if (granularity) {
    return (
      <div>
        <div className="sm"><b>{text}</b></div>
        <DateInput granularity={granularity} label={text} value={typeof value === "string" ? value : ""} onChange={onChange} />
      </div>
    );
  }
  // A choice without options (the portal did not send them) is answered as text.
  const pick = (kind === "choice" || kind === "multi") && options.length > 0;
  return (
    <div>
      <div className="sm"><b>{text}</b></div>
      {pick ? (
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
