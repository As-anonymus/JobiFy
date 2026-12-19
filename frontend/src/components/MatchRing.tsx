/** The match score as a small mono badge, toned by band: 90+ emerald, 80+ indigo, below that amber. */
export function scoreTone(score: number): "hi" | "mid" | "lo" {
  return score >= 90 ? "hi" : score >= 80 ? "mid" : "lo";
}

export function MatchRing({ score, size }: { score: number; size?: "lg" | number }) {
  const pct = Math.max(0, Math.min(100, Math.round(score)));
  return (
    <span className={`ring score-b s-${scoreTone(pct)}${size === "lg" ? " lg" : ""}`} role="img" aria-label={`Match ${pct}%`}>
      {pct}
    </span>
  );
}
