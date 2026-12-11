import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { apiGet, apiSend } from "../api/client";
import type { CompanyInfo } from "../api/types";
import { RatingBadge } from "../components/CompanyBits";
import { ErrorState } from "../components/ErrorState";
import { logoColor, ReviewCard } from "../components/JobCard";
import { Skeleton } from "../components/Skeleton";
import { useToast } from "../components/ToastHost";

const SUGGESTED = ["Dream", "Avoid", "Applied before", "Product", "Service"];
const MAX_TAGS = 8;
const MAX_LEN = 24;

/** One employer: its rating (with a link to the reviews), its tags (auto ones can be hidden, own ones
 * added and removed) and every job the app has there. */
export default function CompanyPage() {
  const { key = "" } = useParams();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const toast = useToast();
  const [draft, setDraft] = useState("");
  const path = `/api/companies/${encodeURIComponent(key)}`;
  const q = useQuery({ queryKey: ["company", key], queryFn: () => apiGet<CompanyInfo>(path) });
  const save = useMutation({
    mutationFn: (body: { user_tags: string[]; removed_tags: string[] }) => apiSend<CompanyInfo>("PUT", `${path}/tags`, body),
    onSuccess: (data) => {
      qc.setQueryData(["company", key], data);
      // Cards elsewhere carry the tags too.
      qc.invalidateQueries({ queryKey: ["review"] });
      qc.invalidateQueries({ queryKey: ["applications"] });
      qc.invalidateQueries({ queryKey: ["application"] });
    },
    onError: (e) => toast.show({ text: e instanceof Error ? e.message : "Could not save tags" }),
  });

  if (q.isPending) return <div className="screen"><Skeleton /></div>;
  if (q.isError || !q.data) {
    return <div className="screen"><ErrorState message="Could not load this company" onRetry={() => q.refetch()} /></div>;
  }
  const c = q.data;
  const own = c.user_tags;
  const put = (user_tags: string[], removed_tags: string[]) => save.mutate({ user_tags, removed_tags });
  const remove = (tag: string) => {
    if (c.auto_tags.includes(tag)) put(own, [...c.removed_tags, tag]);
    else put(own.filter((t) => t !== tag), c.removed_tags);
  };
  const add = (raw: string) => {
    const tag = raw.trim().replace(/\s+/g, " ");
    if (!tag || tag.length > MAX_LEN) return;
    setDraft("");
    if (c.removed_tags.some((t) => t.toLowerCase() === tag.toLowerCase())) {
      put(own, c.removed_tags.filter((t) => t.toLowerCase() !== tag.toLowerCase()));
    } else if (!c.tags.some((t) => t.toLowerCase() === tag.toLowerCase())) {
      put([...own, tag], c.removed_tags);
    }
  };
  const suggestions = SUGGESTED.filter((s) => !c.tags.some((t) => t.toLowerCase() === s.toLowerCase()));
  const full = own.length >= MAX_TAGS;

  return (
    <div className="screen company">
      <button type="button" className="back" onClick={() => navigate(-1)}>‹ Back</button>
      <div className="co-head">
        <div className="logo" aria-hidden="true" style={{ background: logoColor(c.name) }}>{c.name.charAt(0).toUpperCase()}</div>
        <div>
          <h2>{c.name}</h2>
          {c.rating != null ? (
            <div className="t-meta">
              <RatingBadge company={c} />
              {c.rating_url && (
                <> · <a href={c.rating_url} target="_blank" rel="noopener noreferrer">Read reviews on AmbitionBox ↗</a></>
              )}
            </div>
          ) : (
            <div className="t-meta">No rating yet — it appears when Naukri shows one with this company's jobs.</div>
          )}
        </div>
      </div>

      <h3>Tags</h3>
      <div className="card">
        {c.tags.length > 0 ? (
          <ul className="co-tags" aria-label="Company tags">
            {c.tags.map((t) => (
              <li key={t} className="chip c-co">
                {t}
                <button type="button" aria-label={`Remove ${t}`} disabled={save.isPending} onClick={() => remove(t)}>×</button>
              </li>
            ))}
          </ul>
        ) : (
          <p className="muted">No tags yet.</p>
        )}
        <form className="co-add" onSubmit={(e) => { e.preventDefault(); add(draft); }}>
          <input
            aria-label="New tag"
            placeholder={full ? `Up to ${MAX_TAGS} own tags` : "Add a tag, e.g. Dream"}
            maxLength={MAX_LEN}
            value={draft}
            disabled={full}
            onChange={(e) => setDraft(e.target.value)}
          />
          <button type="submit" className="btn sec" disabled={full || !draft.trim() || save.isPending}>Add</button>
        </form>
        {!full && suggestions.length > 0 && (
          <div className="fgroup" role="group" aria-label="Suggested tags">
            {suggestions.map((s) => (
              <button key={s} type="button" className="chip" disabled={save.isPending} onClick={() => add(s)}>+ {s}</button>
            ))}
          </div>
        )}
        {c.removed_tags.length > 0 && (
          <div className="co-hidden xs muted">
            Hidden: {c.removed_tags.map((t, i) => (
              <span key={t}>{i > 0 && ", "}<button type="button" className="linkish" onClick={() => add(t)}>{t} (show)</button></span>
            ))}
          </div>
        )}
        <p className="xs muted">Fortune 500, MNC and similar tags come from a built-in list and may be out of date — remove any that are wrong.</p>
      </div>

      <h3>{c.applications.length === 1 ? "1 job here" : `${c.applications.length} jobs here`}</h3>
      <div className="co-jobs">
        {c.applications.map((a) => <ReviewCard key={a.id} card={a} note={a.status === "matched" ? undefined : a.chips[0] ?? a.status} />)}
      </div>
    </div>
  );
}
