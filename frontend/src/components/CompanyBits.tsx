import type { CompanyBrief } from "../api/types";

/** Colour of a company rating: green from 4.0, amber from 3.0, red below. */
export function ratingTone(rating: number): "ok" | "warn" | "bad" {
  return rating >= 4 ? "ok" : rating >= 3 ? "warn" : "bad";
}

/** 1234 → "1.2k", 12000 → "12k". */
export function shortCount(n: number): string {
  if (n < 1000) return String(n);
  const k = n / 1000;
  return `${k < 10 ? Math.round(k * 10) / 10 : Math.round(k)}k`;
}

/** "★ 3.9 (12k)" in its tone; nothing without a rating. */
export function RatingBadge({ company }: { company?: CompanyBrief | null }) {
  const r = company?.rating;
  if (r == null) return null;
  const count = company?.rating_count;
  const label = `Rated ${r.toFixed(1)} out of 5${count != null ? ` from ${count} reviews` : ""}`;
  return (
    <span className={`rating r-${ratingTone(r)}`} aria-label={label} title={label}>
      <span aria-hidden="true"><span className="star">★</span> {r.toFixed(1)}{count != null ? <span className="cnt"> ({shortCount(count)})</span> : null}</span>
    </span>
  );
}

/** The company's tags as a chip row (up to `max`); nothing when it has none. */
export function CompanyTags({ company, max = 3 }: { company?: CompanyBrief | null; max?: number }) {
  const tags = (company?.tags ?? []).slice(0, max);
  if (!tags.length) return null;
  return (
    <ul className="jc-tags" aria-label="Company tags">
      {tags.map((t) => <li key={t} className="chip c-co">{t}</li>)}
    </ul>
  );
}
