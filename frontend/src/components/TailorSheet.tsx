import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Loader2 } from "lucide-react";
import { ApiError } from "../api/client";
import { CONNECT_AI_HINT, useDiscardDraft, useGenerateTailor, useResumePrompt, useSavePrompt, useSaveDraft, type TailorDraft } from "../api/resume";
import { Sheet } from "./Sheet";
import { useToast } from "./ToastHost";

export const NAUKRI_NOTE = "Naukri uses the resume on your Naukri profile; this version is used for Workday and LinkedIn applications.";

/** Tailor the resume to one job: edit the prompt, Generate, preview the PDF, then save it as a version. */
export function TailorSheet({ open, onClose, appId, portal }: { open: boolean; onClose: () => void; appId: string | undefined; portal: string }) {
  const { show } = useToast();
  const prompt = useResumePrompt();
  const savePrompt = useSavePrompt();
  const generate = useGenerateTailor(appId);
  const save = useSaveDraft();
  const discard = useDiscardDraft();
  const [text, setText] = useState("");
  const [edited, setEdited] = useState(false);
  const [draft, setDraft] = useState<TailorDraft | null>(null);
  const [error, setError] = useState<{ status: number; message: string } | null>(null);

  useEffect(() => {
    if (prompt.data && !edited) setText(prompt.data.prompt);
  }, [prompt.data, edited]);

  const fail = (e: unknown) =>
    setError({ status: e instanceof ApiError ? e.status : 0, message: e instanceof Error ? e.message : "Request failed" });

  const run = () => {
    setError(null);
    generate.mutate(text, {
      onSuccess: (d) => {
        if (draft) discard.mutate(draft.draft_id);
        setDraft(d);
      },
      onError: fail,
    });
  };
  const close = () => {
    if (draft && !save.isSuccess) discard.mutate(draft.draft_id);
    setDraft(null);
    setError(null);
    save.reset();
    onClose();
  };
  const saveVersion = () => {
    if (!draft) return;
    setError(null);
    save.mutate(draft.draft_id, {
      onSuccess: ({ number }) => {
        setDraft(null);
        onClose();
        show({ text: `Saved as v${number}` });
      },
      onError: fail,
    });
  };
  const busy = generate.isPending || save.isPending;

  return (
    <Sheet open={open} onClose={close} title="Tailor resume">
      {portal === "naukri" && <p className="t-meta">{NAUKRI_NOTE}</p>}
      <div className="field">
        <label className="t-meta" htmlFor="tailor-prompt">Prompt</label>
        <textarea
          id="tailor-prompt"
          rows={6}
          value={text}
          disabled={busy}
          placeholder={prompt.isPending ? "Loading…" : ""}
          onChange={(e) => {
            setEdited(true);
            setText(e.target.value);
          }}
        />
      </div>
      {error && (
        <p className="fail" role="alert">
          {error.status === 409 ? (
            <>{CONNECT_AI_HINT}. <Link to="/profile#connections">Open Connections</Link></>
          ) : (
            error.message
          )}
        </p>
      )}
      {!draft && (
        <div className="sheet">
          <button type="button" className="btn pri" disabled={busy || !text.trim()} onClick={run}>
            {generate.isPending ? <><Loader2 size={16} className="spin" aria-hidden="true" /> Generating…</> : "Generate"}
          </button>
          <p className="t-meta">Usually 10–40 s</p>
        </div>
      )}
      {draft && (
        <>
          <iframe className="tailor-pdf" title="Tailored resume preview" src={draft.pdf_url} />
          <a className="btn ter" href={draft.pdf_url} target="_blank" rel="noopener noreferrer">Open full PDF</a>
          {draft.warnings.length > 0 && (
            <section aria-label="Warnings">
              <h4 className="t-section">Check these</h4>
              <ul className="tailor-list warn">{draft.warnings.map((w, i) => <li key={i}>{w}</li>)}</ul>
            </section>
          )}
          {draft.changed.length > 0 && (
            <section aria-label="Changed bullets">
              <h4 className="t-section">Changed bullets</h4>
              <ul className="tailor-list">
                {draft.changed.map((c, i) => (
                  <li key={i}>
                    {c.before && <del className="muted">{c.before}</del>}
                    <ins>{c.after}</ins>
                  </li>
                ))}
              </ul>
            </section>
          )}
          <div className="sheet">
            <button type="button" className="btn pri" disabled={busy} onClick={saveVersion}>Save as version</button>
            <button type="button" className="btn sec" disabled={busy} onClick={run}>
              {generate.isPending ? <><Loader2 size={16} className="spin" aria-hidden="true" /> Generating…</> : "Regenerate"}
            </button>
            <button type="button" className="btn sec" disabled={busy} onClick={close}>Discard</button>
          </div>
        </>
      )}
      <button
        type="button"
        className="btn ter"
        disabled={busy || savePrompt.isPending || !text.trim()}
        onClick={() => savePrompt.mutate(text, { onSuccess: () => show({ text: "Prompt saved as default" }), onError: fail })}
      >
        Save prompt as default
      </button>
    </Sheet>
  );
}
