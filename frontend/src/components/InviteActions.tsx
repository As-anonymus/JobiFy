import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { ComposeMail } from "./ComposeMail";
import { Sheet } from "./Sheet";
import { isEmail } from "../api/apply";
import { apiGet } from "../api/client";
import type { ApplicationCard, Profile } from "../api/types";

/** The reply link for a LinkedIn post's mail invite: a subject and the profile's email template
 * ({role} {company} {matched_skills} {name}), so the mail is a tap from ready. */
function PostMailLink({ card, to }: { card: ApplicationCard; to: string }) {
  const profiles = useQuery({ queryKey: ["profiles"], queryFn: () => apiGet<Profile[]>("/api/profiles") });
  const me = useQuery({ queryKey: ["me"], queryFn: () => apiGet<{ name?: string }>("/api/me") });
  const template = profiles.data?.find((p) => p.name === card.profile_name)?.email_template ?? "";
  const fill = (t: string) =>
    t
      .replaceAll("{role}", card.job.title)
      .replaceAll("{company}", card.job.company)
      .replaceAll("{matched_skills}", card.matched_keywords.join(", "))
      .replaceAll("{name}", me.data?.name ?? "");
  let href = `mailto:${to}?subject=${encodeURIComponent(`Application: ${card.job.title}`)}`;
  if (template.trim()) href += `&body=${encodeURIComponent(fill(template))}`;
  return (
    <a className="btn" href={href} title="Opens your phone's own mail app and account: no resume attached, not tracked">
      Phone mail app (no resume)
    </a>
  );
}

/** Compose with AI for a post's mail invite: written, edited and sent from the app, so it's tracked. */
function ComposeButton({ card }: { card: ApplicationCard }) {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" className="btn pri" onClick={() => setOpen(true)}>Compose with AI</button>
      <Sheet open={open} onClose={() => setOpen(false)} title="Email the recruiter">
        <p className="t-meta">{card.job.title} · {card.job.company}</p>
        {open && <ComposeMail appId={card.id} onDone={() => {
          setOpen(false);
          void qc.invalidateQueries({ queryKey: ["review"] });
          void qc.invalidateQueries({ queryKey: ["application", card.id] });
        }} />}
      </Sheet>
    </>
  );
}

function InviteMessage({ message }: { message: string }) {
  const [open, setOpen] = useState(false);
  const lines = message.split("\n");
  const long = lines.length > 4;
  return (
    <div className="sm invite-msg">
      <div style={{ whiteSpace: "pre-wrap" }}>{open || !long ? message : lines.slice(0, 4).join("\n")}</div>
      {long && (
        <button type="button" className="btn" onClick={() => setOpen((o) => !o)}>{open ? "Show less" : "Show more"}</button>
      )}
    </div>
  );
}

/** A recruiter invite answered off-app (a form or an email): what to do, Skip, the form or mail link, and
 * Mark applied. Never an Apply button: the app cannot answer these. */
export function InviteActions({ card, onSkip, onMark }: { card: ApplicationCard; onSkip: () => void; onMark: () => void }) {
  const inv = card.invite!;
  return (
    <>
      <div className="muted xs">{inv.kind === "form" ? "Recruiter invite: fill their form" : "Recruiter invite: reply by email"}</div>
      {inv.kind === "mail" && inv.reply_to && !isEmail(inv.reply_to) && <div className="sm">{inv.reply_to}</div>}
      {inv.kind === "mail" && inv.message && <InviteMessage message={inv.message} />}
      <div className="btns">
        <button type="button" className="btn" onClick={onSkip}>Skip</button>
        {inv.kind === "form" && inv.form_url?.startsWith("https://") && (
          <a className="btn" href={inv.form_url} target="_blank" rel="noopener noreferrer">Open form</a>
        )}
        {inv.kind === "mail" && isEmail(inv.reply_to) && inv.source === "linkedin_post" && !card.mail && (
          <>
            <ComposeButton card={card} />
            <PostMailLink card={card} to={inv.reply_to} />
          </>
        )}
        {inv.kind === "mail" && isEmail(inv.reply_to) && inv.source !== "linkedin_post" && (
          <a className="btn" href={`mailto:${inv.reply_to}`}>{inv.reply_to}</a>
        )}
        <button type="button" className={`btn ${inv.kind === "mail" && inv.source === "linkedin_post" && !card.mail ? "" : "pri"}`} onClick={onMark}>Mark applied</button>
      </div>
    </>
  );
}
