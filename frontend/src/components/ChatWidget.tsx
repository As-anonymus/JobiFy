import { useMutation, useQuery } from "@tanstack/react-query";
import { ArrowUp, BookOpen, MessageCircle, X } from "lucide-react";
import { useEffect, useRef, useState, type CSSProperties } from "react";
import { Link, matchPath, useLocation } from "react-router-dom";
import { ApiError, apiGet, apiSend } from "../api/client";
import type { ApplicationCard } from "../api/types";
import { useMedia } from "./nav";
import { useDragPosition, type Pos } from "./useDragPosition";

interface HelpSection {
  id: string;
  title: string;
  body: string;
}
interface Answer {
  answer: string;
  sources: string[];
}
interface Msg {
  id: number;
  from: "me" | "bot";
  text: string;
  sources?: string[];
  error?: boolean;
}

/** Fired by "Ask about this job" (JobDetails) to open the chat about one job. */
export const ASK_EVENT = "jobapp:ask";
export function openChat(appId?: number) {
  window.dispatchEvent(new CustomEvent(ASK_EVENT, { detail: { appId } }));
}

const SUGGESTIONS = [
  "Why did a job go back to Review?",
  "How do follow-up emails work?",
  "What does Take over do?",
];
const NO_AI = "Ask needs an AI key (Profile → Email & AI). These help sections may answer it:";
const JOB_ROUTES = ["/tracker/:appId", "/job/:appId"];

/** Guide sections that share a word (4+ letters) with the question, best first. */
function matching(sections: HelpSection[], question: string): string[] {
  const words = question.toLowerCase().match(/[a-z]{4,}/g) ?? [];
  return sections
    .map((s) => {
      const text = `${s.title}\n${s.body}`.toLowerCase();
      return { id: s.id, hits: words.filter((w) => text.includes(w)).length };
    })
    .filter((s) => s.hits > 0)
    .sort((a, b) => b.hits - a.hits)
    .slice(0, 3)
    .map((s) => s.id);
}

/** Desktop: the panel opens beside a moved bubble — above or below it, on its side of the screen. */
function panelBeside(p: Pos, size: number): CSSProperties {
  const gap = 14;
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const style: CSSProperties = p.x + size / 2 > vw / 2 ? { right: vw - p.x - size, left: "auto" } : { left: p.x, right: "auto" };
  const above = p.y + size / 2 > vh / 2;
  const room = (above ? p.y : vh - p.y - size) - gap - 12;
  return {
    ...style,
    ...(above ? { bottom: vh - p.y + gap, top: "auto" } : { top: p.y + size + gap, bottom: "auto" }),
    height: Math.max(320, Math.min(620, room)),
  };
}

