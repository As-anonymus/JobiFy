import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Skeleton } from "../components/Skeleton";
import { useEffect, useId, useRef, useState, type PointerEvent as ReactPointerEvent } from "react";
import { Link } from "react-router-dom";
import { Mail } from "lucide-react";
import { apiGet, apiSend } from "../api/client";
import { MOVED, NEXT } from "../api/status";
import { useScrollMemory, useUrlParams, useUrlText } from "../hooks";
import type { ApplicationCard, ChipKind, MailList, QueueLine, Tracker as TrackerData } from "../api/types";
import { RatingBadge } from "../components/CompanyBits";
import { Chip } from "../components/Chip";
import { KanbanBoard, railOf, When, type Column } from "../components/KanbanBoard";
import { useMedia } from "../components/nav";
import { Segmented } from "../components/Segmented";
import { Sheet } from "../components/Sheet";
import { shortDate } from "../components/trackerText";
import { useCollapseExit } from "../components/useCollapseExit";
import { useToast } from "../components/ToastHost";

const FILTERS = [
  { key: "all", label: "All" },
  { key: "replied", label: "Replied" },
  { key: "interview", label: "Interview" },
  { key: "failed", label: "Failed" },
] as const;

/** The pipeline groups, in order. Any other status (queued, applying, failed, needs_answer) is "In progress". */
const GROUPS = [
  { key: "applied", label: "Applied" },
  { key: "interview", label: "Interviewing" },
  { key: "offer", label: "Offer" },
  { key: "rejected", label: "Rejected" },
] as const;
type GroupKey = (typeof GROUPS)[number]["key"];
const isGroup = (s: string | null): s is GroupKey => GROUPS.some((g) => g.key === s);

/** "In progress" split by where each job stands, so a stuck queue is plain to see. */
const STAGES = [
  { key: "applying", label: "Applying now" },
  { key: "next", label: "Up next" },
  { key: "hold", label: "On hold" },
  { key: "retry", label: "Trying again soon" },
  { key: "failed", label: "Failed" },
  { key: "other", label: "In progress" },
] as const;
type StageKey = (typeof STAGES)[number]["key"];
const stageOf = (c: ApplicationCard): StageKey => c.queue?.state ?? (c.status === "failed" ? "failed" : "other");

const clock = (iso: string) => new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

/** "Next on Naukri · about 14:32", "Naukri on hold: Daily limit of 25 reached…": the card's queue line. */
export function queueText(q: QueueLine): string {
  switch (q.state) {
    case "applying":
      return `Applying now on ${q.site}`;
    case "next":
      if (q.position === 1) return `Next on ${q.site} · ${q.at ? `about ${clock(q.at)}` : "starting now"}`;
      return q.position ? `#${q.position} in line on ${q.site}` : `In line on ${q.site}`;
    case "hold":
      return `${q.site} on hold: ${q.note ?? ""}`.trim();
    case "retry":
      return `Trying again on ${q.site}${q.at ? ` about ${clock(q.at)}` : ""}`;
  }
}

/** Up next in the order each site applies them; everything else newest first, as the server sent it. */
const stageCards = (cards: ApplicationCard[], key: StageKey) => {
  const these = cards.filter((c) => stageOf(c) === key);
  if (key !== "next") return these;
  return [...these].sort((a, b) =>
    (a.queue!.site).localeCompare(b.queue!.site) || (a.queue!.position ?? 1e9) - (b.queue!.position ?? 1e9));
};

const VIEW_KEY = "tracker-view";
type View = "list" | "board";
const readView = (): View => {
  try {
    return localStorage.getItem(VIEW_KEY) === "list" ? "list" : "board";
  } catch {
    return "board";
  }
};

/** Swipe left this far to open the status sheet; hold this long for the same. */
const SWIPE_PX = 64;
const LONG_PRESS_MS = 500;
/** Movement under this is still a tap (or a press). */
const SLOP_PX = 10;
/** How far a card follows the finger. */
const MAX_DRAG_PX = 96;

