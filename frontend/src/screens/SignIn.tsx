import { useMutation, useQuery } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { apiGet, apiSend } from "../api/client";
import { useMachine } from "../api/machine";
import { ErrorState } from "../components/ErrorState";
import { Skeleton } from "../components/Skeleton";

type SetupState = { mode: "google" | "pin"; needs_setup: boolean; here: boolean };

const digits = (v: string) => v.replace(/\D/g, "").slice(0, 12);

/** The installed app's front door: choose a PIN the first time, type it afterwards. */
export default function SignIn() {
  const machine = useMachine();
  const state = useQuery({ queryKey: ["setup-state"], queryFn: () => apiGet<SetupState>("/api/setup"), retry: false });
  if (state.isError) {
    return (
      <div className="splash">
        <ErrorState title={`Can't reach the ${machine}`} message="Open JobiFy again, then retry." onRetry={() => state.refetch()} />
      </div>
    );
  }
  if (!state.data) return <div className="splash"><Skeleton /></div>;
  if (state.data.mode === "google") {
    return (
      <Door title="Sign in">
        <a className="btn pri" href="/auth/login">Sign in with Google</a>
      </Door>
    );
  }
  if (!state.data.needs_setup) return <PinForm />;
  return state.data.here ? <CreateForm /> : (
    <Door title="Welcome to JobiFy">
      <p className="muted">Finish the setup on the {machine} JobiFy runs on. Then sign in here with your PIN.</p>
    </Door>
  );
}

function Door({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <main className="door">
      <div className="card">
        <img src="/icon-192.png" alt="" width={48} height={48} />
        <h1>{title}</h1>
        {children}
      </div>
    </main>
  );
}

const message = (e: unknown) => (e instanceof Error ? e.message : "Something went wrong");

function PinForm() {
  const machine = useMachine();
  const [pin, setPin] = useState("");
  const go = useMutation({
    mutationFn: () => apiSend<void>("POST", "/api/setup/sign-in", { pin }),
    onSuccess: () => window.location.assign("/"),
    onError: () => setPin(""),
  });
  return (
    <Door title="Enter your PIN">
      <form onSubmit={(e) => { e.preventDefault(); if (pin.length >= 6) go.mutate(); }}>
        <label className="field"><span className="k">PIN</span>
          <input type="password" inputMode="numeric" autoComplete="current-password" autoFocus value={pin} onChange={(e) => setPin(digits(e.target.value))} />
        </label>
        {go.isError && <p className="err" role="alert">{message(go.error)}</p>}
        <button className="btn pri" disabled={pin.length < 6 || go.isPending}>Sign in</button>
      </form>
      <details className="xs muted">
        <summary>Forgot your PIN?</summary>
        <p>On the {machine}, quit JobiFy, delete the file <code>account.json</code> in JobiFy's data folder, and open JobiFy again to choose a new PIN. Your jobs, answers and resumes stay.</p>
        <p>Mac: <code>~/Library/Application Support/JobiFy</code><br />Windows: <code>%LOCALAPPDATA%\JobiFy</code></p>
      </details>
    </Door>
  );
}

function CreateForm() {
  const machine = useMachine();
  const [f, setF] = useState({ first_name: "", last_name: "", email: "", pin: "", again: "" });
  const set = (k: keyof typeof f, v: string) => setF((old) => ({ ...old, [k]: v }));
  const mismatch = f.again.length >= f.pin.length && f.again !== "" && f.again !== f.pin;
  const ready = f.first_name.trim() && f.last_name.trim() && f.email.includes("@") && f.pin.length >= 6 && f.again === f.pin;
  const go = useMutation({
    mutationFn: () => apiSend<void>("POST", "/api/setup", { first_name: f.first_name, last_name: f.last_name, email: f.email, pin: f.pin }),
    onSuccess: () => window.location.assign("/setup"),
  });
  const submit = (e: FormEvent) => { e.preventDefault(); if (ready) go.mutate(); };
  return (
    <Door title="Welcome to JobiFy">
      <p className="muted">Everything stays on this {machine}. Your name and email are used in the applications JobiFy fills in.</p>
      <form onSubmit={submit}>
        <label className="field"><span className="k">First name</span>
          <input autoComplete="given-name" autoFocus value={f.first_name} onChange={(e) => set("first_name", e.target.value)} /></label>
        <label className="field"><span className="k">Last name</span>
          <input autoComplete="family-name" value={f.last_name} onChange={(e) => set("last_name", e.target.value)} /></label>
        <label className="field"><span className="k">Email for job applications</span>
          <input type="email" autoComplete="email" value={f.email} onChange={(e) => set("email", e.target.value)} /></label>
        <label className="field"><span className="k">Choose a PIN (6 to 12 digits)</span>
          <input type="password" inputMode="numeric" autoComplete="new-password" value={f.pin} onChange={(e) => set("pin", digits(e.target.value))} /></label>
        <label className="field"><span className="k">PIN again</span>
          <input type="password" inputMode="numeric" autoComplete="new-password" value={f.again} onChange={(e) => set("again", digits(e.target.value))} /></label>
        {mismatch && <p className="err" role="alert">The two PINs are different</p>}
        {go.isError && <p className="err" role="alert">{message(go.error)}</p>}
        <button className="btn pri" disabled={!ready || go.isPending}>Continue</button>
      </form>
    </Door>
  );
}
