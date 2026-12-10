import { useEffect, useId, useState } from "react";
import { Link } from "react-router-dom";
import { relativeTime } from "../api/format";
import { NEXT } from "../api/status";
import type { ApplicationCard, ChipKind } from "../api/types";
import { Chip } from "./Chip";
import { logoColor } from "./JobCard";
import { Marquee } from "./Marquee";
import { eventText, shortDate } from "./trackerText";

export interface Column {
  key: string;
  label: string;
  /** A drop target. "In progress" is not: nothing moves into it. */
  drop: boolean;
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
      className="card kb-card"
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
        <span className="logo" aria-hidden="true" style={{ background: logoColor(card.job.company) }}>
          {card.job.company.charAt(0).toUpperCase()}
        </span>
        <span className="main">
          <span className="tr-co"><Marquee>{card.job.company}</Marquee></span>
          <span className="tr-title"><Marquee>{card.job.title}</Marquee></span>
          {chips.length > 0 && (
            <span className="tr-chips">
              {chips.map((k) => <Chip key={k} kind={k as ChipKind} />)}
            </span>
          )}
          {card.applied_at && <span className="t-meta">Applied {shortDate(card.applied_at)}</span>}
          <span className="t-meta">{last ? `${eventText(last)} · ${relativeTime(last.at)}` : `Updated · ${relativeTime(card.updated_at)}`}</span>
        </span>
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
