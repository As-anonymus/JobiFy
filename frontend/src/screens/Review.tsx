import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Skeleton } from "../components/Skeleton";
import { useState, type ReactNode } from "react";
import { apiGet, apiSend } from "../api/client";
import { appliesHere, applyKind } from "../api/apply";
import { chipLabel, nextScanLabel, relativeTime, siteLabel } from "../api/format";
import { freshHome, queuedMessage } from "../api/queued";
import type { ApplicationCard, Home, Review as ReviewData } from "../api/types";
import { postingUrl, ReviewCard } from "../components/JobCard";
import { AnswerStepper, type Answers, type QuestionAnswer } from "../components/AnswerStepper";
import { InviteActions } from "../components/InviteActions";
import { hasQuestions, needsWhy } from "../components/needs";
import { Segmented } from "../components/Segmented";
import { Sheet } from "../components/Sheet";
import { fillsForm, TakeoverButton } from "../components/TakeoverButton";
import { SaveButton } from "../components/SaveButton";
import { useCollapseExit } from "../components/useCollapseExit";
import { useToast } from "../components/ToastHost";
import { useScrollMemory, useUrlParams, useUrlText } from "../hooks";

type Action = "skip" | "mark-applied" | "apply";

/** A needs-answer card's buttons: the answers go in a sheet, one question per step. */
function NeedsAnswer({ card, busy, onAnswer, onAction }: { card: ApplicationCard; busy: boolean; onAnswer: () => void; onAction: (action: Action) => void }) {
  return (
    <div className="btns">
      <button type="button" className="btn" disabled={busy} onClick={() => onAction("skip")}>Skip</button>
      <button type="button" className="btn" disabled={busy} onClick={() => onAction("mark-applied")}>Mark applied</button>
      <TakeoverButton card={card} className="btn" />
      {hasQuestions(card) ? (
        <button type="button" className="btn pri" disabled={busy} onClick={onAnswer}>Answer questions</button>
      ) : (
        // Finished by hand with no confirmation seen: nothing to answer. Mark applied if it went through.
        <button type="button" className="btn pri" disabled={busy} onClick={() => onAction("apply")}>Apply again</button>
      )}
    </div>
  );
}

/** "Looks like the same job you applied to on LinkedIn": shown instead of auto-applying a twin. */
export function twinNote(c: ApplicationCard): string | undefined {
  const t = c.duplicate_of;
  if (!t) return undefined;
  const did = t.status === "queued" ? "queued" : ["applied", "interview", "offer", "rejected"].includes(t.status) ? "applied to" : "started";
  return `Looks like the same job you ${did} on ${t.site} (“${t.title}”)`;
}

const SEGMENTS = ["ready", "needs_answer", "saved", "skipped"] as const;
type Segment = (typeof SEGMENTS)[number];
type Lists = Record<Segment, ApplicationCard[]>;
interface Filters {
  source: string[]; // job.portal values
  found: string[]; // found_label values
  mode: string[];
  place: string[];
  posted: number | null;
  score: number | null;
  ctag: string[]; // company tags (any of)
  rating: number | null; // hide jobs rated below this; unrated jobs stay
}
type MultiKey = "source" | "found" | "mode" | "place" | "ctag";
const POSTED_DAYS = [1, 3, 7];
const SCORES = [60, 70, 80];
const RATINGS = [3, 3.5, 4];
const TOP_PLACES = 8;
const PORTAL_LABELS: Record<string, string> = {
  naukri: "Naukri",
  workday: "Workday",
  greenhouse: "Greenhouse",
  instahyre: "Instahyre",
  linkedin: "LinkedIn",
  careers: "Company careers",
  linkedin_posts: "LinkedIn posts",
  indeed: "Indeed",
};
const portalLabel = (p: string) => PORTAL_LABELS[p] ?? chipLabel(p);
const csv = (v: string | null) => (v ? v.split(",").map((x) => x.trim()).filter(Boolean) : []);
const MODE_ORDER = ["remote", "hybrid", "office"];
const DAY_MS = 86_400_000;
/** Review's skip, mark-applied and apply, so settling can tell whether another is still in flight. */
const ACT_KEY = ["review-act"];

