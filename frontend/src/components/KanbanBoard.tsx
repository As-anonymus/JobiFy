import { useEffect, useId, useState } from "react";
import { Link } from "react-router-dom";
import { relativeTime } from "../api/format";
import { NEXT } from "../api/status";
import type { ApplicationCard, ChipKind } from "../api/types";
import { Chip } from "./Chip";
import { RatingBadge } from "./CompanyBits";
import { eventText, shortDate } from "./trackerText";

export interface Column {
  key: string;
  label: string;
  /** A drop target. "In progress" is not: nothing moves into it. */
  drop: boolean;
}

/** The row's status rail: needs you = signal, failed = stop, a reply or interview = wire, sent = go, else dust. */
export function railOf(c: ApplicationCard): string {
  const chips = c.chips as string[];
  if (c.status === "failed") return "rail-failed";
  if (c.status === "needs_answer" || chips.includes("takeover") || chips.includes("takeover_queued")) return "rail-needs";
  if (c.status === "interview" || c.status === "offer" || chips.includes("replied") || chips.includes("replied_probable")) return "rail-reply";
  if (c.status === "applied") return "rail-sent";
  return "rail-idle";
}

/** The row's compact time on the right ("4m"); what happened then is read out with it. */
export function When({ card, last }: { card: ApplicationCard; last: ApplicationCard["last_event"] }) {
  const what = last ? eventText(last) : "Updated";
  const at = last ? last.at : card.updated_at;
  const ago = relativeTime(at);
  return (
    <span className="tr-when" title={`${what}, ${ago} ago`}>
      <span className="sr-only">{what} · </span>
      <time dateTime={at}>{ago}</time>
    </span>
  );
}

/** Whether `card` may be dropped on the column `to`: only along the `NEXT` transitions. */
export const canMove = (card: ApplicationCard, to: string) => (NEXT[card.status] ?? []).some((o) => o.status === to);

function BoardColumn({ col, cards, dragging, onStart, onDragEnd, onMove, onStatus }: {
  col: Column;
  cards: ApplicationCard[];
  dragging: ApplicationCard | null;
  onStart: (c: ApplicationCard) => void;
  onDragEnd: () => void;
  onMove: (card: ApplicationCard, to: string) => void;
  onStatus: (card: ApplicationCard) => void;
}) {
  const id = useId();
  const [over, setOver] = useState(false);
  useEffect(() => {
    if (!dragging) setOver(false); // a cancelled drag (Esc) fires no dragleave
  }, [dragging]);
  const allowed = !!dragging && col.drop && canMove(dragging, col.key);
  const dim = !!dragging && !allowed;
  return (
    <section
      className={`kb-col${dim ? " dim" : ""}${allowed ? " ok" : ""}${over && allowed ? " over" : ""}`}
      aria-labelledby={id}
      onDragOver={(e) => {
        if (!allowed) return;
        e.preventDefault(); // a drop is accepted here
        setOver(true);
      }}
      onDragLeave={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setOver(false); // not a child crossing
      }}
      onDrop={(e) => {
        e.preventDefault();
        setOver(false);
        const card = dragging;
        onDragEnd();
        if (card && col.drop && canMove(card, col.key)) onMove(card, col.key);
      }}
    >
      <h3 id={id}>
        {col.label} <span className="n">{cards.length}</span>
      </h3>
      <div className="kb-list">
        {cards.map((c) => (
          <BoardCard key={c.id} card={c} group={col.key} onStart={onStart} onEnd={onDragEnd} onStatus={onStatus} />
        ))}
      </div>
    </section>
  );
}

function BoardCard({ card, group, onStart, onEnd, onStatus }: {
  card: ApplicationCard;
  group: string;
  onStart: (c: ApplicationCard) => void;
  onEnd: () => void;
  onStatus: (c: ApplicationCard) => void;
}) {
  const movable = !!NEXT[card.status];
  const chips = card.chips.filter((k) => k !== group); // the column already says the status
  const last = card.last_event;
  return (
    <article
      className={`kb-card ${railOf(card)}`}
      draggable={movable}
      onDragStart={(e) => {
        if (!movable) return;
        e.dataTransfer?.setData("text/plain", String(card.id));
        if (e.dataTransfer) e.dataTransfer.effectAllowed = "move";
        onStart(card);
      }}
      onDragEnd={onEnd}
    >
      <Link to={`/tracker/${card.id}`} className="kb-link" draggable={false}>
        <span className="tr-co">
          <span className="tr-name" title={card.job.company}>{card.job.company}</span>
          <RatingBadge company={card.company} />
        </span>
        <span className="tr-title" title={card.job.title}>{card.job.title}</span>
        {(chips.length > 0 || card.applied_at) && (
          <span className="tr-meta">
            {chips.map((k) => <Chip key={k} kind={k as ChipKind} />)}
            {card.applied_at && <span className="tr-date">Applied {shortDate(card.applied_at)}</span>}
          </span>
        )}
        <When card={card} last={last} />
      </Link>
      {movable && (
        <button type="button" className="icon-btn kb-more" aria-label={`Change status: ${card.job.company}`} onClick={() => onStatus(card)}>
          ⋯
        </button>
      )}
    </article>
  );
}

/** The Kanban board: one column per group; drag a card to a column the `NEXT` table allows. */
export function KanbanBoard({ columns, cards, onMove, onStatus }: {
  columns: Column[];
  cards: (key: string) => ApplicationCard[];
  onMove: (card: ApplicationCard, to: string) => void;
  /** Opens the status sheet: the non-drag way to move a card. */
  onStatus: (card: ApplicationCard) => void;
}) {
  const [dragging, setDragging] = useState<ApplicationCard | null>(null);
  return (
    <div className="kb" aria-label="Board">
      {columns.map((col) => (
        <BoardColumn key={col.key} col={col} cards={cards(col.key)} dragging={dragging} onStart={setDragging} onDragEnd={() => setDragging(null)} onMove={onMove} onStatus={onStatus} />
      ))}
    </div>
  );
}
