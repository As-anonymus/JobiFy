import type { ReactNode } from "react";
import { useSegInd } from "./useSegInd";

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
  const ind = useSegInd<HTMLDivElement>();
  return (
    <div className="seg" role="group" aria-label={label} ref={ind}>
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

/** The track of a hand-built segmented control (buttons with class "on" / aria-pressed), with the sliding block. */
export function SegBox({ label, children }: { label: string; children: ReactNode }) {
  const ind = useSegInd<HTMLDivElement>();
  return (
    <div className="seg" role="group" aria-label={label} ref={ind}>
      {children}
    </div>
  );
}
