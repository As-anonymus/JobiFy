import { useId, useRef, useState } from "react";

interface Props {
  label: string;
  value: string[];
  onChange: (tags: string[]) => void;
}

/** Type then Enter (or comma) to add; × removes. Trims, ignores blanks and case-insensitive duplicates. */
export function TagInput({ label, value, onChange }: Props) {
  const id = useId();
  const [draft, setDraft] = useState("");
  const input = useRef<HTMLInputElement>(null);

  const add = (raw: string) => {
    const tag = raw.trim();
    setDraft("");
    if (!tag || value.some((t) => t.toLowerCase() === tag.toLowerCase())) return;
    onChange([...value, tag]);
  };

  return (
    <div className="field">
      <label className="k" htmlFor={id}>{label}</label>
      {/* Tags sit inside the field box, iOS-token style; a tap on the box focuses the text input. */}
      <div className="tagbox" onClick={(e) => e.target === e.currentTarget && input.current?.focus()}>
        {value.map((t) => (
          <span key={t} className="chip c-acc">
            {t}
            <button type="button" aria-label={`Remove ${t}`} onClick={() => onChange(value.filter((x) => x !== t))}>
              ×
            </button>
          </span>
        ))}
        <input
          ref={input}
          id={id}
          value={draft}
          onChange={(e) => {
            const v = e.target.value;
            if (v.includes(",")) {
              const parts = v.split(",");
              const rest = parts.pop() ?? "";
              let next = value;
              for (const p of parts) {
                const tag = p.trim();
                if (tag && !next.some((t) => t.toLowerCase() === tag.toLowerCase())) next = [...next, tag];
              }
              onChange(next);
              setDraft(rest);
            } else setDraft(v);
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              add(draft);
            }
          }}
          onBlur={() => add(draft)}
        />
      </div>
    </div>
  );
}
