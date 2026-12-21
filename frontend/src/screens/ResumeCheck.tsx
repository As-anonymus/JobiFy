import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { CircleAlert, CircleCheck, CircleX } from "lucide-react";
import { ApiError } from "../api/client";
import { useResumeVersions } from "../api/resume";
import { pdfHref, useChat, useJobSearch, useScore, useSuggest, type Check, type Extracted, type JobOption, type ScoreResult, type Target, type TurnResult } from "../api/resumeCheck";
import { ErrorState } from "../components/ErrorState";
import { Segmented } from "../components/Segmented";
import { Skeleton } from "../components/Skeleton";
import { useToast } from "../components/ToastHost";

const errorText = (e: unknown) => (e instanceof Error ? e.message : "Request failed");
const EXPIRED = "Chat expired — start again";

function Ring({ value }: { value: number }) {
  const r = 34;
  const c = 2 * Math.PI * r;
  return (
    <div className="rc-ring" role="img" aria-label={`Score ${value} out of 100`}>
      <svg viewBox="0 0 80 80" width="96" height="96" aria-hidden="true">
        <circle cx="40" cy="40" r={r} className="rc-track" />
        <circle cx="40" cy="40" r={r} className={`rc-fill ${value >= 80 ? "good" : value >= 60 ? "ok" : "low"}`}
          strokeDasharray={`${(c * value) / 100} ${c}`} transform="rotate(-90 40 40)" />
      </svg>
      <span className="rc-n">{value}</span>
    </div>
  );
}

const ICON = { pass: CircleCheck, warn: CircleAlert, fail: CircleX };

function Checks({ checks }: { checks: Check[] }) {
  return (
    <ul className="rc-checks" aria-label="Checks">
      {checks.map((c) => {
        const Icon = ICON[c.status];
        return (
          <li key={c.key} className={`rc-check ${c.status}`}>
            <Icon size={16} aria-label={c.status} />
            <div>
              <div className="t">{c.label} <span className="muted xs">{c.points}/{c.max_points}</span></div>
              {c.fix && <div className="xs muted">{c.fix}</div>}
            </div>
          </li>
        );
      })}
    </ul>
  );
}

function WhatWeRead({ x }: { x: Extracted }) {
  return (
    <details className="hub-panel rc-read">
      <summary>What we read from your resume</summary>
      <p className="xs muted">{x.words} words · {x.pages} {x.pages === 1 ? "page" : "pages"}</p>
      <p><b>{x.name || "No name found"}</b>{x.contact.length > 0 && <span className="muted"> · {x.contact.join(" · ")}</span>}</p>
      {x.sections.map((s, i) => (
        <div key={i} className="rc-sec">
          <div className="t">{s.title}</div>
          <ul>{s.items.map((it, j) => (
            <li key={j} className="xs"><span>{it.heading || "—"}</span><span className="muted">{it.dates ? ` · ${it.dates}` : ""}{it.bullets ? ` · ${it.bullets} bullets` : ""}</span></li>
          ))}</ul>
        </div>
      ))}
      {x.skills.length > 0 && <ul className="chips">{x.skills.map((s) => <li key={s} className="chip">{s}</li>)}</ul>}
      <details className="rc-raw">
        <summary>Raw text</summary>
        <pre>{x.raw_text}</pre>
      </details>
    </details>
  );
}

function JobPicker({ onPick, onPaste }: { onPick: (j: JobOption) => void; onPaste: (text: string) => void }) {
  const [q, setQ] = useState("");
  const [text, setText] = useState("");
  const jobs = useJobSearch(q, true);
  return (
    <div className="hub-panel rc-job">
      <div className="field"><input aria-label="Search your jobs" placeholder="Search your jobs" value={q} onChange={(e) => setQ(e.target.value)} /></div>
      <ul className="rc-jobs">
        {(jobs.data ?? []).map((j) => (
          <li key={j.app_id}><button type="button" className="pill" onClick={() => onPick(j)}>{`${j.title} · ${j.company}`}</button></li>
        ))}
      </ul>
      <div className="field">
        <textarea aria-label="Or paste a job description" placeholder="Or paste a job description" rows={4} value={text} onChange={(e) => setText(e.target.value)} />
      </div>
      <button type="button" className="btn sec" disabled={!text.trim()} onClick={() => onPaste(text.trim())}>Use this description</button>
    </div>
  );
}

type Line = { who: "me" | "ai" | "note"; text: string };

