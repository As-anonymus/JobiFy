import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { apiGet, apiSend } from "../api/client";
import type { AnswerEntry, AnswerInput, AnswerKind, CommonAnswer, SimilarPair } from "../api/types";
import { DateInput } from "../components/QuestionInput";
import { MissingAnswers } from "../components/MissingAnswers";
import { TagInput } from "../components/TagInput";
import { useToast } from "../components/Toast";

const KINDS: [AnswerKind, string][] = [
  ["text", "Text"], ["number", "Number"], ["yes_no", "Yes / No"], ["choice", "Choice"],
  ["date", "Date"], ["month", "Month & year"], ["year", "Year"],
];
const BLANK: AnswerInput = { label: "", answer: "", aliases: [], kind: "text", sensitive: false };

function Editor({ entry, onClose }: { entry: AnswerEntry | null; onClose: () => void }) {
  const [f, setF] = useState<AnswerInput>(entry ? { label: entry.label, answer: entry.answer, aliases: entry.aliases, kind: entry.kind, sensitive: entry.sensitive } : BLANK);
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const qc = useQueryClient();
  const toast = useToast();
  const done = (msg: string) => {
    qc.invalidateQueries({ queryKey: ["answers"] });
    toast(msg);
    onClose();
  };
  const fail = (e: unknown) => {
    setConfirming(false);
    setError(e instanceof Error ? e.message : "Request failed");
  };
  const save = useMutation({
    mutationFn: () => (entry ? apiSend<AnswerEntry>("PUT", `/api/answers/${entry.id}`, f) : apiSend<AnswerEntry>("POST", "/api/answers", f)),
    onSuccess: () => done("Saved"),
    onError: fail,
  });
  const del = useMutation({
    mutationFn: () => apiSend<void>("DELETE", `/api/answers/${entry!.id}`),
    onSuccess: () => done("Deleted"),
    onError: fail,
  });
  const set = <K extends keyof AnswerInput>(k: K, v: AnswerInput[K]) => setF((p) => ({ ...p, [k]: v }));

  return (
    <div className="card sheet" role="dialog" aria-label={entry ? "Edit answer" : "Add answer"} ref={scrollIntoView}>
      <label className="field">
        <span className="k">Label</span>
        <input value={f.label} onChange={(e) => set("label", e.target.value)} />
      </label>
      {f.kind === "date" || f.kind === "month" || f.kind === "year" ? (
        <div className="field">
          <span className="k">Answer</span>
          <DateInput granularity={f.kind} label="Answer" value={f.answer} onChange={(v) => set("answer", v)} />
        </div>
      ) : (
        <label className="field">
          <span className="k">Answer</span>
          <input value={f.answer} onChange={(e) => set("answer", e.target.value)} />
        </label>
      )}
      <TagInput label="Aliases" value={f.aliases} onChange={(v) => set("aliases", v)} />
      <label className="field">
        <span className="k">Kind</span>
        <select value={f.kind} onChange={(e) => set("kind", e.target.value as AnswerKind)}>
          {KINDS.map(([v, t]) => <option key={v} value={v}>{t}</option>)}
        </select>
      </label>
      <div className="set">
        <div className="main"><div className="t">Sensitive</div><div className="xs muted">Hidden until tapped</div></div>
        <input type="checkbox" role="switch" aria-label="Sensitive" checked={f.sensitive} onChange={(e) => set("sensitive", e.target.checked)} />
      </div>
      {error && <div className="err" role="alert">{error}</div>}
      {confirming ? (
        <>
          <div>Delete this answer?</div>
          <div className="btns">
            <button type="button" className="btn" onClick={() => setConfirming(false)}>Cancel</button>
            <button type="button" className="btn bad" disabled={del.isPending} onClick={() => del.mutate()}>Confirm delete</button>
          </div>
        </>
      ) : (
        <div className="btns">
          <button type="button" className="btn" onClick={onClose}>Cancel</button>
          {entry && <button type="button" className="btn bad" onClick={() => setConfirming(true)}>Delete</button>}
          <button type="button" className="btn pri" disabled={save.isPending} onClick={() => { setError(null); save.mutate(); }}>Save</button>
        </div>
      )}
    </div>
  );
}

