/** The match score as a ring: a single chalk stroke on a hairline track (the score is not a status, so no colour). */
export function MatchRing({ score, size = 38 }: { score: number; size?: number }) {
  const r = 18;
  const c = 2 * Math.PI * r;
  const pct = Math.max(0, Math.min(100, Math.round(score)));
  return (
    <svg className="ring" width={size} height={size} viewBox="0 0 44 44" role="img" aria-label={`Match ${pct}%`}>
      <circle cx="22" cy="22" r={r} fill="none" stroke="var(--line)" strokeWidth="1.5" />
      <circle cx="22" cy="22" r={r} fill="none" stroke="var(--text)" strokeWidth="2" strokeLinecap="round" strokeDasharray={`${(c * pct) / 100} ${c}`} transform="rotate(-90 22 22)" className="ring-fill" />
      <text x="22" y="26.5" textAnchor="middle" fontSize="13" fontWeight="550" fill="var(--text)" className="ring-n">{pct}</text>
    </svg>
  );
}
