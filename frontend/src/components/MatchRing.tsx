import { useId } from "react";

/** The match score as a ring with a gradient stroke. */
export function MatchRing({ score, size = 44 }: { score: number; size?: number }) {
  const id = useId();
  const r = 18;
  const c = 2 * Math.PI * r;
  const pct = Math.max(0, Math.min(100, Math.round(score)));
  return (
    <svg className="ring" width={size} height={size} viewBox="0 0 44 44" role="img" aria-label={`Match ${pct}%`}>
      <defs>
        <linearGradient id={id} x1="0" x2="1" y1="0" y2="1">
          <stop offset="0" stopColor="var(--accent)" />
          <stop offset="1" stopColor="var(--violet)" />
        </linearGradient>
      </defs>
      <circle cx="22" cy="22" r={r} fill="none" stroke="var(--line)" strokeWidth="4" />
      <circle cx="22" cy="22" r={r} fill="none" stroke={`url(#${id})`} strokeWidth="4" strokeLinecap="round" strokeDasharray={`${(c * pct) / 100} ${c}`} transform="rotate(-90 22 22)" className="ring-fill" />
      <text x="22" y="26" textAnchor="middle" fontSize="12" fontWeight="700" fill="var(--text)">{pct}</text>
    </svg>
  );
}