/** Bring a freshly opened form into view (on a phone the row may sit near the bottom of the screen). */
const scrollIntoView = (el: HTMLDivElement | null) => el?.scrollIntoView?.({ block: "nearest", behavior: "smooth" });

const shown = (e: AnswerEntry) => (e.answer === "" ? "not answered" : e.sensitive ? "••••" : e.answer);

/** Entries that look like the same question: merge them (one answer, the other wording kept as an alias)
 * or mark them Not the same (never suggested again). Nothing changes without a tap. */
function SameQuestions() {
  const qc = useQueryClient();
  const toast = useToast();
  const [open, setOpen] = useState(false);
  const pairs = useQuery({ queryKey: ["answers-similar"], queryFn: () => apiGet<SimilarPair[]>("/api/answers/similar") });
  const done = () => {
    void qc.invalidateQueries({ queryKey: ["answers-similar"] });
    void qc.invalidateQueries({ queryKey: ["answers"] });
  };
  const onError = (e: unknown) => toast(e instanceof Error ? e.message : "Request failed");
  const merge = useMutation({
    mutationFn: (ids: { keep_id: number; drop_id: number }) => apiSend<AnswerEntry>("POST", "/api/answers/merge", ids),
    onSuccess: (kept) => { toast(`Merged into “${kept.label}”`); done(); },
    onError,
  });
  const notSame = useMutation({
    mutationFn: (ids: { keep_id: number; drop_id: number }) => apiSend<void>("POST", "/api/answers/not-same", ids),
    onSuccess: done,
    onError,
  });
  const list = pairs.data ?? [];
  if (list.length === 0) return null;
  const busy = merge.isPending || notSame.isPending;
  return (
    <div className="same-q">
      <button type="button" className="same-q-toggle" aria-expanded={open} onClick={() => setOpen(!open)}>
        <span className="main"><span className="t">{list.length === 1 ? "2 answers look" : `${list.length} pairs look`} like the same question</span>
          <span className="sub">Merging keeps one answer and saves the other wording, so it isn't asked again.</span></span>
        <span className="fold-act" aria-hidden="true">{open ? "Hide" : "Review"}</span>
      </button>
      {open && list.map(({ a, b, how }) => {
        const same = a.answer.trim().toLowerCase() === b.answer.trim().toLowerCase();
        const [keep, drop] = a.usage_count >= b.usage_count ? [a, b] : [b, a];
        return (
          <div className="same-pair" key={`${a.id}-${b.id}`}>
            <div className="main">
              <div className="xs muted">{how === "wording" ? "Same wording" : "Similar meaning"}</div>
              <div className="pair"><div className="t">{a.label}</div><div className="ans">{shown(a)}</div></div>
              <div className="pair"><div className="t">{b.label}</div><div className="ans">{shown(b)}</div></div>
              <div className="btns">
                {same ? (
                  <button type="button" className="btn pri" disabled={busy} onClick={() => merge.mutate({ keep_id: keep.id, drop_id: drop.id })}>Merge</button>
                ) : (
                  <>
                    <button type="button" className="btn sec" disabled={busy} onClick={() => merge.mutate({ keep_id: a.id, drop_id: b.id })}>Keep “{shown(a)}”</button>
                    <button type="button" className="btn sec" disabled={busy} onClick={() => merge.mutate({ keep_id: b.id, drop_id: a.id })}>Keep “{shown(b)}”</button>
                  </>
                )}
                <button type="button" className="btn sec" disabled={busy} onClick={() => notSame.mutate({ keep_id: a.id, drop_id: b.id })}>Not the same</button>
              </div>
            </div>
          </div>
        );
      })}
    </div>
  );
}

