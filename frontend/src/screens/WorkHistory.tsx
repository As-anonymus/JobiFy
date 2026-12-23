import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { apiGet, apiSend } from "../api/client";
import type { EducationItem, WorkHistory as History, WorkItem } from "../api/types";
import { Skeleton } from "../components/Skeleton";
import { useToast } from "../components/Toast";

const NEW_JOB: WorkItem = { title: "", company: "", location: "", start: "", end: "", current: false, description: "" };
const NEW_SCHOOL: EducationItem = { school: "", degree: "", field: "", start: "", end: "", grade: "" };

function Text({ label, value, onChange, placeholder, numeric }: {
  label: string; value: string; onChange: (v: string) => void; placeholder?: string; numeric?: boolean;
}) {
  return (
    <label className="field">
      <span className="k">{label}</span>
      <input value={value} placeholder={placeholder} inputMode={numeric ? "numeric" : undefined} onChange={(e) => onChange(e.target.value)} />
    </label>
  );
}

/** Safari on a Mac has no month picker, so a month is typed: "2021-07" or "07/2021", kept as 2021-07. */
export function toMonth(v: string): string {
  const s = v.trim();
  const my = /^(\d{1,2})\s*[/.-]\s*(\d{4})$/.exec(s);
  if (my) return `${my[2]}-${my[1].padStart(2, "0")}`;
  const ym = /^(\d{4})\s*[/.-]\s*(\d{1,2})$/.exec(s);
  return ym ? `${ym[1]}-${ym[2].padStart(2, "0")}` : s;
}
const isMonth = (v: string) => v === "" || /^\d{4}-(0[1-9]|1[0-2])$/.test(v);
const isYear = (v: string) => v === "" || /^\d{4}$/.test(v);

/** The first thing that stops the list from being saved, in words; null when it is fine. */
function problem(h: History): string | null {
  for (const [i, w] of h.work.entries()) {
    const at = w.company || w.title || `Job ${i + 1}`;
    if (!w.title.trim() || !w.company.trim()) return `${at}: enter the job title and the company`;
    if (!isMonth(w.start) || !isMonth(w.end)) return `${at}: write dates as month/year, like 07/2021`;
    if (!w.current && w.start && w.end && w.end < w.start) return `${at}: the end is before the start`;
  }
  for (const [i, e] of h.education.entries()) {
    const at = e.school || e.degree || `School ${i + 1}`;
    if (!e.school.trim()) return `${at}: enter the school or university`;
    if (!isYear(e.start) || !isYear(e.end)) return `${at}: write years with four digits, like 2018`;
    if (e.start && e.end && e.end < e.start) return `${at}: the end is before the start`;
  }
  return null;
}

/** Months as the server wants them, and no end date for a current job. */
const tidy = (h: History): History => ({
  work: h.work.map((w) => ({ ...w, start: toMonth(w.start), end: w.current ? "" : toMonth(w.end) })),
  education: h.education.map((e) => ({ ...e, start: e.start.trim(), end: e.end.trim() })),
});