/** The floating "Ask" bubble in the bottom corner: a small chat grounded in the Help guide (and, on a job's page, that job). */
export function ChatWidget() {
  const { pathname } = useLocation();
  const [open, setOpen] = useState(false);
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [draft, setDraft] = useState("");
  const wide = useMedia("(min-width: 900px)");
  const size = wide ? 58 : 54;
  const drag = useDragPosition(size);
  // The job the chat is about: follows the job page you're on, unless removed or set by "Ask about this job".
  const routeJob = JOB_ROUTES.map((p) => matchPath(p, pathname)).find(Boolean)?.params.appId;
  const [pinned, setPinned] = useState<number | null>(null);
  const [dropped, setDropped] = useState<string | null>(null);
  const routeId = routeJob && /^\d+$/.test(routeJob) && dropped !== pathname ? Number(routeJob) : null;
  const appId = pinned ?? routeId;
  const listRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const nextId = useRef(1);

  useEffect(() => {
    const onAsk = (e: Event) => {
      const id = (e as CustomEvent<{ appId?: number }>).detail?.appId;
      setPinned(typeof id === "number" ? id : null);
      setOpen(true);
    };
    window.addEventListener(ASK_EVENT, onAsk);
    return () => window.removeEventListener(ASK_EVENT, onAsk);
  }, []);
  // A pinned job lasts until you leave its page.
  useEffect(() => setPinned(null), [pathname]);
  useEffect(() => {
    if (!open) return;
    inputRef.current?.focus();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  const guide = useQuery({
    queryKey: ["help"],
    queryFn: () => apiGet<{ sections: HelpSection[] }>("/api/help"),
    enabled: open,
  });
  const job = useQuery({
    queryKey: ["application", String(appId)],
    queryFn: () => apiGet<ApplicationCard>(`/api/applications/${appId}`),
    enabled: open && appId !== null,
    retry: false,
  });
  const sections = guide.data?.sections ?? [];
  const titleOf = (id: string) => sections.find((s) => s.id === id)?.title ?? id;

  const add = (m: Omit<Msg, "id">) => setMsgs((all) => [...all, { ...m, id: nextId.current++ }]);
  const ask = useMutation({
    mutationFn: (text: string) =>
      apiSend<Answer>("POST", "/api/help/ask", { question: text, ...(appId !== null ? { app_id: appId } : {}) }),
    onSuccess: (r) => add({ from: "bot", text: r.answer, sources: r.sources }),
    onError: (e, text) => {
      if (e instanceof ApiError && e.status === 409) add({ from: "bot", text: NO_AI, sources: matching(sections, text) });
      else add({ from: "bot", text: e instanceof Error && e.message ? e.message : "Couldn't ask", error: true });
    },
  });
  const send = (text: string) => {
    const q = text.trim();
    if (!q || ask.isPending) return;
    add({ from: "me", text: q });
    setDraft("");
    ask.mutate(q);
  };

  useEffect(() => {
    const el = listRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [msgs.length, ask.isPending, open]);

  if (matchPath("/takeover/:appId", pathname)) return null;

  return (
    <>
      {open && (
        <section className="chat" role="dialog" aria-label="Ask about the app" style={wide && drag.pos ? panelBeside(drag.pos, size) : undefined}>
          <header className="chat-head">
            <span className="chat-av" aria-hidden="true"><i /><i /><i /></span>
            <div className="chat-who">
              <strong>Ask</strong>
              <span>Answers from the app's help guide</span>
            </div>
            <Link to="/help" className="chat-icon" aria-label="Help guide" title="Help guide" onClick={() => setOpen(false)}>
              <BookOpen size={18} />
            </Link>
            <button type="button" className="chat-icon" aria-label="Close" onClick={() => setOpen(false)}>
              <X size={18} />
            </button>
          </header>

          <div className="chat-body" ref={listRef} aria-live="polite">
            {msgs.length === 0 && (
              <div className="chat-hello">
                <p className="chat-bubble bot">Hi! Ask me how any part of the app works — a screen, a status, a setting.</p>
                <div className="chat-sugs">
                  {SUGGESTIONS.map((s) => (
                    <button key={s} type="button" className="chat-sug" onClick={() => send(s)}>{s}</button>
                  ))}
                </div>
              </div>
            )}
            {msgs.map((m) => (
              <div key={m.id} className={`chat-row ${m.from}`}>
                <div className={`chat-bubble ${m.from}${m.error ? " err" : ""}`} role={m.error ? "alert" : undefined}>
                  {m.text}
                  {m.sources && m.sources.length > 0 && (
                    <div className="chat-srcs" aria-label="Sources">
                      {m.sources.map((id) => (
                        <Link key={id} to={`/help?topic=${id}`} className="chat-src" onClick={() => setOpen(false)}>
                          {titleOf(id)}
                        </Link>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            ))}
            {ask.isPending && (
              <div className="chat-row bot">
                <div className="chat-bubble bot chat-typing" aria-label="Thinking">
                  <i /><i /><i />
                </div>
              </div>
            )}
          </div>

          <footer className="chat-foot">
            {appId !== null && (
              <span className="chat-about">
                {job.data ? `About: ${job.data.job.company} – ${job.data.job.title}` : "About: this job"}
                <button
                  type="button"
                  aria-label="Remove job"
                  onClick={() => { setPinned(null); setDropped(pathname); }}
                >
                  <X size={12} />
                </button>
              </span>
            )}
            <form className="chat-input" onSubmit={(e) => { e.preventDefault(); send(draft); }}>
              <textarea
                ref={inputRef}
                aria-label="Your question"
                rows={1}
                maxLength={500}
                placeholder="Ask a question…"
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey) {
                    e.preventDefault();
                    send(draft);
                  }
                }}
              />
              <button type="submit" className="chat-send" aria-label="Send" disabled={!draft.trim() || ask.isPending}>
                <ArrowUp size={18} />
              </button>
            </form>
          </footer>
        </section>
      )}
      <button
        type="button"
        className={`chat-fab${open ? " open" : ""}${drag.dragging ? " dragging" : ""}${drag.pos ? " moved" : ""}`}
        aria-label={open ? "Close chat" : "Ask a question"}
        aria-expanded={open}
        title="Tap to ask · drag to move"
        style={drag.pos ? { left: drag.pos.x, top: drag.pos.y, right: "auto", bottom: "auto" } : undefined}
        {...drag.handlers}
        onClick={() => {
          if (!drag.wasDragged()) setOpen((o) => !o);
        }}
      >
        {open ? <X size={18} /> : <MessageCircle size={19} strokeWidth={1.75} />}
      </button>
    </>
  );
}
