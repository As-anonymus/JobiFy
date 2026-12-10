export interface SegmentedOption<T extends string> {
  value: T;
  label: string;
  count?: number;
}

/** A row of mutually exclusive buttons; the chosen one has aria-pressed. */
export function Segmented<T extends string>({
  options,
  value,
  onChange,
  label,
}: {
  options: SegmentedOption<T>[];
  value: T;
  onChange: (value: T) => void;
  label?: string;
}) {
  return (
    <div className="seg" role="group" aria-label={label}>
      {options.map((o) => {
        const on = o.value === value;
        return (
          <button key={o.value} type="button" className={on ? "on" : ""} aria-pressed={on} onClick={() => onChange(o.value)}>
            {o.label}
            {o.count !== undefined && <> <span className="n">{o.count}</span></>}
          </button>
        );
      })}
    </div>
  );
}