/** Common yes/no questions, answered in any wording once the owner has picked an answer. */
function CommonQuestions() {
  const qc = useQueryClient();
  const toast = useToast();
  const [open, setOpen] = useState(false);
  const list = useQuery({ queryKey: ["answer-topics"], queryFn: () => apiGet<CommonAnswer[]>("/api/answers/topics") });
  const save = useMutation({
    mutationFn: (body: { topic: string; answer: string }) => apiSend<CommonAnswer[]>("PUT", "/api/answers/topics", body),
    onSuccess: (r) => { qc.setQueryData(["answer-topics"], r); toast("Saved"); },
    onError: (e) => toast(e instanceof Error ? e.message : "Request failed"),
  });
  const topics = list.data ?? [];
  if (topics.length === 0) return null;
  const left = topics.filter((t) => !t.answer).length;
  return (
    <div className="same-q">
      <button type="button" className="same-q-toggle" aria-expanded={open} onClick={() => setOpen(!open)}>
        <span className="main"><span className="t">Common questions{left > 0 && ` · ${left} to confirm`}</span>
          <span className="sub">Answer each once, and Workday forms get your answer however they word it.</span></span>
        <span className="fold-act" aria-hidden="true">{open ? "Hide" : "Review"}</span>
      </button>
      {open && topics.map((t) => (
        <label className="field common-q" key={t.topic}>
          <span className="k">{t.label}</span>
          <select value={t.answer} disabled={save.isPending} onChange={(e) => save.mutate({ topic: t.topic, answer: e.target.value })}>
            <option value="">Ask me each time</option>
            <option value="Yes">Yes</option>
            <option value="No">No</option>
          </select>
        </label>
      ))}
    </div>
  );
}

export default function AnswerBank() {
  const [q, setQ] = useState("");
  const [revealed, setRevealed] = useState<Set<number>>(new Set());
  const [editing, setEditing] = useState<AnswerEntry | "new" | null>(null);
  const { data, isError, error } = useQuery({
    queryKey: ["answers", q],
    queryFn: () => apiGet<AnswerEntry[]>(`/api/answers?q=${encodeURIComponent(q)}`),
  });
  const reveal = (id: number) => setRevealed((p) => new Set(p).add(id));

  return (
    <div className="screen profile answers">
      <Link to="/profile" className="back">‹ Back to Profile</Link>
      <div className="head">
        <h2>Answer bank</h2>
        <button type="button" className="pill acc" onClick={() => setEditing("new")}>+ Add</button>
      </div>
      <MissingAnswers />
      <CommonQuestions />
      <SameQuestions />
      <input className="search" type="search" aria-label="Search answers" placeholder="Search saved answers" value={q} onChange={(e) => setQ(e.target.value)} />
      {editing === "new" && <Editor key="new" entry={null} onClose={() => setEditing(null)} />}
      {isError && <p className="muted">{error instanceof Error ? error.message : "Failed to load"}</p>}
      {data && data.length === 0 && <p className="muted">No answers yet.</p>}
      {data && data.length > 0 && (
        <div className="card list">
          {data.map((a) => {
            const hidden = a.sensitive && a.answer !== "" && !revealed.has(a.id);
            // Edited in place: the form takes this row's spot, so it opens where the owner tapped.
            if (editing !== null && editing !== "new" && editing.id === a.id) {
              return <Editor key={a.id} entry={editing} onClose={() => setEditing(null)} />;
            }
            return (
              <div className="li top" key={a.id}>
                <div className="main">
                  <div className="t">{a.label}</div>
                  {a.answer === "" ? (
                    <div className="ans muted">Not answered yet</div>
                  ) : hidden ? (
                    <button type="button" className="reveal" aria-label={`Reveal ${a.label}`} onClick={() => reveal(a.id)}>••••</button>
                  ) : (
                    <div className="ans">{a.answer}</div>
                  )}
                  <div className="xs muted">
                    Used {a.usage_count}×{a.aliases.length > 0 && ` · matches ${a.aliases.map((x) => `“${x}”`).join(", ")}`}
                  </div>
                </div>
                <button type="button" className="link-btn" aria-label={`Edit ${a.label}`} onClick={() => setEditing(a)}>Edit</button>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
