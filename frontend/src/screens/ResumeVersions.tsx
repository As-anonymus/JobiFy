import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { FileText } from "lucide-react";
import { useResumePrompt, useResumeVersions, useSavePrompt, useVersionActions, type ResumeVersion } from "../api/resume";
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
            <button type="button" className="pill" disabled={makeDefault.isPending} onClick={() => makeDefault.mutate(v.number, { onError })} aria-label={`Make v${v.number} default`}>
              Make default
            </button>
          )}
          {v.number !== 1 && (
            <button
              type="button"
              className="pill"
              disabled={remove.isPending}
              aria-label={`Delete v${v.number}`}
              onClick={() => {
                if (window.confirm(`Delete v${v.number}?`)) remove.mutate(v.number, { onError });
              }}
            >
              Delete
            </button>
          )}
        </div>
      </div>
      {v.is_default && <span className="tag t-on">Default</span>}
    </li>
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
