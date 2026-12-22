import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { apiGet } from "../api/client";
import { setupLeft, uploadResume, useSetupSteps } from "../api/setup";
import type { Home } from "../api/types";
import { ErrorState } from "../components/ErrorState";
import { GmailAppPassword } from "../components/GmailAppPassword";
import { SIGN_IN_PORTALS, SignInButton } from "../components/SignInButton";
import { Skeleton } from "../components/Skeleton";

const SITES: Record<string, string> = { naukri: "Naukri", linkedin: "LinkedIn", instahyre: "Instahyre" };

function Step({ done, title, optional, children }: { done: boolean; title: string; optional?: boolean; children?: ReactNode }) {
  return (
    <section className="card setup-step" aria-label={title}>
      <h2>{title} <span className={`tag ${done ? "t-applied" : optional ? "t-idle" : "t-needs"}`}>{done ? "Done" : optional ? "Optional" : "To do"}</span></h2>
      {children}
    </section>
  );
}

/** The installed app's checklist: what JobiFy still needs before it can find and apply to jobs. */
export default function Setup() {
  const qc = useQueryClient();
  const steps = useSetupSteps();
  const home = useQuery({ queryKey: ["home"], queryFn: () => apiGet<Home>("/api/home") });
  const upload = useMutation({
    mutationFn: uploadResume,
    onSuccess: () => {
      for (const k of ["setup-steps", "resume", "resume-versions"]) void qc.invalidateQueries({ queryKey: [k] });
    },
  });
  if (steps.isError) return <main className="screen"><ErrorState title="Couldn't load the setup" message="Try again." onRetry={() => steps.refetch()} /></main>;
  if (!steps.data) return <main className="screen"><Skeleton /></main>;
  const s = steps.data;
  const left = setupLeft(s);
  const sites = (home.data?.worker.portals ?? []).filter((p) => SIGN_IN_PORTALS.includes(p.portal));
  return (
    <main className="screen setup">
      <h1>Set up JobiFy</h1>
      <p className="muted">{left ? `${left} step${left > 1 ? "s" : ""} left. You can come back to this page at any time.` : "JobiFy has what it needs. New jobs appear in Review."}</p>
      {!s.chrome && (
        <Step done={false} title="Google Chrome">
          <p className="xs muted">JobiFy works in Chrome. Install it, then reload this page.</p>
          <a className="btn pri" href="https://www.google.com/chrome/" target="_blank" rel="noopener noreferrer">Get Chrome</a>
        </Step>
      )}
      <Step done={s.resume} title="Your resume">
        <p className="xs muted">A PDF, sent to companies exactly as it is.</p>
        <label className="btn sec">{upload.isPending ? "Uploading…" : s.resume ? "Upload a newer one" : "Choose PDF"}
          <input className="sr-only" type="file" accept="application/pdf,.pdf" disabled={upload.isPending}
            onChange={(e) => { const file = e.target.files?.[0]; e.target.value = ""; if (file) upload.mutate(file); }} />
        </label>
        {upload.isError && <p className="err" role="alert">{upload.error instanceof Error ? upload.error.message : "The upload failed"}</p>}
      </Step>
      <Step done={s.search} title="What jobs you want">
        <p className="xs muted">Keywords, places, experience and pay.</p>
        <Link className="btn sec" to={s.search ? "/profile" : "/profile/search/new"}>{s.search ? "Change" : "Add a job search"}</Link>
      </Step>
      <Step done={s.name} title="Your name and answers">
        <p className="xs muted">Phone, notice period, pay and other things forms ask. Each question is asked only once.</p>
        <Link className="btn sec" to="/profile/answers">Fill in answers</Link>
      </Step>
      <Step done={false} optional title="Job sites">
        <p className="xs muted">Sign in to the ones you use. You type your password on the site itself; JobiFy never sees it.</p>
        {sites.map((p) => (
          <div className="set" key={p.portal}><div className="main"><div className="t">{SITES[p.portal]}</div></div><SignInButton portal={p.portal} className="btn sec" /></div>
        ))}
      </Step>
      {s.pin && (
        <Step done={s.gmail} optional title="Gmail">
          <p className="xs muted">For verification codes, replies from companies and emails to recruiters.</p>
          <GmailAppPassword connected={s.gmail} email={s.email} />
        </Step>
      )}
      <Link className="btn pri" to="/">Go to JobiFy</Link>
    </main>
  );
}
