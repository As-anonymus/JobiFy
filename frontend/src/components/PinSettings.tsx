import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { apiSend } from "../api/client";
import { useMachine } from "../api/machine";
import { useSetupSteps } from "../api/setup";
import { useToast } from "./ToastHost";

/** Profile › App with PIN sign-in: the setup page, change the PIN, and close the installed app. */
export function PinSettings() {
  const machine = useMachine();
  const { show } = useToast();
  const steps = useSetupSteps().data;
  const [pins, setPins] = useState({ current: "", next: "" });
  const [closed, setClosed] = useState(false);
  const change = useMutation({
    mutationFn: () => apiSend<void>("PUT", "/api/setup/pin", { current: pins.current, new: pins.next }),
    onSuccess: () => { setPins({ current: "", next: "" }); show({ text: "PIN changed. Other devices need the new one." }); },
  });
  const quit = useMutation({
    mutationFn: () => apiSend<unknown>("POST", "/api/setup/quit"),
    onSuccess: () => setClosed(true),
    onError: (e) => show({ text: e instanceof Error ? e.message : "Request failed" }),
  });
  if (!steps?.pin) return null;
  const pin = (k: "current" | "next", label: string) => (
    <label className="field"><span className="k">{label}</span>
      <input type="password" inputMode="numeric" autoComplete={k === "next" ? "new-password" : "current-password"} value={pins[k]}
        onChange={(e) => setPins((p) => ({ ...p, [k]: e.target.value.replace(/\D/g, "").slice(0, 12) }))} /></label>
  );
  return (
    <>
      <Link to="/setup" className="row set">
        <div className="main"><div className="t">Setup</div><div className="xs muted">Resume, job search, job sites and Gmail</div></div>
        <span className="chev" aria-hidden="true">›</span>
      </Link>
      <details className="fold">
        <summary className="set"><div className="main"><div className="t">Change PIN</div></div><span className="fold-act" aria-hidden="true">Open</span></summary>
        <form className="fold-body" onSubmit={(e) => { e.preventDefault(); change.mutate(); }}>
          {pin("current", "Current PIN")}
          {pin("next", "New PIN (6 to 12 digits)")}
          {change.isError && <p className="err" role="alert">{change.error instanceof Error ? change.error.message : "Request failed"}</p>}
          <button className="btn sec" disabled={pins.current.length < 6 || pins.next.length < 6 || change.isPending}>Change PIN</button>
        </form>
      </details>
      {steps.installed && (
        <div className="set">
          <div className="main"><div className="t">Quit JobiFy</div>
            <div className="xs muted">{closed ? `JobiFy is closed. Open it again from your ${machine}'s apps.` : "Stops searching and applying until you open it again"}</div></div>
          {!closed && <button type="button" className="btn sec" disabled={quit.isPending} onClick={() => quit.mutate()}>Quit</button>}
        </div>
      )}
    </>
  );
}