/** Places by number of cards they appear in (most first, ties keep first-seen order). */
function placesByCount(cards: ApplicationCard[]): string[] {
  const names = new Map<string, string>();
  const counts = new Map<string, number>();
  for (const c of cards) {
    const here = new Set<string>();
    for (const part of c.job.location_text.split(/[,/]/)) {
      const p = part.trim();
      if (!p) continue;
      const k = p.toLowerCase();
      if (!names.has(k)) names.set(k, p);
      here.add(k);
    }
    for (const k of here) counts.set(k, (counts.get(k) ?? 0) + 1);
  }
  return [...names.keys()].sort((a, b) => counts.get(b)! - counts.get(a)!).map((k) => names.get(k)!);
}

/** Case-insensitive search over title, company and skills (the job's and the matched ones); within a
 * filter group any chosen value matches, and every group must match. */
function matches(c: ApplicationCard, query: string, f: Filters): boolean {
  const q = query.trim().toLowerCase();
  const hay = [c.job.title, c.job.company, ...(c.job.skills ?? []), ...c.matched_keywords];
  if (q && !hay.some((s) => s.toLowerCase().includes(q))) return false;
  if (f.source.length && !f.source.includes(c.job.portal)) return false;
  if (f.found.length && !f.found.includes(c.found_label)) return false;
  if (f.mode.length && !(c.job.work_mode && f.mode.includes(c.job.work_mode))) return false;
  if (f.place.length) {
    const loc = c.job.location_text.toLowerCase();
    if (!f.place.some((p) => loc.includes(p.toLowerCase()))) return false;
  }
  if (f.score !== null && !(c.score >= f.score)) return false;
  if (f.ctag.length && !(c.company?.tags ?? []).some((t) => f.ctag.includes(t))) return false;
  const rating = c.company?.rating;
  if (f.rating !== null && rating != null && rating < f.rating) return false;
  if (f.posted !== null && !(c.job.posted_at && Date.now() - new Date(c.job.posted_at).getTime() <= f.posted * DAY_MS)) return false;
  return true;
}

type SortBy = "score" | "newest" | "fit" | "easy";
const SORT_KEY = "review.sort";
const EFFORT_ORDER = ["app", "form", "account", "hand"];
const postedMs = (c: ApplicationCard) => (c.job.posted_at ? Date.parse(c.job.posted_at) : -Infinity);

/** Best match: highest score, ties newest posted. Newest: latest posted, ties highest score.
 * Best fit: highest resume fit (no fit last), ties highest score. Easiest: what the app can apply to, then
 * plain forms, then sites wanting an account, then by hand; best match first within each. */
export function sortCards(list: ApplicationCard[], by: SortBy): ApplicationCard[] {
  const score = (a: ApplicationCard, b: ApplicationCard) => b.score - a.score;
  const posted = (a: ApplicationCard, b: ApplicationCard) => postedMs(b) - postedMs(a) || 0;
  const fit = (a: ApplicationCard, b: ApplicationCard) => (b.fit ?? -1) - (a.fit ?? -1);
  const effort = (c: ApplicationCard) => EFFORT_ORDER.indexOf(c.effort ?? "hand");
  if (by === "easy") return [...list].sort((a, b) => effort(a) - effort(b) || score(a, b) || posted(a, b));
  if (by === "fit") return [...list].sort((a, b) => fit(a, b) || score(a, b) || posted(a, b));
  return [...list].sort(by === "newest" ? (a, b) => posted(a, b) || score(a, b) : (a, b) => score(a, b) || posted(a, b));
}

function savedSort(): SortBy {
  try {
    const saved = localStorage.getItem(SORT_KEY);
    return saved === "newest" || saved === "fit" || saved === "easy" ? saved : "score";
  } catch {
    return "score";
  }
}

/** Puts `card` back in a list in score order (the server's primary sort). */
function insertByScore(list: ApplicationCard[], card: ApplicationCard): ApplicationCard[] {
  const rest = list.filter((c) => c.id !== card.id);
  const i = rest.findIndex((c) => c.score < card.score);
  return i < 0 ? [...rest, card] : [...rest.slice(0, i), card, ...rest.slice(i)];
}

