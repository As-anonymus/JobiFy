import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { apiSend } from "../api/client";
import { useToast } from "./ToastHost";

/** Connect Gmail with a 16-letter app password, or disconnect it (PIN sign-in only). */
export function GmailAppPassword({ connected, email }: { connected: boolean; email?: string }) {
  const qc = useQueryClient();
  const { show } = useToast();
  const [password, setPassword] = useState("");
  const done = () => {
    setPassword("");
    void qc.invalidateQueries({ queryKey: ["connections"] });
    void qc.invalidateQueries({ queryKey: ["setup-steps"] });
  };
  const connect = useMutation({
    mutationFn: () => apiSend<void>("PUT", "/api/connections/gmail", { app_password: password }),
    onSuccess: () => { done(); show({ text: "Gmail connected" }); },
  });
  const remove = useMutation({
    mutationFn: () => apiSend<void>("DELETE", "/api/connections/gmail"),
    onSuccess: done,
    onError: (e) => show({ text: e instanceof Error ? e.message : "Request failed" }),
  });
  if (connected) {
    return <div className="btns"><button type="button" className="btn sec" disabled={remove.isPending} onClick={() => remove.mutate()}>Disconnect Gmail</button></div>;
  }
  return (
    <form className="gmail-pw" onSubmit={(e) => { e.preventDefault(); if (password.trim()) connect.mutate(); }}>
      <ol className="xs muted">
        <li>In your Google account{email ? ` (${email})` : ""}, turn on <a href="https://myaccount.google.com/signinoptions/two-step-verification" target="_blank" rel="noopener noreferrer">2-Step Verification</a>.</li>
        <li>Open <a href="https://myaccount.google.com/apppasswords" target="_blank" rel="noopener noreferrer">App passwords</a>, type JobiFy as the name and create one.</li>
        <li>Copy the 16 letters and paste them here.</li>
      </ol>
      <label className="field"><span className="k">App password</span>
        <input type="password" autoComplete="off" value={password} onChange={(e) => setPassword(e.target.value)} /></label>
      {connect.isError && <p className="err" role="alert">{connect.error instanceof Error ? connect.error.message : "Request failed"}</p>}
      <p className="xs muted">An app password opens the whole mailbox. JobiFy keeps it in this computer's password store, and you can cancel it in your Google account at any time. Some work accounts don't offer app passwords.</p>
      <button className="btn pri" disabled={!password.trim() || connect.isPending}>{connect.isPending ? "Checking…" : "Connect Gmail"}</button>
    </form>
  );
}
