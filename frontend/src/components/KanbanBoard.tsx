import { useId, useState } from "react";
import { Link } from "react-router-dom";
import { relativeTime } from "../api/format";
import { NEXT } from "../api/status";
import type { ApplicationCard } from "../api/types";
import { logoColor } from "./JobCard";

export interface Column {
  key: string;
  label: string;
  /** A drop target. "In progress" is not: nothing moves into it. */
  drop: boolean;
}

/** Whether `card` may be dropped on the column `to`: only along the `NEXT` transitions. */
export const canMove = (card: ApplicationCard, to: string) => (NEXT[card.status] ?? []).some((o) => o.status === to);

function BoardColumn({ col, cards, dragging, onStart, onDragEnd, onMove }: {
  col: Column;
  cards: ApplicationCard[];
  dragging: ApplicationCard | null;
  onStart: (c: ApplicationCard) => void;
  onDragEnd: () => void;
  onMove: (card: ApplicationCard, to: string) => void;
}) {
  const id = useId();
  const [over, setOver] = useState(false);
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
      onDragLeave={() => setOver(false)}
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
          <BoardCard key={c.id} card={c} onStart={onStart} onEnd={onDragEnd} />
        ))}
      </div>
    </section>
  );
}

function BoardCard({ card, onStart, onEnd }: { card: ApplicationCard; onStart: (c: ApplicationCard) => void; onEnd: () => void }) {
  const movable = !!NEXT[card.status];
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
          <span className="tr-co">{card.job.company}</span>
          <span className="tr-title">{card.job.title}</span>
          <span className="t-meta">Updated · {relativeTime(card.updated_at)}</span>
        </span>
      </Link>
    </article>
  );
}

/** The Kanban board: one column per group; drag a card to a column the `NEXT` table allows. */
export function KanbanBoard({ columns, cards, onMove }: {
  columns: Column[];
  cards: (key: string) => ApplicationCard[];
  onMove: (card: ApplicationCard, to: string) => void;
}) {
  const [dragging, setDragging] = useState<ApplicationCard | null>(null);
  return (
    <div className="kb" aria-label="Board">
      {columns.map((col) => (
        <BoardColumn key={col.key} col={col} cards={cards(col.key)} dragging={dragging} onStart={setDragging} onDragEnd={() => setDragging(null)} onMove={onMove} />
      ))}
    </div>
  );
}
