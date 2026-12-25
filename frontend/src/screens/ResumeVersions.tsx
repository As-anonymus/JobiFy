import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { FileText } from "lucide-react";
import { useResumePrompt, useResumeVersions, useSavePrompt, useUploadResume, useVersionActions, type ResumeVersion } from "../api/resume";
import { EmptyState } from "../components/EmptyState";
import { ErrorState } from "../components/ErrorState";
import { Skeleton } from "../components/Skeleton";
import { useToast } from "../components/ToastHost";

const shortDate = (iso: string) => new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
const errorText = (e: unknown) => (e instanceof Error ? e.message : "Request failed");

function VersionRow({ v }: { v: ResumeVersion }) {
  const { show } = useToast();
  const { makeDefault, remove } = useVersionActions();
  const title = v.label || (v.job_title ? `${v.job_title}${v.company ? ` · ${v.company}` : ""}` : "Original resume");
  const onError = (e: unknown) => show({ text: errorText(e) });
  return (
    <li className="row-item top ver">
      <div className="main">
        <div className="t"><span className="clip1" title={`v${v.number} · ${title}`}>{`v${v.number} · ${title}`}</span></div>
        <div className="sub">{shortDate(v.created_at)}{v.model ? ` · ${v.model}` : ""}</div>
        <div className="ver-actions">
          <a className="pill" href={`/api/resume/versions/${v.number}/pdf`} target="_blank" rel="noopener noreferrer" aria-label={`View v${v.number}`}>View</a>
          {!v.is_default && (
            <button type="button" className="pill" disabled={makeDefault.isPending} onClick={() => makeDefault.mutate(v.number, { onError })} aria-label={`Use v${v.number}`}>
              Use this one
            </button>
          )}
          {v.number !== 1 && (
            <button
              type="button"
              className="pill"
              disabled={remove.isPending}
              aria-label={`Delete v${v.number}`}
              onClick={() => {
                if (window.confirm(v.is_default ? `Delete v${v.number}? JobiFy then uses your latest uploaded resume.` : `Delete v${v.number}?`)) remove.mutate(v.number, { onError });
              }}
            >
              Delete
            </button>
          )}
        </div>
      </div>
      {v.is_default && <span className="tag t-on">In use</span>}
    </li>
  );
}

function UploadResume() {
  const { show } = useToast();
  const upload = useUploadResume();
  return (
    <div className="ver-upload">
      <label className="btn pri">{upload.isPending ? "Uploading…" : "Upload new resume"}
        <input className="sr-only" type="file" accept="application/pdf,.pdf" disabled={upload.isPending}
          onChange={(e) => {
            const file = e.target.files?.[0];
            e.target.value = ""; // the same file can be chosen again
            if (file) upload.mutate(file, { onSuccess: (r) => show({ text: r.readable
              ? `Uploaded as v${r.number}. JobiFy uses it from the next application.`
              : `Uploaded as v${r.number}, but it has no readable text (a scan?). Companies' systems may not read it.` }) });
          }} />
      </label>
      {upload.isError && <p className="err" role="alert">{errorText(upload.error)}</p>}
      <p className="xs muted">A PDF, sent to companies exactly as it is. JobiFy uses the version marked "In use"; a job you tailored a resume for uses that one. Naukri and Instahyre use the resume on your profile there.</p>
    </div>
  );
}

function PromptEditor() {
  const { show } = useToast();
  const prompt = useResumePrompt();
  const save = useSavePrompt();
  const [text, setText] = useState("");
  useEffect(() => {
    if (prompt.data) setText(prompt.data.prompt);
  }, [prompt.data]);
  const onError = (e: unknown) => show({ text: errorText(e) });
  const dirty = !!prompt.data && text !== prompt.data.prompt;
  return (
    <section className="hub" aria-label="Default prompt">
      <h3 className="hub-title">Default prompt</h3>
      <div className="hub-panel prompt">
      {prompt.isError ? (
        <p className="xs muted">{errorText(prompt.error)}</p>
      ) : !prompt.data ? (
        <Skeleton lines={3} />
      ) : (
        <>
          <div className="field">
            <textarea aria-label="Default prompt" rows={8} value={text} onChange={(e) => setText(e.target.value)} />
          </div>
          <div className="btns">
            <button type="button" className="btn pri" disabled={!dirty || save.isPending} onClick={() => save.mutate(text, { onSuccess: () => show({ text: "Prompt saved" }), onError })}>Save</button>
            <button type="button" className="btn sec" disabled={prompt.data.is_default || save.isPending} onClick={() => save.mutate(null, { onSuccess: () => show({ text: "Prompt reset" }), onError })}>Reset</button>
          </div>
        </>
      )}
      </div>
    </section>
  );
}

/** Profile › Resume (`/profile/resume`): the saved resume versions and the default tailoring prompt. */
export default function ResumeVersions() {
  const versions = useResumeVersions();
  return (
    <div className="screen profile">
      <Link to="/profile" className="back">‹ Back to Profile</Link>
      <h2>Resume</h2>
      <p className="xs"><Link to="/resume">Check and improve your resume ›</Link></p>
      <UploadResume />
      {versions.isError && <ErrorState message={errorText(versions.error)} onRetry={() => versions.refetch()} />}
      {versions.isPending && <Skeleton block lines={2} />}
      {versions.data?.length === 0 && <EmptyState icon={FileText} title="No versions yet" hint="Tailor a resume from any job." />}
      {versions.data && versions.data.length > 0 && (
        <ul className="row-list ver-list" aria-label="Resume versions">
          {versions.data.map((v) => <VersionRow key={v.number} v={v} />)}
        </ul>
      )}
      <PromptEditor />
    </div>
  );
}