const errorText = (e: unknown) => (e instanceof Error ? e.message : "Request failed");

interface Gesture {
  pointer: number;
  x: number;
  y: number;
  axis: "x" | "y" | null;
  timer?: ReturnType<typeof setTimeout>;
}

/**
 * One application. A tap opens it; a swipe left past 64px or a 500ms press opens its status sheet (when it
 * has one). A swipe or press never counts as a tap.
 */
function TrackerCard({ card, group, onStatus }: { card: ApplicationCard; group: GroupKey | null; onStatus: (() => void) | null }) {
  const [dx, setDx] = useState(0);
  const gesture = useRef<Gesture | null>(null);
  const swallowClick = useRef(false);
  useEffect(() => () => clearTimeout(gesture.current?.timer), []);

  const end = () => {
    clearTimeout(gesture.current?.timer);
    gesture.current = null;
    setDx(0);
  };
  const onPointerDown = (e: ReactPointerEvent<HTMLLIElement>) => {
    if (e.button !== 0) return;
    end();
    swallowClick.current = false;
    const g: Gesture = { pointer: e.pointerId, x: e.clientX, y: e.clientY, axis: null };
    if (onStatus) {
      g.timer = setTimeout(() => {
        swallowClick.current = true;
        end();
        onStatus();
      }, LONG_PRESS_MS);
    }
    gesture.current = g;
  };
  const onPointerMove = (e: ReactPointerEvent<HTMLLIElement>) => {
    const g = gesture.current;
    if (!g || e.pointerId !== g.pointer) return;
    const mx = e.clientX - g.x;
    const my = e.clientY - g.y;
    if (!g.axis) {
      if (Math.abs(mx) < SLOP_PX && Math.abs(my) < SLOP_PX) return;
      clearTimeout(g.timer); // moved: not a press, and not a tap
      swallowClick.current = true;
      g.axis = Math.abs(mx) > Math.abs(my) ? "x" : "y";
      if (g.axis === "x") {
        try {
          e.currentTarget.setPointerCapture?.(e.pointerId);
        } catch {
          /* capture is a nicety: the swipe still ends on pointerup here */
        }
      }
    }
    if (g.axis === "x" && onStatus) setDx(Math.max(-MAX_DRAG_PX, Math.min(0, mx)));
  };
  const onPointerUp = (e: ReactPointerEvent<HTMLLIElement>) => {
    const g = gesture.current;
    if (!g || e.pointerId !== g.pointer) return;
    end();
    if (g.axis === "x" && e.clientX - g.x <= -SWIPE_PX && onStatus) onStatus();
  };

  const chips = card.chips.filter((k) => k !== group); // the group header already says the status
  const last = card.last_event;
  const rail = railOf(card);
  return (
    <li
      className="tr-swipe"
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onPointerCancel={end}
      onClickCapture={(e) => {
        if (!swallowClick.current) return;
        swallowClick.current = false;
        e.preventDefault();
        e.stopPropagation();
      }}
      onKeyDown={() => {
        swallowClick.current = false;
      }}
      onContextMenu={onStatus ? (e) => e.preventDefault() : undefined}
    >
      {onStatus && (
        <div className="tr-hint" aria-hidden="true">
          Status
        </div>
      )}
      <div className={`tr-card ${rail}${dx ? " dragging" : ""}`} style={dx ? { transform: `translateX(${dx}px)` } : undefined}>
        <Link to={`/tracker/${card.id}`} className="tr-link" draggable={false}>
          <span className="tr-co">
            <span className="tr-name" title={card.job.company}>{card.job.company}</span>
            <RatingBadge company={card.company} />
          </span>
          <span className="tr-title" title={card.job.title}>{card.job.title}</span>
          {(chips.length > 0 || card.applied_at) && (
            <span className="tr-meta">
              {chips.map((k) => (
                <Chip key={k} kind={k as ChipKind} />
              ))}
              {card.applied_at && <span className="tr-date">Applied {shortDate(card.applied_at)}</span>}
            </span>
          )}
          {card.queue && <span className={`tr-queue q-${card.queue.state}`}>{queueText(card.queue)}</span>}
          <When card={card} last={last} />
        </Link>
        {onStatus && (
          <button type="button" className="icon-btn tr-more" aria-label={`Change status: ${card.job.company}`} onClick={onStatus}>
            ⋯
          </button>
        )}
      </div>
    </li>
  );
}