function FilterChip({ on, onClick, children }: { on: boolean; onClick: () => void; children: ReactNode }) {
  return (
    <button type="button" className={`chip fchip${on ? " on" : ""}`} aria-pressed={on} onClick={onClick}>
      {on && <span aria-hidden="true">✓</span>}
      {children}
    </button>
  );
}

const ApplyIcon = () => (
  <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M22 2 11 13" />
    <path d="M22 2 15 22l-4-9-9-4 20-7z" />
  </svg>
);

/** The segment and filters live in the URL (`seg`, `source` (portals), `found`, `mode`, `place` as comma-separated
 * lists, `posted`, `score`; the search in `q`), so Back from a job returns to them. */
function useReviewState() {
  const [params, update] = useUrlParams();
  const s = params.get("seg");
  const seg: Segment = SEGMENTS.find((x) => x === s) ?? "ready";
  const days = Number(params.get("posted"));
  const minScore = Number(params.get("score"));
  const minRating = Number(params.get("rating"));
  const filters: Filters = {
    source: csv(params.get("source")),
    found: csv(params.get("found")),
    mode: csv(params.get("mode")),
    place: csv(params.get("place")),
    posted: POSTED_DAYS.includes(days) ? days : null,
    score: SCORES.includes(minScore) ? minScore : null,
    ctag: csv(params.get("ctag")),
    rating: RATINGS.includes(minRating) ? minRating : null,
  };
  const setSeg = (next: Segment) => update({ seg: next === "ready" ? null : next });
  const toggle = (key: MultiKey, value: string) => {
    const cur = filters[key];
    update({ [key]: (cur.includes(value) ? cur.filter((v) => v !== value) : [...cur, value]).join(",") || null });
  };
  const setOne = (key: "posted" | "score" | "rating", value: number) => update({ [key]: filters[key] === value ? null : String(value) });
  const clearAll = () => update({ source: null, found: null, mode: null, place: null, posted: null, score: null, ctag: null, rating: null });
  return { seg, setSeg, filters, toggle, setOne, clearAll, update };
}

