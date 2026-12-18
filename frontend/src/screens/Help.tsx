import { useQuery } from "@tanstack/react-query";
import { ChevronDown, MessageCircle } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { apiGet } from "../api/client";
import { openChat } from "../components/ChatWidget";
import { Skeleton } from "../components/Skeleton";
import { useUrlParams } from "../hooks";

interface HelpSection {
  id: string;
  title: string;
  body: string;
}
/** `/help`: the guide with search. Questions go to the chat bubble (ChatWidget). */
export default function Help() {
  const [params] = useUrlParams();
  const topic = params.get("topic");
  const [search, setSearch] = useState("");
  const [open, setOpen] = useState<Set<string>>(new Set());
  const scrolled = useRef<string | null>(null);

  const guide = useQuery({ queryKey: ["help"], queryFn: () => apiGet<{ sections: HelpSection[] }>("/api/help") });
  const sections = guide.data?.sections ?? [];
  const q = search.trim().toLowerCase();
  const shown = q ? sections.filter((s) => `${s.title}\n${s.body}`.toLowerCase().includes(q)) : sections;

  useEffect(() => {
    if (!topic || !sections.some((s) => s.id === topic)) return;
    setOpen((o) => (o.has(topic) ? o : new Set(o).add(topic)));
    if (scrolled.current === topic) return;
    scrolled.current = topic;
    // After the section has rendered open.
    setTimeout(() => document.getElementById(`help-${topic}`)?.scrollIntoView?.({ behavior: "smooth", block: "start" }), 0);
  }, [topic, sections.length]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="screen profile help">
      <h2>Help</h2>
      <button type="button" className="help-ask" onClick={() => openChat()}>
        <MessageCircle size={20} aria-hidden="true" />
        <span>
          <strong>Have a question?</strong>
          <span className="t-meta">Ask in the chat. Its button sits in the corner of every screen.</span>
        </span>
      </button>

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
      {guide.data && shown.length === 0 && <p className="muted">No help matches — try asking in the chat</p>}
      {shown.length > 0 && <div className="help-list">{shown.map((s) => {
        const isOpen = open.has(s.id);
        return (
          <section key={s.id} id={`help-${s.id}`} className="help-sec">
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
            {isOpen && <div className="help-body">{s.body.split(/\n{2,}/).map((p, i) => <p key={i}>{p}</p>)}</div>}
          </section>
        );
      })}</div>}
    </div>
  );
}
