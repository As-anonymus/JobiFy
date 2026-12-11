import { useMutation, useQuery } from "@tanstack/react-query";
import { ChevronDown } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { ApiError, apiGet, apiSend } from "../api/client";
import type { ApplicationCard } from "../api/types";
import { Skeleton } from "../components/Skeleton";
import { useUrlParams } from "../hooks";

interface HelpSection {
  id: string;
  title: string;
  body: string;
}
interface Answer {
  answer: string;
  sources: string[];
}

const NO_AI = "Ask needs an AI key (Profile → Connections). Showing matching help instead.";

/** `/help`: the guide with search, and Ask: an AI answer grounded in the guide (and, with `?app=`, one job). */
export default function Help() {
  const [params, update] = useUrlParams();
  const topic = params.get("topic");
  const appParam = Number(params.get("app"));
  const appId = Number.isInteger(appParam) && appParam > 0 ? appParam : null;
  const [search, setSearch] = useState("");
  const [question, setQuestion] = useState("");
  const [open, setOpen] = useState<Set<string>>(new Set());
  const [result, setResult] = useState<Answer | null>(null);
  const [notice, setNotice] = useState<{ text: string; error: boolean } | null>(null);
  const scrolled = useRef<string | null>(null);

  const guide = useQuery({ queryKey: ["help"], queryFn: () => apiGet<{ sections: HelpSection[] }>("/api/help") });
  const job = useQuery({
    queryKey: ["application", String(appId)],
    queryFn: () => apiGet<ApplicationCard>(`/api/applications/${appId}`),
    enabled: appId !== null,
    retry: false,
  });

  const sections = guide.data?.sections ?? [];
  const q = search.trim().toLowerCase();
  const shown = q ? sections.filter((s) => `${s.title}\n${s.body}`.toLowerCase().includes(q)) : sections;

  const reveal = (id: string) => {
    setSearch("");
    setOpen((o) => new Set(o).add(id));
    scrolled.current = null;
    update({ topic: id });
  };
  useEffect(() => {
    if (!topic || !sections.some((s) => s.id === topic)) return;
    setOpen((o) => (o.has(topic) ? o : new Set(o).add(topic)));
    if (scrolled.current === topic) return;
    scrolled.current = topic;
    // After the section has rendered open.
    setTimeout(() => document.getElementById(`help-${topic}`)?.scrollIntoView?.({ behavior: "smooth", block: "start" }), 0);
  }, [topic, sections.length]); // eslint-disable-line react-hooks/exhaustive-deps

  const ask = useMutation({
    mutationFn: (text: string) =>
      apiSend<Answer>("POST", "/api/help/ask", { question: text, ...(appId !== null ? { app_id: appId } : {}) }),
    onMutate: () => {
      setNotice(null);
      setResult(null);
    },
    onSuccess: (r) => setResult(r),
    onError: (e, text) => {
      if (e instanceof ApiError && e.status === 409) {
        setNotice({ text: NO_AI, error: false });
        setSearch(text);
      } else {
        setNotice({ text: e instanceof Error && e.message ? e.message : "Couldn't ask", error: true });
      }
    },
  });
  const titleOf = (id: string) => sections.find((s) => s.id === id)?.title ?? id;
  const canAsk = question.trim().length > 0 && !ask.isPending;

  return (
    <div className="screen help">
      <h2>Help</h2>
      <section className="card help-ask" aria-label="Ask">
        <h3 className="t-section">Ask</h3>
        {appId !== null && (
          <span className="chip c-acc help-about">
            {job.data ? `About: ${job.data.job.company} – ${job.data.job.title}` : "About: this job"}
            <button type="button" aria-label="Remove job" onClick={() => update({ app: null })}>×</button>
          </span>
        )}
        <textarea
          aria-label="Your question"
          rows={3}
          maxLength={500}
          placeholder="Ask how something works…"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
        />
        <div className="btns">
          <button type="button" className="btn pri" disabled={!canAsk} onClick={() => ask.mutate(question.trim())}>
            {ask.isPending ? "Asking…" : "Ask"}
          </button>
        </div>
        {notice && <p className={notice.error ? "err-text" : "t-meta"} role={notice.error ? "alert" : "status"}>{notice.text}</p>}
        {result && (
          <div className="help-answer" aria-label="Answer">
            <p>{result.answer}</p>
            {result.sources.length > 0 && (
              <p className="t-meta">
                See:{" "}
                {result.sources.map((id, i) => (
                  <span key={id}>
                    {i > 0 && ", "}
                    <a href={`#help-${id}`} onClick={(e) => { e.preventDefault(); reveal(id); }}>{titleOf(id)}</a>
                  </span>
                ))}
              </p>
            )}
          </div>
        )}
      </section>

      <input
        type="search"
        className="search"
        aria-label="Search help"
        placeholder="Search help"
        value={search}
        onChange={(e) => setSearch(e.target.value)}
      />
      {guide.isError && <p className="muted">{guide.error instanceof Error ? guide.error.message : "Failed to load"}</p>}
      {!guide.data && !guide.isError && <Skeleton block lines={4} />}
      {guide.data && shown.length === 0 && <p className="muted">No help matches — try Ask</p>}
      {shown.map((s) => {
        const isOpen = open.has(s.id);
        return (
          <section key={s.id} id={`help-${s.id}`} className="card help-sec">
            <h3>
              <button
                type="button"
                className="sect-toggle"
                aria-expanded={isOpen}
                onClick={() => setOpen((o) => { const n = new Set(o); if (isOpen) n.delete(s.id); else n.add(s.id); return n; })}
              >
                {s.title}
                <ChevronDown size={18} aria-hidden="true" className={isOpen ? "chev open" : "chev"} />
              </button>
            </h3>
            {isOpen && s.body.split(/\n{2,}/).map((p, i) => <p key={i}>{p}</p>)}
          </section>
        );
      })}
    </div>
  );
}
