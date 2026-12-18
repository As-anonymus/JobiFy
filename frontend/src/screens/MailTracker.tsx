import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { apiGet } from "../api/client";
import type { AppSettings, Mail, MailBucket, MailList } from "../api/types";
import { Segmented } from "../components/Segmented";
import { Skeleton } from "../components/Skeleton";
import { shortDate } from "../components/trackerText";
import { useUrlParams } from "../hooks";

const SEGMENTS: { value: MailBucket; label: string }[] = [
  { value: "waiting", label: "Waiting" },
  { value: "followed_up", label: "Followed up" },
  { value: "replied", label: "Replied" },
  { value: "problem", label: "Problems" },
];

/** The one status line under a mail card, by bucket. */
function statusLine(m: Mail, bucket: MailBucket): string {
  if (bucket === "problem") return m.error || "Email not sent";
  if (bucket === "followed_up") return `Followed up ${m.followup_sent_at ? shortDate(m.followup_sent_at) : ""}`.trim();
  if (bucket === "replied") return m.reply_snippet ?? "";
  const sent = m.sent_at ? `Sent ${shortDate(m.sent_at)}` : "Queued";
  return m.followup_due_at && m.followup_state !== "cancelled" ? `${sent} · follow-up ${shortDate(m.followup_due_at)}` : sent;
}

const RAIL: Record<MailBucket, string> = { waiting: "rail-sent", followed_up: "rail-sent", replied: "rail-reply", problem: "rail-failed" };

function MailCard({ m, bucket }: { m: Mail; bucket: MailBucket }) {
  const rail = bucket === "waiting" && !m.sent_at ? "rail-idle" : RAIL[bucket];
  return (
    <article className={`mail-card ${rail}`}>
      <Link to={`/tracker/${m.application_id}`} className="tr-link">
        <span className="tr-co"><span className="tr-name" title={m.company}>{m.company}</span></span>
        <span className="tr-title" title={m.role}>{m.role}</span>
        <span className="mail-to" title={m.to_addr}>{m.to_addr}</span>
        <span className={`mail-status${bucket === "problem" ? " err-text" : ""}`}>{statusLine(m, bucket)}</span>
      </Link>
      {bucket === "replied" && m.gmail_url && (
        <a className="btn sec" href={m.gmail_url} target="_blank" rel="noopener noreferrer">Open in Gmail</a>
      )}
    </article>
  );
}

/** `/tracker/mail`: the recruiter emails the app sent, by what happened next. */
export default function MailTracker() {
  const [params, update] = useUrlParams();
  const raw = params.get("state");
  const state: MailBucket = SEGMENTS.some((s) => s.value === raw) ? (raw as MailBucket) : "waiting";
  const { data, isError, error } = useQuery({
    queryKey: ["mail", state],
    queryFn: () => apiGet<MailList>(`/api/mail?state=${state}`),
    placeholderData: (prev) => prev,
  });
  const app = useQuery({ queryKey: ["app-settings"], queryFn: () => apiGet<AppSettings>("/api/settings/app") });
  const off = app.data?.mail_enabled === false;
  return (
    <div className="screen mail">
      <Link to="/tracker" className="back">‹ Back to Tracker</Link>
      <h2>Recruiter emails</h2>
      {off && <p className="xs muted">Recruiter emails are off — turn on in Profile → Email & AI</p>}
      {!!data?.counts.queued && <p className="xs muted">{data.counts.queued} waiting to send (weekdays 9–7)</p>}
      <Segmented<MailBucket>
        label="Mail state"
        value={state}
        onChange={(v) => update({ state: v === "waiting" ? null : v })}
        options={SEGMENTS.map((s) => ({ ...s, count: data?.counts[s.value] }))}
      />
      {isError && <p className="muted">{error instanceof Error ? error.message : "Failed to load"}</p>}
      {!data && !isError && <Skeleton lines={3} />}
      {data?.items.length === 0 && <p className="muted">Nothing here.</p>}
      {!!data?.items.length && (
        <div className="row-list mail-rows">
          {data.items.map((m) => <MailCard key={m.id} m={m} bucket={state} />)}
        </div>
      )}
    </div>
  );
}
