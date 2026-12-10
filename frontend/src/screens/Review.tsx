import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { apiGet, apiSend } from "../api/client";
import { chipLabel, nextScanLabel, relativeTime } from "../api/format";
import { freshHome, queuedMessage } from "../api/queued";
import type { ApplicationCard, Home, Review as ReviewData } from "../api/types";
import { postingUrl, ReviewCard } from "../components/JobCard";
import { QuestionInput, isAnswered, type AnswerValue } from "../components/QuestionInput";
import { Segmented } from "../components/Segmented";
import { Sheet } from "../components/Sheet";
import { useToast } from "../components/ToastHost";

type Action = "skip" | "mark-applied" | "apply";
type Answers = Record<string, AnswerValue>;

function NeedsAnswer({ card, busy, onSubmit, onAction }: {
  card: ApplicationCard;
  busy: boolean;
  onSubmit: (a: Answers) => void;
  onAction: (action: Action) => void;
}) {
  const [answers, setAnswers] = useState<Answers>({});
  const complete = card.pending_questions.every((q) => isAnswered(q, answers[q.text]));
  return (
    <>
      <div className="q">
        {card.pending_questions.map((q) => (
          <QuestionInput key={q.text} question={q} value={answers[q.text]} onChange={(v) => setAnswers((a) => ({ ...a, [q.text]: v }))} />
        ))}
        <div className="muted xs saved">Saved to your answer bank</div>
      </div>
      <div className="btns">
        <button type="button" className="btn" disabled={busy} onClick={() => onAction("skip")}>Skip</button>
        <button type="button" className="btn" disabled={busy} onClick={() => onAction("mark-applied")}>Applied on Naukri</button>
        <button type="button" className="btn pri" disabled={!complete || busy} onClick={() => onSubmit(answers)}>Save &amp; Apply</button>
      </div>
    </>
  );
}