export default function Review() {
  const qc = useQueryClient();
  const collapse = useCollapseExit<HTMLDivElement>();
  const { show } = useToast();
  const { seg, setSeg, filters, toggle, setOne, clearAll } = useReviewState();
  const [sortBy, setSortBy] = useState<SortBy>(savedSort);
  const changeSort = (next: SortBy) => {
    setSortBy(next);
    try {
      localStorage.setItem(SORT_KEY, next);
    } catch {
      /* private mode: the choice lasts this visit */
    }
  };
  const [query, setQuery] = useUrlText("q");
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [placeQuery, setPlaceQuery] = useState("");
  const [menuFor, setMenuFor] = useState<number | null>(null);
  const [answerFor, setAnswerFor] = useState<number | null>(null);
  // Answers per card, kept while its sheet is closed and reopened.
  const [drafts, setDrafts] = useState<Record<number, Answers>>({});
  const review = useQuery({ queryKey: ["review"], queryFn: () => apiGet<ReviewData>("/api/review") });
  const scroll = useScrollMemory<HTMLDivElement>(!!review.data);
  const home = useQuery({ queryKey: ["home"], queryFn: () => apiGet<Home>("/api/home") });
  const fail = (e: unknown) => show({ text: e instanceof Error ? e.message : "Request failed" });

  const unskip = async (id: number) => {
    const card = await apiSend<ApplicationCard>("POST", `/api/applications/${id}/unskip`);
    // The server restores needs_answer when questions are still pending, else matched (New).
    const into: "ready" | "needs_answer" = card.status === "needs_answer" ? "needs_answer" : "ready";
    qc.setQueryData<ReviewData>(["review"], (prev) =>
      prev && { ...prev, [into]: insertByScore(prev[into], card), skipped: (prev.skipped ?? []).filter((c) => c.id !== id) },
    );
    qc.invalidateQueries({ queryKey: ["review"] });
    qc.invalidateQueries({ queryKey: ["home"] });
  };

  const act = useMutation({
    mutationKey: ACT_KEY,
    mutationFn: ({ id, action }: { id: number; action: Action }) =>
      apiSend<ApplicationCard>("POST", `/api/applications/${id}/${action}`),
    onMutate: async ({ id, action }) => {
      await qc.cancelQueries({ queryKey: ["review"] });
      const previous = qc.getQueryData<ReviewData>(["review"]);
      if (previous) {
        const moved = [...previous.ready, ...previous.needs_answer].find((c) => c.id === id);
        const skipped = previous.skipped ?? [];
        qc.setQueryData<ReviewData>(["review"], {
          ready: previous.ready.filter((c) => c.id !== id),
          needs_answer: previous.needs_answer.filter((c) => c.id !== id),
          skipped: action === "skip" && moved ? [{ ...moved, status: "skipped" }, ...skipped.filter((c) => c.id !== id)] : skipped,
          // Applied (or queued to apply): off the saved list; a skipped one stays saved.
          saved: action === "skip" ? previous.saved : (previous.saved ?? []).filter((c) => c.id !== id),
        });
      }
      return { previous };
    },
    onError: (e, _v, ctx) => {
      if (ctx?.previous) qc.setQueryData(["review"], ctx.previous);
      fail(e);
    },
    onSuccess: async (card, { id, action }) => {
      // The job's details and the Tracker show its new status.
      qc.invalidateQueries({ queryKey: ["application", String(id)] });
      qc.invalidateQueries({ queryKey: ["applications"] });
      if (action === "apply") {
        show({ text: queuedMessage(await freshHome(qc), card.job.portal) });
        return;
      }
      qc.invalidateQueries({ queryKey: ["home"] });
      if (action === "skip") {
        qc.setQueryData<ReviewData>(["review"], (prev) =>
          prev && { ...prev, skipped: (prev.skipped ?? []).map((c) => (c.id === id ? card : c)) },
        );
        show({ text: "Skipped", undo: () => unskip(id) });
      } else {
        show({ text: "Marked applied" });
      }
    },
    // Once the last action in flight settles, refetch: a failed action's rollback snapshot can predate
    // another action's success (a card skipped meanwhile would come back). Refetching while another
    // action is still in flight would undo its optimistic change, so that one refetches when it settles.
    onSettled: () => {
      if (qc.isMutating({ mutationKey: ACT_KEY }) === 1) qc.invalidateQueries({ queryKey: ["review"] });
    },
  });
  const saveAnswers = useMutation({
    mutationFn: ({ id, answers }: { id: number; answers: QuestionAnswer[] }) =>
      apiSend<ApplicationCard>("POST", `/api/applications/${id}/answers`, { answers }),
    onSuccess: async (card, { id }) => {
      setAnswerFor(null);
      setDrafts(({ [id]: _sent, ...rest }) => rest);
      qc.invalidateQueries({ queryKey: ["review"] });
      show({ text: queuedMessage(await freshHome(qc), card.job.portal) });
    },
    onError: fail,
  });

  if (review.isError) return <div className="screen"><p className="muted">{review.error instanceof Error ? review.error.message : "Failed to load"}</p></div>;
  if (!review.data) return <div className="screen"><Skeleton block lines={4} /></div>;

  const lists: Lists = { ready: review.data.ready, needs_answer: review.data.needs_answer, skipped: review.data.skipped ?? [], saved: review.data.saved ?? [] };
  const all = [...lists.ready, ...lists.needs_answer, ...lists.skipped];
  // Choices come from every list, so a chosen value stays visible (and clearable) in any segment.
  const sources = Object.keys(PORTAL_LABELS).filter((p) => all.some((c) => c.job.portal === p));
  for (const p of new Set(all.map((c) => c.job.portal))) if (p && !sources.includes(p)) sources.push(p);
  const founds = [...new Set(all.map((c) => c.found_label).filter(Boolean))];
  const modes = MODE_ORDER.filter((m) => all.some((c) => c.job.work_mode === m));
  const ctags = [...new Set([...all.flatMap((c) => c.company?.tags ?? []), ...filters.ctag])].sort();
  const anyRated = all.some((c) => c.company?.rating != null);
  // Places come from the segment on screen: the most common few, or every match for the search box.
  const allPlaces = placesByCount(lists[seg]);
  const pq = placeQuery.trim().toLowerCase();
  const places = pq ? allPlaces.filter((p) => p.toLowerCase().includes(pq)) : allPlaces.slice(0, TOP_PLACES);
  const activeChips: { key: string; label: string; remove: () => void }[] = [
    ...filters.source.map((v) => ({ key: `source:${v}`, label: portalLabel(v), remove: () => toggle("source", v) })),
    ...filters.found.map((v) => ({ key: `found:${v}`, label: v, remove: () => toggle("found", v) })),
    ...filters.mode.map((v) => ({ key: `mode:${v}`, label: chipLabel(v), remove: () => toggle("mode", v) })),
    ...filters.place.map((v) => ({ key: `place:${v}`, label: v, remove: () => toggle("place", v) })),
    ...(filters.posted !== null ? [{ key: "posted", label: `Posted ≤ ${filters.posted}d`, remove: () => setOne("posted", filters.posted!) }] : []),
    ...(filters.score !== null ? [{ key: "score", label: `Score ${filters.score}+`, remove: () => setOne("score", filters.score!) }] : []),
    ...filters.ctag.map((v) => ({ key: `ctag:${v}`, label: v, remove: () => toggle("ctag", v) })),
    ...(filters.rating !== null ? [{ key: "rating", label: `Hide ★ below ${filters.rating}`, remove: () => setOne("rating", filters.rating!) }] : []),
  ];
  const shown: Lists = {
    ready: sortCards(lists.ready.filter((c) => matches(c, query, filters)), sortBy),
    needs_answer: sortCards(lists.needs_answer.filter((c) => matches(c, query, filters)), sortBy),
    skipped: lists.skipped.filter((c) => matches(c, query, filters)),
    saved: lists.saved.filter((c) => matches(c, query, filters)),
  };
  const list = shown[seg];
  const menuCard = menuFor === null ? undefined : all.find((c) => c.id === menuFor);
  const answerCard = answerFor === null ? undefined : lists.needs_answer.find((c) => c.id === answerFor);
  const run = (id: number, action: Action) => {
    setMenuFor(null);
    act.mutate({ id, action });
  };

  const quickAction = (c: ApplicationCard) => {
    const kind = applyKind(c);
    if (appliesHere(c)) {
      return (
        <button type="button" className="icon-btn pri" aria-label="Apply" onClick={() => act.mutate({ id: c.id, action: "apply" })}>
          <ApplyIcon />
        </button>
      );
    }
    if (kind === "external") {
      return (
        <>
          <a className="icon-btn" aria-label={siteLabel(c.job.external_url ?? c.job.url)} href={c.job.external_url ?? c.job.url} target="_blank" rel="noopener noreferrer">
            <span aria-hidden="true">↗</span>
          </a>
        </>
      );
    }
    return null;
  };

  const empty =
    lists[seg].length > 0 ? (
      <div className="empty-filter">
        <p className="muted">No jobs match.</p>
        <button
          type="button"
          className="btn ter"
          onClick={() => {
            setQuery("");
            clearAll();
          }}
        >
          Clear filters
        </button>
      </div>
    ) : seg === "ready" ? (
      <p className="muted">All caught up. {nextScanLabel(home.data?.worker.portals ?? []).replace(/^./, (c) => c.toUpperCase())}</p>
    ) : (
      <p className="muted">{seg === "needs_answer" ? "Nothing needs an answer." : seg === "saved"
        ? "Nothing saved. Tap the bookmark on any job to keep it here until you apply." : "No skipped jobs."}</p>
    );

  return (
    <div className="screen review" ref={scroll.ref} onScroll={scroll.onScroll}>
      <div className="tr-head">
        <h2>Review</h2>
        {seg !== "skipped" && (
          <Segmented<SortBy>
            label="Sort jobs"
            value={sortBy}
            onChange={changeSort}
            options={[
              { value: "score", label: "Best match" },
              { value: "newest", label: "Newest" },
              { value: "fit", label: "Best fit" },
              { value: "easy", label: "Easiest" },
            ]}
          />
        )}
      </div>
      <div className="searchbox">
        <input
          type="search"
          className="search"
          aria-label="Search jobs"
          placeholder="Search title, company or skill"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        <button
          type="button"
          className={`fbtn${activeChips.length ? " on" : ""}`}
          aria-label={activeChips.length ? `Filters · ${activeChips.length}` : "Filters"}
          onClick={() => setFiltersOpen(true)}
        >
          <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true" fill="none" stroke="currentColor"
            strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <path d="M4 6h16M7 12h10M10 18h4" />
          </svg>
          {activeChips.length > 0 && <span className="fbadge" aria-hidden="true">{activeChips.length}</span>}
        </button>
      </div>
      <div className="frow">
        {activeChips.length > 0 && (
          <div className="fchips" role="group" aria-label="Active filters">
            {activeChips.map((a) => (
              <span key={a.key} className="chip achip">
                {a.label}
                <button type="button" aria-label={`Remove ${a.label}`} onClick={a.remove}>×</button>
              </span>
            ))}
          </div>
        )}
      </div>
      <Segmented<Segment>
        label="Review lists"
        value={seg}
        onChange={setSeg}
        options={[
          { value: "ready", label: "New", count: shown.ready.length },
          { value: "needs_answer", label: "Needs you", count: shown.needs_answer.length },
          { value: "saved", label: "Saved", count: shown.saved.length },
          { value: "skipped", label: "Skipped", count: shown.skipped.length },
        ]}
      />
      {list.length === 0 && empty}
      {list.length > 0 && <div className="jc-list" ref={collapse}>
      {list.map((c) => {
        const kind = applyKind(c);
        return (
          <ReviewCard
            key={c.id}
            card={c}
            rail={seg === "needs_answer" ? "needs" : seg === "skipped" ? "idle" : undefined}
            note={seg === "saved" ? `Saved ${relativeTime(c.saved_at ?? c.updated_at)} ago${c.status === "skipped" ? " · skipped" : ""}`
              : seg === "skipped" ? `${c.last_error?.startsWith("Job closed") ? "Closed by the employer" : "Skipped"} · ${relativeTime(c.updated_at)} ago`
              : c.status === "needs_answer" && c.last_error ? needsWhy(c) : twinNote(c)}
            action={seg === "skipped" ? null : <><SaveButton card={c} />{seg === "needs_answer" ? null : quickAction(c)}</>}
            onMore={c.status !== "skipped" || postingUrl(c) ? () => setMenuFor(c.id) : undefined}
          >
            {seg === "skipped" || seg === "saved" ? null : kind === "invite" ? (
              <InviteActions card={c} onSkip={() => run(c.id, "skip")} onMark={() => run(c.id, "mark-applied")} />
            ) : seg === "needs_answer" ? (
              <NeedsAnswer
                card={c}
                busy={saveAnswers.isPending && saveAnswers.variables?.id === c.id}
                onAnswer={() => setAnswerFor(c.id)}
                onAction={(action) => run(c.id, action)}
              />
            ) : null}
          </ReviewCard>
        );
      })}
      </div>}
      <Sheet open={filtersOpen} onClose={() => setFiltersOpen(false)} title="Filters">
        <div className="fsheet">
          {sources.length > 0 && (
            <div className="fgroup" role="group" aria-label="Source">
              {sources.map((v) => (
                <FilterChip key={v} on={filters.source.includes(v)} onClick={() => toggle("source", v)}>{portalLabel(v)}</FilterChip>
              ))}
            </div>
          )}
          {founds.length > 0 && (
            <div className="fgroup" role="group" aria-label="Found via">
              {founds.map((v) => (
                <FilterChip key={v} on={filters.found.includes(v)} onClick={() => toggle("found", v)}>{v}</FilterChip>
              ))}
            </div>
          )}
          {modes.length > 0 && (
            <div className="fgroup" role="group" aria-label="Work mode">
              {modes.map((v) => (
                <FilterChip key={v} on={filters.mode.includes(v)} onClick={() => toggle("mode", v)}>{chipLabel(v)}</FilterChip>
              ))}
            </div>
          )}
          {allPlaces.length > 0 && (
            <div className="fgroup" role="group" aria-label="Location">
              <input
                type="search"
                className="search"
                aria-label="Search places"
                placeholder="Search places"
                value={placeQuery}
                onChange={(e) => setPlaceQuery(e.target.value)}
              />
              {places.map((v) => (
                <FilterChip key={v} on={filters.place.some((x) => x.toLowerCase() === v.toLowerCase())} onClick={() => toggle("place", filters.place.find((x) => x.toLowerCase() === v.toLowerCase()) ?? v)}>{v}</FilterChip>
              ))}
              {places.length === 0 && <span className="muted">No places match.</span>}
            </div>
          )}
          <div className="fgroup" role="group" aria-label="Posted">
            {POSTED_DAYS.map((d) => (
              <FilterChip key={d} on={filters.posted === d} onClick={() => setOne("posted", d)}>{`Posted ≤ ${d}d`}</FilterChip>
            ))}
          </div>
          <div className="fgroup" role="group" aria-label="Min score">
            {SCORES.map((n) => (
              <FilterChip key={n} on={filters.score === n} onClick={() => setOne("score", n)}>{`${n}+`}</FilterChip>
            ))}
          </div>
          {ctags.length > 0 && (
            <div className="fgroup" role="group" aria-label="Company">
              {ctags.map((v) => (
                <FilterChip key={v} on={filters.ctag.includes(v)} onClick={() => toggle("ctag", v)}>{v}</FilterChip>
              ))}
            </div>
          )}
          {(anyRated || filters.rating !== null) && (
            <div className="fgroup" role="group" aria-label="Company rating">
              {RATINGS.map((n) => (
                <FilterChip key={n} on={filters.rating === n} onClick={() => setOne("rating", n)}>{`Hide ★ below ${n}`}</FilterChip>
              ))}
            </div>
          )}
          <div className="btns">
            <button type="button" className="btn sec" onClick={clearAll}>Clear all</button>
            <button type="button" className="btn pri" onClick={() => setFiltersOpen(false)}>{`Show ${list.length} jobs`}</button>
          </div>
        </div>
      </Sheet>
      <Sheet open={!!menuCard} onClose={() => setMenuFor(null)} title={menuCard?.job.title ?? ""}>
        {menuCard && (
          <div className="sheet">
            {menuCard.status !== "skipped" && (
              <button type="button" className="btn sec" onClick={() => run(menuCard.id, "skip")}>Skip</button>
            )}
            {postingUrl(menuCard) && (
              <a className="btn sec" href={postingUrl(menuCard)!} target="_blank" rel="noopener noreferrer" onClick={() => setMenuFor(null)}>
                {siteLabel(postingUrl(menuCard))}
              </a>
            )}
            {((menuCard.status !== "skipped" && applyKind(menuCard) === "external") || menuCard.saved_at) && (
              <button type="button" className="btn sec" onClick={() => run(menuCard.id, "mark-applied")}>Mark applied</button>
            )}
            <SaveButton card={menuCard} variant="text" />
            {menuCard.status !== "skipped" && applyKind(menuCard) === "external" && (
              fillsForm(menuCard) ? <TakeoverButton card={menuCard} fill label="Fill on company site" />
                : <TakeoverButton card={menuCard} label="Take over (remote browser)" />
            )}
          </div>
        )}
      </Sheet>
      <Sheet open={!!answerCard} onClose={() => setAnswerFor(null)} title="Answer questions">
        {answerCard && (
          <>
            <p className="t-meta">{answerCard.job.title} · {answerCard.job.company}</p>
            <AnswerStepper
              key={answerCard.id}
              questions={answerCard.pending_questions}
              answers={drafts[answerCard.id] ?? {}}
              onAnswersChange={(a) => setDrafts((d) => ({ ...d, [answerCard.id]: a }))}
              onSubmit={(answers) => saveAnswers.mutateAsync({ id: answerCard.id, answers })}
            />
          </>
        )}
      </Sheet>
    </div>
  );
}