/** Resume (`/resume`): an ATS-readiness score, what was read, suggestions, and an AI chat that edits a draft. */
export default function ResumeCheck() {
  const { show } = useToast();
  const versions = useResumeVersions();
  const [version, setVersion] = useState<number | undefined>(undefined);
  const [mode, setMode] = useState<"general" | "job">("general");
  const [job, setJob] = useState<{ app_id?: number; job_text?: string; label: string } | null>(null);
  const target: Target = useMemo(() => {
    const t: Target = version ? { version } : {};
    if (mode === "job" && job?.app_id) t.app_id = job.app_id;
    if (mode === "job" && job?.job_text) t.job_text = job.job_text;
    return t;
  }, [version, mode, job]);
  const score = useScore(target);
  const suggest = useSuggest();
  const chat = useChat();
  const [sid, setSid] = useState<string | null>(null);
  const [lines, setLines] = useState<Line[]>([]);
  const [turn, setTurn] = useState<TurnResult | null>(null);
  const [message, setMessage] = useState("");
  const busy = chat.start.isPending || chat.send.isPending || chat.undo.isPending || chat.reset.isPending;

  const clearChat = () => {
    if (sid) void chat.discard(sid);
    setSid(null);
    setTurn(null);
    setLines([]);
  };
  const retarget = (fn: () => void) => {
    clearChat();
    suggest.reset();
    fn();
  };
  const fail = (e: unknown) => {
    if (e instanceof ApiError && e.status === 410) {
      setSid(null);
      setTurn(null);
      setLines([{ who: "note", text: EXPIRED }]);
    } else {
      setLines((l) => [...l, { who: "note", text: errorText(e) }]);
    }
  };

  const ask = async (text: string, fromSuggestion = false) => {
    if (!text.trim() || busy) return;
    setLines((l) => [...l, { who: "me", text }]);
    setMessage("");
    try {
      const id = sid ?? (await chat.start.mutateAsync(target)).session_id;
      setSid(id);
      const got = await chat.send.mutateAsync({ id, message: text, fromSuggestion });
      setTurn(got);
      if (got.reply) setLines((l) => [...l, { who: "ai", text: got.reply }]);
    } catch (e) {
      fail(e);
    }
  };
  const step = async (kind: "undo" | "reset") => {
    if (!sid) return;
    try {
      setTurn(await chat[kind].mutateAsync(sid));
      setLines((l) => [...l, { who: "note", text: kind === "undo" ? "Undid the last change" : "Back to the start" }]);
    } catch (e) {
      fail(e);
    }
  };
  const update = () => {
    if (!sid || !turn) return;
    const warn = turn.warnings.length ? `\n\nCheck these first:\n- ${turn.warnings.join("\n- ")}` : "";
    if (!window.confirm(`Robots will upload this resume from now on.${warn}`)) return;
    chat.update.mutate(sid, {
      onSuccess: ({ number }) => show({ text: `Saved as v${number} and set as default` }),
      onError: (e) => (e instanceof ApiError && e.status === 410 ? fail(e) : show({ text: errorText(e) })),
    });
  };

  const shown: ScoreResult | undefined = turn?.score ?? score.data;
  const extracted = score.data?.extracted;
  return (
    <div className="screen profile rc">
      <h2>Resume check</h2>
      <p className="xs muted">An estimate of how applicant tracking systems read your resume. Your original is never changed.</p>
      <fieldset className="rc-top" disabled={busy}>
        <label className="field">
          <span className="xs muted">Resume</span>
          <select aria-label="Resume version" value={version ?? ""} onChange={(e) => retarget(() => setVersion(e.target.value ? Number(e.target.value) : undefined))}>
            <option value="">Default</option>
            {(versions.data ?? []).map((v) => (
              <option key={v.number} value={v.number}>{`v${v.number} · ${v.label || v.job_title || "Original"}${v.is_default ? " (default)" : ""}`}</option>
            ))}
          </select>
        </label>
        <Segmented label="Check" value={mode} onChange={(m) => retarget(() => setMode(m))}
          options={[{ value: "general", label: "General" }, { value: "job", label: "Against a job" }]} />
      </fieldset>
      {mode === "job" && <fieldset className="rc-plain" disabled={busy}>{job ? (
        <p className="rc-picked">Against <b>{job.label}</b> <button type="button" className="pill" onClick={() => retarget(() => setJob(null))}>Change</button></p>
      ) : (
        <JobPicker onPick={(j) => retarget(() => setJob({ app_id: j.app_id, label: `${j.title} · ${j.company}` }))}
          onPaste={(t) => retarget(() => setJob({ job_text: t, label: "the pasted description" }))} />
      )}</fieldset>}

      {score.isError && <ErrorState message={errorText(score.error)} onRetry={() => score.refetch()} />}
      {score.isPending && <Skeleton block lines={3} />}
      {shown && (
        <section className="hub" aria-label="Score">
          <div className="rc-score">
            <Ring value={shown.score} />
            <div>
              <div className="t">{turn ? "Draft score" : "Score"}</div>
              <div className="xs muted">Format {shown.format_score}/100</div>
              {shown.coverage !== null && <span className="chip c-acc">{`Keywords ${shown.coverage}%`}</span>}
            </div>
          </div>
          {shown.missing.length > 0 && (
            <div className="rc-missing">
              <div className="xs muted">Missing from your resume (add only what you really have):</div>
              <ul className="chips">{shown.missing.map((k) => <li key={k} className="chip">{k}</li>)}</ul>
            </div>
          )}
          <Checks checks={shown.checks} />
        </section>
      )}
      {extracted && <WhatWeRead x={extracted} />}

      <section className="hub" aria-label="Suggestions">
        <h3 className="hub-title">Suggestions</h3>
        {!suggest.data && (
          <button type="button" className="btn sec" disabled={suggest.isPending} onClick={() => suggest.mutate(target)}>
            {suggest.isPending ? "Thinking…" : "Get AI suggestions"}
          </button>
        )}
        {suggest.isError && <p className="xs muted">{errorText(suggest.error)}</p>}
        {suggest.data && (
          <ul className="rc-sugs">
            {suggest.data.suggestions.map((s, i) => (
              <li key={i} className="hub-panel">
                <div className="t">{s.title}</div>
                <div className="xs muted">{s.detail}</div>
                <button type="button" className="pill" disabled={busy} aria-label={`Ask AI to do this: ${s.title}`} onClick={() => void ask(`${s.title}: ${s.detail}`, true)}>Ask AI to do this</button>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="hub" aria-label="Edit with AI">
        <h3 className="hub-title">Edit with AI</h3>
        <div className="hub-panel rc-chat">
          {lines.length === 0 && <p className="xs muted">Ask for a change, like “make the summary two lines” or “I also know Docker, add it to skills”.</p>}
          <ul className="rc-lines">{lines.map((l, i) => <li key={i} className={`rc-line ${l.who}`}>{l.text}</li>)}</ul>
          {busy && <p className="xs muted">Working on it…</p>}
          <div className="field">
            <textarea aria-label="Ask the AI to change your resume" rows={2} maxLength={2000} value={message}
              onChange={(e) => setMessage(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); void ask(message); } }} />
          </div>
          <div className="btns">
            <button type="button" className="btn pri" disabled={busy || !message.trim()} onClick={() => void ask(message)}>Send</button>
            {turn && turn.turns > 0 && <button type="button" className="btn sec" disabled={busy} onClick={() => void step("undo")}>Undo</button>}
            {turn && turn.turns > 0 && <button type="button" className="btn sec" disabled={busy} onClick={() => void step("reset")}>Reset</button>}
          </div>
        </div>
        {turn && sid && turn.turns > 0 && (
          <div className="hub-panel rc-draft">
            <a className="pill" href={turn.pdf_url} target="_blank" rel="noopener noreferrer">Preview PDF</a>
            {turn.warnings.length > 0 && (
              <ul className="rc-warn">{turn.warnings.map((w) => <li key={w} className="xs">{w}</li>)}</ul>
            )}
            {turn.changed.length > 0 && (
              <details>
                <summary>What changed ({turn.changed.length})</summary>
                <ul className="rc-changed">{turn.changed.map((c, i) => (
                  <li key={i} className="xs">{c.before && <div className="muted"><s>{c.before}</s></div>}<div>{c.after}</div></li>
                ))}</ul>
              </details>
            )}
            <div className="btns">
              <button type="button" className="btn pri" disabled={chat.update.isPending} onClick={update}>Update</button>
              <a className="btn sec" href={pdfHref(sid, true)}>Export</a>
            </div>
          </div>
        )}
      </section>
      <p className="xs muted"><Link to="/profile/resume">Resume versions ›</Link></p>
    </div>
  );
}
