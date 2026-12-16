import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { apiSend } from "../api/client";
import type { Mail } from "../api/types";
import { useToast } from "./ToastHost";

interface Draft {
  to_options: string[];
  to_addr: string;
  subject: string;
  body: string;
  role: string;
  missing: string[];
}

const blank = (label: string) => `[[${label}]]`;

/**
 * Compose with AI: a draft written from the post and the resume, with the post's asked-for details filled
 * from the answer bank (on the Mac; the AI never sees them). The owner fills what the bank lacks, edits
 * anything, and sends; the mail is then tracked (sent, follow-up, reply) like every other.
 */
export function ComposeMail({ appId, onDone }: { appId: number | string; onDone: () => void }) {
  const qc = useQueryClient();
  const { show } = useToast();
  const [d, setD] = useState<Draft | null>(null);
  const [facts, setFacts] = useState<Record<string, string>>({});
  const write = useMutation({
    mutationFn: () => apiSend<Draft>("POST", `/api/applications/${appId}/mail/draft`),
    onSuccess: (r) => { setD(r); setFacts({}); },
    onError: (e) => show({ text: e instanceof Error ? e.message : "Couldn't write a draft" }),
  });
  const send = useMutation({
    mutationFn: (x: Draft) => apiSend<Mail>("POST", `/api/applications/${appId}/mail`, {
      to_addr: x.to_addr, subject: x.subject, body: x.body,
      facts: Object.fromEntries(Object.entries(facts).filter(([, v]) => v.trim())),
    }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["application", appId] });
      void qc.invalidateQueries({ queryKey: ["mail"] });
      show({ text: "Email queued: it goes out in the sending window, with your resume attached" });
      onDone();
    },
    onError: (e) => show({ text: e instanceof Error ? e.message : "Couldn't queue the email" }),
  });
  useEffect(() => { write.mutate(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  if (!d) {
    return <p className="muted">{write.isPending ? "Writing a draft… (Local takes about 10 seconds)" : "No draft yet."}
      {!write.isPending && <> <button type="button" className="link-btn" onClick={() => write.mutate()}>Try again</button></>}</p>;
  }
  // d.body keeps the [[blanks]]; what's shown (and sent) has the typed details in them. Editing the email
  // itself bakes the shown text in, so a detail is never searched for and replaced elsewhere.
  const shown = d.missing.reduce((text, label) => (facts[label]?.trim() ? text.split(blank(label)).join(facts[label]) : text), d.body);
  const fill = (label: string, value: string) => setFacts({ ...facts, [label]: value });
  const left = /\[\[[^\]]+\]\]/.test(shown) || /\[\[[^\]]+\]\]/.test(d.subject);
  return (
    <form className="compose" onSubmit={(e) => { e.preventDefault(); if (!left) send.mutate({ ...d, body: shown }); }}>
      {d.to_options.length > 1 ? (
        <label className="fld"><span>To</span>
          <select value={d.to_addr} onChange={(e) => setD({ ...d, to_addr: e.target.value })}>
            {d.to_options.map((a) => <option key={a} value={a}>{a}</option>)}
          </select>
        </label>
      ) : <div className="xs muted">To {d.to_addr}</div>}
      <label className="fld"><span>Subject</span>
        <input value={d.subject} maxLength={200} onChange={(e) => setD({ ...d, subject: e.target.value })} />
      </label>
      {d.missing.length > 0 && (
        <div className="fgroup" role="group" aria-label="Details the post asks for">
          <div className="xs muted">The post asks for these, and they aren't in your answer bank yet (saved there when you send):</div>
          {d.missing.map((label) => (
            <label className="fld" key={label}><span>{label}</span>
              <input aria-label={label} value={facts[label] ?? ""} onChange={(e) => fill(label, e.target.value)} />
            </label>
          ))}
        </div>
      )}
      <label className="fld"><span>Email</span>
        <textarea aria-label="Email" rows={12} value={shown} onChange={(e) => setD({ ...d, body: e.target.value })} />
      </label>
      <div className="xs muted">Your resume is attached as it is. Read it through: you are sending it.</div>
      <p className="xs muted">Sends now from your connected Gmail, with your resume attached, and tracks replies.</p>
      <div className="btns">
        <button type="button" className="btn sec" disabled={write.isPending || send.isPending} onClick={() => write.mutate()}>
          {write.isPending ? "Rewriting…" : "Rewrite"}
        </button>
        <button type="submit" className="btn pri" disabled={left || send.isPending}>{left ? "Fill in every [[detail]]" : "Send email"}</button>
      </div>
    </form>
  );
}