const isEmail = (v: string | null | undefined): v is string =>
  !!v && /^[A-Za-z0-9._+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$/.test(v);

function InviteMessage({ message }: { message: string }) {
  const [open, setOpen] = useState(false);
  const lines = message.split("\n");
  const long = lines.length > 4;
  return (
    <div className="sm invite-msg">
      <div style={{ whiteSpace: "pre-wrap" }}>{open || !long ? message : lines.slice(0, 4).join("\n")}</div>
      {long && (
        <button type="button" className="btn" onClick={() => setOpen((o) => !o)}>{open ? "Show less" : "Show more"}</button>
      )}
    </div>
  );
}

function InviteActions({ card, onSkip, onMark }: { card: ApplicationCard; onSkip: () => void; onMark: () => void }) {
  const inv = card.invite!;
  return (
    <>
      <div className="muted xs">{inv.kind === "form" ? "Recruiter invite: fill their form" : "Recruiter invite: reply by email"}</div>
      {inv.kind === "mail" && inv.reply_to && !isEmail(inv.reply_to) && <div className="sm">{inv.reply_to}</div>}
      {inv.kind === "mail" && inv.message && <InviteMessage message={inv.message} />}
      <div className="btns">
        <button type="button" className="btn" onClick={onSkip}>Skip</button>
        {inv.kind === "form" && inv.form_url?.startsWith("https://") && (
          <a className="btn" href={inv.form_url} target="_blank" rel="noopener noreferrer">Open form</a>
        )}
        {inv.kind === "mail" && isEmail(inv.reply_to) && (
          <a className="btn" href={`mailto:${inv.reply_to}`}>{inv.reply_to}</a>
        )}
        <button type="button" className="btn pri" onClick={onMark}>Mark applied</button>
      </div>
    </>
  );
}

type Segment = "ready" | "needs_answer" | "skipped";
type Lists = Record<Segment, ApplicationCard[]>;
interface Filters {
  source: string | null;
  mode: string | null;
  place: string | null;
  posted: number | null;
}
const NO_FILTERS: Filters = { source: null, mode: null, place: null, posted: null };
const POSTED_DAYS = [1, 3, 7];
const MODE_ORDER = ["remote", "hybrid", "office"];
const DAY_MS = 86_400_000;

/** How a job is applied to: an invite answered off-app (form or mail), Workday (the app applies),
 * another company site (the owner applies there, then marks it), or here on the portal. */
type ApplyKind = "invite" | "workday" | "external" | "native";
function applyKind(c: ApplicationCard): ApplyKind {
  if (c.invite && c.invite.kind !== "direct") return "invite";
  if (c.job.external_kind === "workday") return "workday";
  if (c.job.external_kind) return "external";
  return "native";
}

/** The places in a location ("Pune / Bengaluru, India" → Pune, Bengaluru, India), first spelling kept,
 * deduped ignoring case. */
function placesIn(cards: ApplicationCard[]): string[] {
  const seen = new Map<string, string>();
  for (const c of cards) {
    for (const part of c.job.location_text.split(/[,/]/)) {
      const p = part.trim();
      if (p && !seen.has(p.toLowerCase())) seen.set(p.toLowerCase(), p);
    }
  }
  return [...seen.values()];
}

/** Case-insensitive search over title, company and skills (the job's and the matched ones), AND every
 * chosen filter chip. */
function matches(c: ApplicationCard, query: string, f: Filters): boolean {
  const q = query.trim().toLowerCase();
  const hay = [c.job.title, c.job.company, ...(c.job.skills ?? []), ...c.matched_keywords];
  if (q && !hay.some((s) => s.toLowerCase().includes(q))) return false;
  if (f.source !== null && c.found_label !== f.source) return false;
  if (f.mode !== null && c.job.work_mode !== f.mode) return false;
  if (f.place !== null && !c.job.location_text.toLowerCase().includes(f.place.toLowerCase())) return false;
  if (f.posted !== null && !(c.job.posted_at && Date.now() - new Date(c.job.posted_at).getTime() <= f.posted * DAY_MS)) return false;
  return true;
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

export default function Review() {
  const qc = useQueryClient();
  const { show } = useToast();
  const [seg, setSeg] = useState<Segment>("ready");
  const [query, setQuery] = useState("");
  const [filters, setFilters] = useState<Filters>(NO_FILTERS);
  const [menuFor, setMenuFor] = useState<number | null>(null);
  const review = useQuery({ queryKey: ["review"], queryFn: () => apiGet<ReviewData>("/api/review") });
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
        });
      }
      return { previous };
    },
    onError: (e, _v, ctx) => {
      if (ctx?.previous) qc.setQueryData(["review"], ctx.previous);
      fail(e);
    },
    onSuccess: async (card, { id, action }) => {
      if (action === "apply") {
        qc.invalidateQueries({ queryKey: ["review"] });
        show({ text: queuedMessage(await freshHome(qc), card.job.portal) });
        return;
      }
      // Not a review refetch: the skipped or applied card is already out of the list.
      qc.invalidateQueries({ queryKey: ["home"] });
      if (action === "skip") {
        qc.setQueryData<ReviewData>(["review"], (prev) =>
          prev && { ...prev, skipped: (prev.skipped ?? []).map((c) => (c.id === id ? card : c)) },
        );
        show({ text: "Skipped", undo: () => unskip(id) });
      }
    },
  });
  const saveAnswers = useMutation({
    mutationFn: ({ id, answers }: { id: number; answers: Answers }) =>
      apiSend<ApplicationCard>("POST", `/api/applications/${id}/answers`, {
        answers: Object.entries(answers).map(([question, answer]) => ({ question, answer })),
      }),
    onSuccess: async (card) => {
      qc.invalidateQueries({ queryKey: ["review"] });
      show({ text: queuedMessage(await freshHome(qc), card.job.portal) });
    },
    onError: fail,
  });

  if (review.isError) return <div className="screen"><p className="muted">{review.error instanceof Error ? review.error.message : "Failed to load"}</p></div>;
  if (!review.data) return <div className="screen"><p className="muted">Loading…</p></div>;

  const lists: Lists = { ready: review.data.ready, needs_answer: review.data.needs_answer, skipped: review.data.skipped ?? [] };
  const all = [...lists.ready, ...lists.needs_answer, ...lists.skipped];
  // Chip choices come from every list, so a chosen chip stays visible (and clearable) in any segment.
  const sources = [...new Set(all.map((c) => c.found_label).filter(Boolean))];
  const modes = MODE_ORDER.filter((m) => all.some((c) => c.job.work_mode === m));
  // Places come from the segment on screen; a chosen place stays so it can be cleared.
  const chosen = filters.place;
  const places = placesIn(lists[seg]).map((p) => (chosen !== null && p.toLowerCase() === chosen.toLowerCase() ? chosen : p));
  if (chosen !== null && !places.includes(chosen)) places.push(chosen);
  const shown: Lists = {
    ready: lists.ready.filter((c) => matches(c, query, filters)),
    needs_answer: lists.needs_answer.filter((c) => matches(c, query, filters)),
    skipped: lists.skipped.filter((c) => matches(c, query, filters)),
  };
  const list = shown[seg];
  const toggle = <K extends keyof Filters>(key: K, value: Filters[K]) =>
    setFilters((f) => ({ ...f, [key]: f[key] === value ? null : value }));
  const menuCard = menuFor === null ? undefined : all.find((c) => c.id === menuFor);
  const run = (id: number, action: Action) => {
    setMenuFor(null);
    act.mutate({ id, action });
  };

  const quickAction = (c: ApplicationCard) => {
    const kind = applyKind(c);
    if (kind === "workday" || kind === "native") {
      return (
        <button type="button" className="icon-btn pri" aria-label="Apply" onClick={() => act.mutate({ id: c.id, action: "apply" })}>
          <ApplyIcon />
        </button>
      );
    }
    if (kind === "external") {
      return (
        <a className="icon-btn" aria-label="Company site" href={c.job.external_url ?? c.job.url} target="_blank" rel="noopener noreferrer">
          <span aria-hidden="true">↗</span>
        </a>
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
            setFilters(NO_FILTERS);
          }}
        >
          Clear filters
        </button>
      </div>
    ) : seg === "ready" ? (
      <p className="muted">All caught up. {nextScanLabel(home.data?.worker.portals ?? []).replace(/^./, (c) => c.toUpperCase())}</p>
    ) : (
      <p className="muted">{seg === "needs_answer" ? "Nothing needs an answer." : "No skipped jobs."}</p>
    );

  return (
    <div className="screen review">
      <h2>Review</h2>
      <input
        type="search"
        className="search"
        aria-label="Search jobs"
        placeholder="Search title, company or skill"
        value={query}
        onChange={(e) => setQuery(e.target.value)}
      />
      <div className="fchips" role="group" aria-label="Filters">
        {sources.length > 0 && (
          <div className="fgroup" role="group" aria-label="Source">
            {sources.map((s) => (
              <FilterChip key={s} on={filters.source === s} onClick={() => toggle("source", s)}>{s}</FilterChip>
            ))}
          </div>
        )}
        {modes.length > 0 && (
          <div className="fgroup" role="group" aria-label="Work mode">
            {modes.map((m) => (
              <FilterChip key={m} on={filters.mode === m} onClick={() => toggle("mode", m)}>{chipLabel(m)}</FilterChip>
            ))}
          </div>
        )}
        {places.length > 0 && (
          <div className="fgroup" role="group" aria-label="Location">
            {places.map((p) => (
              <FilterChip key={p} on={filters.place === p} onClick={() => toggle("place", p)}>{p}</FilterChip>
            ))}
          </div>
        )}
        <div className="fgroup" role="group" aria-label="Posted">
          {POSTED_DAYS.map((d) => (
            <FilterChip key={d} on={filters.posted === d} onClick={() => toggle("posted", d)}>{`Posted ≤ ${d}d`}</FilterChip>
          ))}
        </div>
      </div>
      <Segmented<Segment>
        label="Review lists"
        value={seg}
        onChange={setSeg}
        options={[
          { value: "ready", label: "New", count: shown.ready.length },
          { value: "needs_answer", label: "Needs answer", count: shown.needs_answer.length },
          { value: "skipped", label: "Skipped", count: shown.skipped.length },
        ]}
      />
      {list.length === 0 && empty}
      {list.map((c) => {
        const kind = applyKind(c);
        return (
          <ReviewCard
            key={c.id}
            card={c}
            note={seg === "skipped" ? `Skipped · ${relativeTime(c.updated_at)} ago` : undefined}
            action={seg === "ready" ? quickAction(c) : null}
            onMore={c.status !== "skipped" || postingUrl(c) ? () => setMenuFor(c.id) : undefined}
          >
            {seg === "skipped" ? null : kind === "invite" ? (
              <InviteActions card={c} onSkip={() => run(c.id, "skip")} onMark={() => run(c.id, "mark-applied")} />
            ) : seg === "needs_answer" ? (
              <NeedsAnswer
                card={c}
                busy={saveAnswers.isPending && saveAnswers.variables?.id === c.id}
                onSubmit={(answers) => saveAnswers.mutate({ id: c.id, answers })}
                onAction={(action) => run(c.id, action)}
              />
            ) : null}
          </ReviewCard>
        );
      })}
      <Sheet open={!!menuCard} onClose={() => setMenuFor(null)} title={menuCard?.job.title ?? ""}>
        {menuCard && (
          <div className="sheet">
            {menuCard.status !== "skipped" && (
              <button type="button" className="btn sec" onClick={() => run(menuCard.id, "skip")}>Skip</button>
            )}
            {postingUrl(menuCard) && (
              <a className="btn sec" href={postingUrl(menuCard)!} target="_blank" rel="noopener noreferrer" onClick={() => setMenuFor(null)}>
                Company site
              </a>
            )}
            {menuCard.status !== "skipped" && applyKind(menuCard) === "external" && (
              <button type="button" className="btn sec" onClick={() => run(menuCard.id, "mark-applied")}>Mark applied</button>
            )}
          </div>
        )}
      </Sheet>
    </div>
  );
}