function Editor({ saved }: { saved: History }) {
  const [form, setForm] = useState(saved);
  const [error, setError] = useState<string | null>(null);
  const [suggested, setSuggested] = useState(false);
  const qc = useQueryClient();
  const toast = useToast();
  const change = (next: History) => { setForm(next); setError(null); };
  const job = (i: number, part: Partial<WorkItem>) =>
    change({ ...form, work: form.work.map((w, n) => (n === i ? { ...w, ...part } : w)) });
  const school = (i: number, part: Partial<EducationItem>) =>
    change({ ...form, education: form.education.map((e, n) => (n === i ? { ...e, ...part } : e)) });
  const empty = form.work.length === 0 && form.education.length === 0;

  const suggest = useMutation({
    mutationFn: () => apiGet<History>("/api/history/suggestions"),
    onSuccess: (h) => {
      if (h.work.length === 0 && h.education.length === 0) return toast("Nothing could be read from your resume. Add them by hand.");
      change(h);
      setSuggested(true);
    },
    onError: (e) => toast(e instanceof Error ? e.message : "Request failed"),
  });
  const save = useMutation({
    mutationFn: (h: History) => apiSend<History>("PUT", "/api/history", h),
    onSuccess: (h) => {
      qc.setQueryData(["history"], h);
      setForm(h);
      setSuggested(false);
      toast("Saved");
    },
    onError: (e) => setError(e instanceof Error ? e.message : "Request failed"),
  });
  const submit = () => {
    const h = tidy(form);
    const wrong = problem(h);
    setError(wrong);
    if (!wrong) save.mutate(h);
  };

  return (
    <form onSubmit={(e) => { e.preventDefault(); submit(); }}>
      {empty && (
        <button type="button" className="btn" disabled={suggest.isPending} onClick={() => suggest.mutate()}>
          Read them from my resume
        </button>
      )}
      {suggested && <p className="muted" role="status">Read from your resume. Check every line, then save.</p>}

      <h3>Work</h3>
      {form.work.map((w, i) => (
        <fieldset key={i} className="card" aria-label={`Job ${i + 1}`}>
          <Text label="Job title" value={w.title} onChange={(title) => job(i, { title })} />
          <Text label="Company" value={w.company} onChange={(company) => job(i, { company })} />
          <Text label="Location" value={w.location} onChange={(location) => job(i, { location })} />
          <Text label="From" placeholder="MM/YYYY" value={w.start} onChange={(start) => job(i, { start })} />
          <label className="field">
            <span className="k">I work here now</span>
            <input type="checkbox" checked={w.current} onChange={(e) => job(i, { current: e.target.checked })} />
          </label>
          {!w.current && <Text label="To" placeholder="MM/YYYY" value={w.end} onChange={(end) => job(i, { end })} />}
          <label className="field">
            <span className="k">What you did</span>
            <textarea rows={4} maxLength={4000} value={w.description} onChange={(e) => job(i, { description: e.target.value })} />
          </label>
          <button type="button" className="link-btn" aria-label={`Remove job ${i + 1}`}
            onClick={() => change({ ...form, work: form.work.filter((_, n) => n !== i) })}>Remove</button>
        </fieldset>
      ))}
      <button type="button" className="btn" onClick={() => change({ ...form, work: [...form.work, NEW_JOB] })}>+ Add job</button>

      <h3>Education</h3>
      {form.education.map((e, i) => (
        <fieldset key={i} className="card" aria-label={`School ${i + 1}`}>
          <Text label="School or university" value={e.school} onChange={(v) => school(i, { school: v })} />
          <Text label="Degree" value={e.degree} onChange={(degree) => school(i, { degree })} />
          <Text label="Field of study" value={e.field} onChange={(field) => school(i, { field })} />
          <Text label="First year" placeholder="YYYY" numeric value={e.start} onChange={(start) => school(i, { start })} />
          <Text label="Last year" placeholder="YYYY" numeric value={e.end} onChange={(end) => school(i, { end })} />
          <Text label="Grade" value={e.grade} onChange={(grade) => school(i, { grade })} />
          <button type="button" className="link-btn" aria-label={`Remove school ${i + 1}`}
            onClick={() => change({ ...form, education: form.education.filter((_, n) => n !== i) })}>Remove</button>
        </fieldset>
      ))}
      <button type="button" className="btn" onClick={() => change({ ...form, education: [...form.education, NEW_SCHOOL] })}>+ Add school</button>

      {error && <div className="err" role="alert">{error}</div>}
      <div className="btns">
        <button type="submit" className="btn pri" disabled={save.isPending}>Save</button>
      </div>
    </form>
  );
}

export default function WorkHistory() {
  const saved = useQuery({ queryKey: ["history"], queryFn: () => apiGet<History>("/api/history"), refetchOnWindowFocus: false });
  return (
    <div className="screen">
      <Link className="back" to="/profile">← Back to Profile</Link>
      <h2>My work and education</h2>
      <p className="muted">
        Workday fills its form by reading your resume and often gets it wrong. JobiFy corrects each job and school
        there from this list. Newest first.
      </p>
      {saved.isError ? <p className="muted">{saved.error instanceof Error ? saved.error.message : "Request failed"}</p>
        : saved.data ? <Editor saved={saved.data} /> : <Skeleton block lines={4} />}
    </div>
  );
}