function Group({ label, dot, cards, group, onStatus }: { label: string; dot: string; cards: ApplicationCard[]; group: GroupKey | null; onStatus: (c: ApplicationCard) => void }) {
  const id = useId();
  const collapse = useCollapseExit<HTMLUListElement>();
  return (
    <section className="tr-group" aria-labelledby={id}>
      <h3 id={id}>
        <span className={`st-dot d-${dot}`} aria-hidden="true" />
        {label} <span className="n">{cards.length}</span>
      </h3>
      {cards.length > 0 && (
        <ul className={`row-list tr-rows${group === "rejected" ? " bare" : ""}`} ref={collapse}>
          {cards.map((c) => (
            <TrackerCard key={c.id} card={c} group={group} onStatus={NEXT[c.status] ? () => onStatus(c) : null} />
          ))}
        </ul>
      )}
    </section>
  );
}

export default function Tracker() {
  const qc = useQueryClient();
  const { show } = useToast();
  // The group (`status`, from Home's pipeline), filter and search live in the URL, so Back from a job
  // returns to them.
  const [params, update] = useUrlParams();
  const wanted = params.get("status");
  const only = isGroup(wanted) ? GROUPS.find((g) => g.key === wanted)! : null;
  const filter = FILTERS.find((f) => f.key === params.get("filter"))?.key ?? "all";
  const [text, setText, settled] = useUrlText("q");
  const wide = useMedia("(min-width: 900px)");
  const [view, setView] = useState<View>(readView);
  const chooseView = (v: View) => {
    setView(v);
    try {
      localStorage.setItem(VIEW_KEY, v);
    } catch {
      /* the choice just isn't remembered */
    }
  };
  const [sheetFor, setSheetFor] = useState<ApplicationCard | null>(null);
  const q = settled.trim();
  const { data, isError, error } = useQuery({
    queryKey: ["applications", filter, q],
    queryFn: () => apiGet<TrackerData>(`/api/applications?filter=${filter}&q=${encodeURIComponent(q)}`),
    placeholderData: (prev) => prev,
    refetchInterval: (q) =>
      q.state.data?.items.some((c) => c.status === "queued" || c.status === "applying") ? 5_000 : false,
  });

  /** Shows the server's card at once (it moves group), then refetches the lists, counts and its details. */
  const settle = (card: ApplicationCard) => {
    qc.setQueriesData<TrackerData>({ queryKey: ["applications"] }, (d) =>
      d ? { ...d, items: d.items.map((i) => (i.id === card.id ? card : i)) } : d,
    );
    refresh(card.id);
  };
  const refresh = (id: number) => {
    qc.invalidateQueries({ queryKey: ["applications"] });
    qc.invalidateQueries({ queryKey: ["application", String(id)] });
    qc.invalidateQueries({ queryKey: ["home"] });
  };
  const post = (id: number, status: string) => apiSend<ApplicationCard>("POST", `/api/applications/${id}/status`, { status });
  const change = async (card: ApplicationCard, to: string) => {
    setSheetFor(null);
    const from = card.status;
    try {
      settle(await post(card.id, to));
    } catch (e) {
      show({ text: errorText(e) });
      return;
    }
    show({
      text: MOVED[to],
      undo: async () => {
        try {
          settle(await post(card.id, from));
        } catch (e) {
          refresh(card.id);
          throw e; // the toast host says "Can't undo"
        }
      },
    });
  };

  const mail = useQuery({ queryKey: ["mail", "counts"], queryFn: () => apiGet<MailList>("/api/mail"), retry: false });
  const mailCount = mail.data ? mail.data.counts.waiting + mail.data.counts.followed_up : 0;
  const scroll = useScrollMemory<HTMLDivElement>(!!data);
  const items = data?.items ?? [];
  const inProgress = items.filter((c) => !isGroup(c.status));
  const board = wide && view === "board";
  const columns: Column[] = [
    ...(!only && inProgress.length > 0 ? [{ key: "in_progress", label: "In progress", drop: false }] : []),
    ...GROUPS.filter((g) => !only || g.key === only.key).map((g) => ({ key: g.key, label: g.label, drop: true })),
  ];
  return (
    <div className={`screen tracker${board ? " board" : ""}`} ref={scroll.ref} onScroll={scroll.onScroll}>
      <div className="tr-head">
        <h2>Tracker</h2>
        {data && <span className="tr-shown">{items.length} shown</span>}
        <Link to="/tracker/mail" className="pill tr-mail">
          <Mail size={14} aria-hidden="true" />
          Mail{mailCount ? ` ${mailCount}` : ""}
        </Link>
        {wide && (
          <Segmented<View>
            label="View"
            value={view}
            onChange={chooseView}
            options={[{ value: "list", label: "List" }, { value: "board", label: "Board" }]}
          />
        )}
      </div>
      <input
        className="search"
        type="search"
        placeholder="Search company or role"
        aria-label="Search company or role"
        value={text}
        onChange={(e) => setText(e.target.value)}
      />
      <div className="filters">
        {FILTERS.map((f) => (
          <button
            key={f.key}
            type="button"
            className="chip"
            aria-pressed={filter === f.key}
            onClick={() => update({ filter: f.key === "all" ? null : f.key })}
          >
            {f.label}
            {data ? ` ${data.counts[f.key]}` : ""}
          </button>
        ))}
      </div>
      {only && (
        <div className="tr-only">
          <span className="t-meta">Showing {only.label} only</span>
          <button
            type="button"
            className="btn ter"
            onClick={() => update({ status: null })}
          >
            Show all
          </button>
        </div>
      )}
      {isError && <p className="muted">{error instanceof Error ? error.message : "Failed to load"}</p>}
      {!data && !isError && <Skeleton block lines={4} />}
      {data && items.length === 0 && <p className="muted">No applications found.</p>}
      {items.length > 0 && board && (
        <KanbanBoard
          columns={columns}
          cards={(k) => (k === "in_progress" ? inProgress : items.filter((c) => c.status === k))}
          onMove={change}
          onStatus={setSheetFor}
        />
      )}
      {items.length > 0 && !board && (
        <>
          {!only && STAGES.map((st) => {
            const cards = stageCards(inProgress, st.key);
            return cards.length > 0 && <Group key={st.key} label={st.label} dot={st.key} cards={cards} group={null} onStatus={setSheetFor} />;
          })}
          {GROUPS.filter((g) => !only || g.key === only.key).map((g) => (
            <Group key={g.key} label={g.label} dot={g.key} cards={items.filter((c) => c.status === g.key)} group={g.key} onStatus={setSheetFor} />
          ))}
        </>
      )}
      <Sheet open={!!sheetFor} onClose={() => setSheetFor(null)} title="Change status">
        {sheetFor && (
          <>
            <p className="t-meta">
              {sheetFor.job.company} · {sheetFor.job.title}
            </p>
            <div className="sheet">
              {(NEXT[sheetFor.status] ?? []).map((o) => (
                <button key={o.status} type="button" className="btn sec" onClick={() => change(sheetFor, o.status)}>
                  {o.label}
                </button>
              ))}
            </div>
          </>
        )}
      </Sheet>
    </div>
  );
}
