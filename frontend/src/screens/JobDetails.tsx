import { openChat } from "../components/ChatWidget";
import { hasQuestions, needsLabel, needsWhy } from "../components/needs";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Skeleton } from "../components/Skeleton";
import { useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import { ApiError, apiGet, apiSend } from "../api/client";
import { appliesHere, applyKind, isChallengeFailure } from "../api/apply";
import { chipLabel, linkLabel, relativeTime, siteLabel } from "../api/format";
import { freshHome, queuedMessage } from "../api/queued";
import { MOVED, NEXT } from "../api/status";
import type { ApplicationCard, ApplicationDetail as Detail, ApplicationEvent, ChipKind, PortalMessage } from "../api/types";
import { AnswerStepper, type Answers, type QuestionAnswer } from "../components/AnswerStepper";
import { SaveButton } from "../components/SaveButton";
import { MatchRing } from "../components/MatchRing";
import { Chip } from "../components/Chip";
import { InterviewEditor } from "../components/InterviewEditor";
import { InviteActions } from "../components/InviteActions";
import { postedAgo, postingUrl } from "../components/JobCard";
import { railOf } from "../components/KanbanBoard";
import { CompanyTags, RatingBadge } from "../components/CompanyBits";
import { Sheet } from "../components/Sheet";
import { StickyBar } from "../components/StickyBar";
import { TailorSheet } from "../components/TailorSheet";
import { ComposeMail } from "../components/ComposeMail";
import { fillsForm, TakeoverButton } from "../components/TakeoverButton";
import { useToast } from "../components/ToastHost";
import { shortDate } from "../components/trackerText";
import type { Mail } from "../api/types";

/** `GET /api/resume`: the resume file the app applies with. */
interface ResumeInfo {
  name: string;
}

/** Statuses the Review flow acts on; any other shows the status chips and the timeline. */
const REVIEW = ["matched", "needs_answer"];
const TAILOR_STATUSES: string[] = ["matched", "queued", "needs_answer", "failed"];
/** Past this many lines (or characters, where the page cannot measure) the description starts collapsed. */
const DESC_LINES = 6;
const DESC_CHARS = 360;

function eventLabel(e: ApplicationEvent): string {
  const kind = e.kind.replace(/_/g, " ");
  return `${kind.charAt(0).toUpperCase()}${kind.slice(1)} · ${e.source}${e.detail ? ` — ${e.detail}` : ""}`;
}

const errorText = (e: unknown) => (e instanceof Error ? e.message : "Request failed");

function Section({ title, children }: { title: string; children: ReactNode }) {
  const id = useId();
  return (
    <section className="jd-sec" aria-labelledby={id}>
      <h3 id={id} className="t-section">{title}</h3>
      {children}
    </section>
  );
}

/** The recruiter's messages about this job from the site's own inbox (newest first). Read only. */
function Messages({ items }: { items: PortalMessage[] }) {
  return (
    <Section title="Messages">
      <ul className="jd-msgs">
        {items.map((m) => (
          <li key={m.id} className="jd-msg">
            <div className="jd-msg-h">
              <b>{m.sender || "Recruiter"}</b>
              {m.sent_at && <time dateTime={m.sent_at}>{relativeTime(m.sent_at)}</time>}
            </div>
            {m.subject && <div className="jd-msg-s">{m.subject}</div>}
            <p className="jd-msg-t">{m.text}</p>
            <div className="btns">
              {m.links.slice(0, 3).map((l, i) => (
                <a key={l.url} className={`btn ${i === 0 ? "pri" : "sec"}`} href={l.url} target="_blank" rel="noopener noreferrer">{linkLabel(l)}</a>
              ))}
              <a className="btn ter" href={m.url} target="_blank" rel="noopener noreferrer">{m.url.startsWith("https://mail.google.com/") ? "Open email" : "Open conversation"}</a>
            </div>
          </li>
        ))}
      </ul>
    </Section>
  );
}

// Applied and after: nothing left to save it for.
const TRACKED = ["applied", "interview", "offer", "rejected"];

/** One sentence from the card's own score, profile and keywords. */
function whySentence(c: ApplicationCard): string {
  const k = c.matched_keywords;
  const list = k.length > 2 ? `${k.slice(0, 2).join(", ")} and ${k.length - 2} more` : k.join(" and ");
  const via = c.profile_name ? ` for your ${c.profile_name} profile` : "";
  return k.length ? `Scores ${Math.round(c.score)}${via} because the posting asks for ${list}.` : `Scores ${Math.round(c.score)}${via}; no keywords matched directly.`;
}

function Tags({ label, items }: { label: string; items: string[] }) {
  return (
    <ul className="jd-tags" aria-label={label}>
      {items.map((t, i) => <li key={i} className="chip">{t}</li>)}
    </ul>
  );
}

/** The description, clamped to 6 lines, with a Show more / Show less toggle when it runs longer. */
function Description({ text }: { text: string }) {
  const [open, setOpen] = useState(false);
  const [long, setLong] = useState(() => text.split("\n").length > DESC_LINES || text.length > DESC_CHARS);
  const ref = useRef<HTMLDivElement>(null);
  const id = useId();
  useLayoutEffect(() => {
    const el = ref.current;
    // Measure when the browser has laid it out (clamped); otherwise keep the line/length estimate.
    if (el && el.clientHeight > 0) setLong(el.scrollHeight > el.clientHeight + 1);
  }, [text]);
  return (
    <Section title="Description">
      <div id={id} ref={ref} className={`t-body jd-desc${open ? "" : " clamp"}`}>{text}</div>
      {long && (
        <button type="button" className="btn ter jd-more" aria-expanded={open} aria-controls={id} onClick={() => setOpen((o) => !o)}>
          {open ? "Show less" : "Show more"}
        </button>
      )}
    </Section>
  );
}

const MAIL_STATE: Record<Mail["state"], string> = {
  pending: "Waiting to send",
  sent: "Sent",
  replied: "Replied",
  failed: "Not sent",
  skipped: "Skipped",
};

function MailSummary({ mail }: { mail: Mail }) {
  const followUp =
    mail.followup_state === "sent" ? "Followed up" : mail.followup_state === "due" && mail.followup_due_at ? `Follow-up ${shortDate(mail.followup_due_at)}` : null;
  return (
    <>
      <div className="t-body">{MAIL_STATE[mail.state]} · to {mail.to_addr}</div>
      {mail.sent_at && <div className="t-meta">Sent {shortDate(mail.sent_at)}</div>}
      {followUp && <div className="t-meta">{followUp}</div>}
      {mail.reply_snippet && <div className="t-meta">{mail.reply_snippet}</div>}
      {mail.state === "failed" && mail.error && <div className="fail">{mail.error}</div>}
      {mail.gmail_url && (
        <div className="btns">
          <a className="btn sec" href={mail.gmail_url} target="_blank" rel="noopener noreferrer">Open in Gmail</a>
        </div>
      )}
    </>
  );
}

function Header({ card, status }: { card: ApplicationCard; status: boolean }) {
  const { job } = card;
  const tags = [
    card.portal_label || chipLabel(job.portal),
    card.invite ? "Invite" : card.found_label,
    job.work_mode && chipLabel(job.work_mode),
    job.job_type && chipLabel(job.job_type),
    job.salary_text,
  ].filter(Boolean) as string[];
  const where = [job.location_text, postedAgo(job.posted_at)].filter(Boolean).join(" · ");
  return (
    <header className={`jd-head ${railOf(card)}`}>
      <div className="jd-co">
        {card.company ? <Link className="co-link" to={`/company/${encodeURIComponent(card.company.key)}`}>{job.company}</Link> : <span>{job.company}</span>}
        <RatingBadge company={card.company} />
      </div>
      <h2>{job.title}</h2>
      {where && <div className="jd-where">{where}</div>}
      {status && card.chips.length > 0 && (
        <div className="chips jd-status">{card.chips.map((k) => <Chip key={k} kind={k as ChipKind} />)}</div>
      )}
      <ul className="jd-facts" aria-label="Job tags">
        {tags.map((t, i) => <li key={i}>{t}</li>)}
        {applyKind(card) === "external" && <li className="chip c-warn">Apply on company site</li>}
      </ul>
      <CompanyTags company={card.company} max={8} />
    </header>
  );
}

/** The timeline dot's colour, by what happened: sent = go, failed = stop, replies = wire, needs you = signal. */
function eventTone(e: ApplicationEvent): string {
  const k = e.kind === "status_set" ? (e.detail ?? "").toLowerCase() : e.kind;
  if (["applied", "mail_sent", "followed_up", "answered"].includes(k)) return "ev-go";
  if (["failed", "mail_failed"].includes(k)) return "ev-stop";
  if (["replied", "replied_probable", "invited", "interview", "offer"].includes(k)) return "ev-wire";
  if (["needs_answer", "takeover"].includes(k)) return "ev-sig";
  return "";
}

/**
 * Job details (`/job/:appId`, and the Tracker's `/tracker/:appId`): header, match, description and skills;
 * a sticky bar of what can be done now (Apply · Skip · Company site; Answer questions · Mark applied · Skip;
 * or invite actions), and for any other status the status chips and the timeline. Apply asks first,
 * naming the resume.
 */
export default function JobDetails({ back, backLabel = "Back" }: {
  /** Where Back goes when the page was opened directly (no in-app history). */
  back: string;
  backLabel?: string;
}) {
  const { appId } = useParams();
  const navigate = useNavigate();
  const location = useLocation();
  const qc = useQueryClient();
  const { show } = useToast();
  const [confirm, setConfirm] = useState(false);
  const [answering, setAnswering] = useState(false);
  const [draft, setDraft] = useState<Answers>({}); // kept while the answer sheet is closed and reopened
  const [menu, setMenu] = useState(false);
  const [tailoring, setTailoring] = useState(false);
  const [composing, setComposing] = useState(false);
  // The apply lock for Confirm apply and Retry, set at once so a double tap sends one request: "sending"
  // while in flight, then the moment it succeeded, held until a refetch after that lands. An error frees it.
  const applying = useRef<null | "sending" | number>(null);

  const { data, isError, error, dataUpdatedAt, errorUpdatedAt } = useQuery({
    queryKey: ["application", appId],
    queryFn: () => apiGet<Detail>(`/api/applications/${appId}`),
    refetchInterval: (q) => (["queued", "applying"].includes(q.state.data?.status ?? "") ? 5_000 : false),
  });
  // Free the lock once the page shows data fetched after the apply succeeded, whatever the status says
  // (a fast failure can go failed → failed without queued ever being seen). A failed refetch frees it too.
  useEffect(() => {
    const sentAt = applying.current;
    if (typeof sentAt === "number" && Math.max(dataUpdatedAt, errorUpdatedAt) >= sentAt) applying.current = null;
  }, [dataUpdatedAt, errorUpdatedAt]);
  const resume = useQuery({ queryKey: ["resume"], queryFn: () => apiGet<ResumeInfo>("/api/resume"), retry: false });

  /** After an action: this job, and the lists and counts it appears in. */
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["application", appId] });
    qc.invalidateQueries({ queryKey: ["applications"] });
    qc.invalidateQueries({ queryKey: ["review"] });
    qc.invalidateQueries({ queryKey: ["home"] });
  };
  const fail = (e: unknown) => show({ text: errorText(e) });
  const queued = async (card: ApplicationCard) => {
    refresh();
    show({ text: queuedMessage(await freshHome(qc), card.job.portal) });
  };

  const apply = useMutation({
    mutationFn: () => apiSend<ApplicationCard>("POST", `/api/applications/${appId}/apply`),
    onSuccess: (card) => {
      applying.current = Date.now(); // before queued() refetches, so that refetch frees it
      setConfirm(false);
      return queued(card);
    },
    onError: (e) => {
      applying.current = null;
      fail(e);
    },
  });
  const saveAnswers = useMutation({
    mutationFn: (answers: QuestionAnswer[]) => apiSend<ApplicationCard>("POST", `/api/applications/${appId}/answers`, { answers }),
    onSuccess: (card) => {
      setAnswering(false);
      setDraft({});
      return queued(card);
    },
    onError: fail,
  });
  const applyOnce = () => {
    if (applying.current !== null) return;
    applying.current = "sending";
    apply.mutate();
  };
  const unskip = async () => {
    await apiSend<ApplicationCard>("POST", `/api/applications/${appId}/unskip`);
    refresh();
  };
  const skip = useMutation({
    mutationFn: () => apiSend<ApplicationCard>("POST", `/api/applications/${appId}/skip`),
    onSuccess: () => {
      refresh();
      show({ text: "Skipped", undo: unskip });
    },
    onError: fail,
  });
  const markApplied = useMutation({
    mutationFn: () => apiSend<ApplicationCard>("POST", `/api/applications/${appId}/mark-applied`),
    onSuccess: () => {
      refresh();
      show({ text: "Marked applied" });
    },
    onError: fail,
  });
  const sendMail = useMutation({
    mutationFn: () => apiSend<Mail>("POST", `/api/applications/${appId}/mail`),
    onSuccess: () => {
      refresh();
      qc.invalidateQueries({ queryKey: ["mail"] });
      show({ text: "Email queued" });
    },
    onError: fail,
  });
  const postStatus = (status: string) => apiSend<ApplicationCard>("POST", `/api/applications/${appId}/status`, { status });
  // The Tracker's moves (NEXT), with the same toast and Undo back to the status it had.
  const setStatus = useMutation({
    mutationFn: ({ to }: { to: string; from: string }) => postStatus(to),
    onSuccess: (_card, { to, from }) => {
      refresh();
      show({
        text: MOVED[to],
        undo: async () => {
          try {
            await postStatus(from);
          } finally {
            refresh();
          }
        },
      });
    },
    onError: fail,
  });

  // Back to wherever the job was opened from (Review, Home, a filtered Tracker); a page opened directly
  // follows the link to its list.
  const backLink = (
    <Link
      to={back}
      className="back"
      onClick={(e) => {
        if (location.key === "default") return;
        e.preventDefault();
        navigate(-1);
      }}
    >
      ‹ {backLabel}
    </Link>
  );

  if (isError) {
    return (
      <div className="screen">
        {backLink}
        {error instanceof ApiError && error.status === 404 ? (
          <p>Application not found</p>
        ) : (
          <p className="muted">{errorText(error)}</p>
        )}
      </div>
    );
  }
  if (!data) return <div className="screen"><Skeleton block lines={4} /></div>;

  const { job } = data;
  const kind = applyKind(data);
  const inReview = REVIEW.includes(data.status);
  const posting = postingUrl(data);
  const busy = apply.isPending || skip.isPending || markApplied.isPending || saveAnswers.isPending;
  const description = data.description ?? "";
  const events = [...data.events].sort((a, b) => new Date(b.at).getTime() - new Date(a.at).getTime());
  const resumeName = resume.data?.name ?? "your resume";
  const moves = NEXT[data.status] ?? [];
  // A CAPTCHA or verification challenge would stop a retry the same way: the owner applies on the posting.
  const challenge = isChallengeFailure(data);

  // Applied (or marked applied on the company site) with an address and no email yet.
  const canSendMail = !data.mail && (data.status === "applied" || (kind === "external" && data.status === "matched")) && job.emails.some((e) => e.trim());

  let bar: ReactNode = null;
  if (inReview && kind !== "invite") {
    if (data.status === "needs_answer") {
      bar = (
        <>
          {hasQuestions(data)
            ? <button type="button" className="btn pri" onClick={() => setAnswering(true)}>Answer questions</button>
            : <button type="button" className="btn pri" disabled={busy} onClick={applyOnce}>Apply again</button>}
          <TakeoverButton card={data} />
          <button type="button" className="btn sec" disabled={busy} onClick={() => markApplied.mutate()}>Mark applied</button>
          <button type="button" className="btn sec" disabled={busy} onClick={() => skip.mutate()}>Skip</button>
        </>
      );
    } else if (appliesHere(data)) {
      bar = (
        <>
          <button type="button" className="btn pri" disabled={busy} onClick={() => setConfirm(true)}>Apply</button>
          <button type="button" className="btn sec" disabled={busy} onClick={() => skip.mutate()}>Skip</button>
          {posting && <a className="btn sec" href={posting} target="_blank" rel="noopener noreferrer">{siteLabel(posting)}</a>}
        </>
      );
    } else {
      bar = (
        <>
          {fillsForm(data) && <TakeoverButton card={data} fill className="btn pri" label="Fill on company site" />}
          {posting && <a className={fillsForm(data) ? "btn sec" : "btn pri"} href={posting} target="_blank" rel="noopener noreferrer">{siteLabel(posting)}</a>}
          {!fillsForm(data) && <TakeoverButton card={data} />}
          <button type="button" className="btn sec" disabled={busy} onClick={() => markApplied.mutate()}>Mark applied</button>
          <button type="button" className="btn sec" disabled={busy} onClick={() => skip.mutate()}>Skip</button>
        </>
      );
    }
  } else if (data.status === "queued") {
    // Waiting for the robot: it can still be taken out of the queue (Undo puts it back).
    bar = <button type="button" className="btn sec" disabled={busy} onClick={() => skip.mutate()}>Skip</button>;
  } else if (data.status === "takeover" || data.status === "takeover_queued") {
    bar = <Link className="btn pri" to={`/takeover/${data.id}`}>Continue Take over</Link>;
  }

  return (
    <div className="screen jd">
      {backLink}
      <Header card={data} status={!inReview} />
      <button type="button" className="t-meta jd-ask" onClick={() => openChat(data.id)}>Ask about this job</button>
      {!TRACKED.includes(data.status) && <SaveButton card={data} variant="text" className="btn sec jd-save" />}

      {data.status === "needs_answer" && kind !== "invite" && (
        <section className="jd-sec" aria-label={needsLabel(data)}>
          <span className="tag t-needs">{needsLabel(data)}</span>
          <p>{needsWhy(data)}</p>
        </section>
      )}
      {inReview && kind === "invite" && (
        <section className="jd-sec" aria-label="Recruiter invite">
          <InviteActions card={data} onSkip={() => skip.mutate()} onMark={() => markApplied.mutate()} />
        </section>
      )}

      {!inReview && (
        <section className="jd-sec jd-actions" aria-label="Status">
          <div className="btns">
            {posting && (
              <a className="btn sec" href={posting} target="_blank" rel="noopener noreferrer">Open job</a>
            )}
            {moves.length > 0 && (
              <button type="button" className="btn sec" onClick={() => setMenu((m) => !m)} disabled={setStatus.isPending}>
                Set status
              </button>
            )}
          </div>
          {data.status === "failed" && (
            <>
              <div className="fail">{data.last_error || "Apply failed"}</div>
              {data.has_screenshot && (
                <a className="shot" href={`/api/applications/${data.id}/screenshot`} target="_blank" rel="noopener noreferrer">
                  <img src={`/api/applications/${data.id}/screenshot`} alt="Screenshot of the failed apply" />
                </a>
              )}
              <div className="btns">
                {challenge
                  ? posting && <a className="btn pri" href={posting} target="_blank" rel="noopener noreferrer">Open</a>
                  : appliesHere(data) && (
                      <button type="button" className="btn pri" onClick={applyOnce} disabled={busy}>Retry</button>
                    )}
                <TakeoverButton card={data} />
                <button type="button" className="btn sec" onClick={() => markApplied.mutate()} disabled={busy}>Mark applied</button>
                <button type="button" className="btn sec" onClick={() => skip.mutate()} disabled={busy}>Skip</button>
              </div>
            </>
          )}
          {menu && (
            <div className="sheet" role="menu">
              {moves.map((o) => (
                <button
                  key={o.status}
                  type="button"
                  role="menuitem"
                  className="btn sec"
                  onClick={() => {
                    setMenu(false);
                    setStatus.mutate({ to: o.status, from: data.status });
                  }}
                >
                  {o.label}
                </button>
              ))}
            </div>
          )}
        </section>
      )}

      {(data.mail || canSendMail) && (
        <section className="jd-sec" aria-label="Recruiter email">
          <h3 className="t-section">Recruiter email</h3>
          {data.mail ? <MailSummary mail={data.mail} /> : (
            <div className="btns">
              <button type="button" className="btn pri" onClick={() => setComposing(true)}>Compose with AI</button>
              <button type="button" className="btn sec" disabled={sendMail.isPending} onClick={() => sendMail.mutate()}>Send template email</button>
            </div>
          )}
        </section>
      )}

      {data.status === "interview" && <InterviewEditor card={data} />}

      <section className="jd-sec jd-match" aria-label="Why this matches">
        <h3 className="t-section">Why this matches</h3>
        <div className="jd-score">
          <MatchRing score={data.score} size={48} />
          <div>
            <div className="t-meta">Match score</div>
            <div className="t-meta">{data.profile_name ? `Profile: ${data.profile_name}` : "No profile recorded"}</div>
          </div>
        </div>
        {data.matched_keywords.length > 0 ? (
          <Tags label="Matched keywords" items={data.matched_keywords} />
        ) : (
          <div className="t-meta">No keyword matches</div>
        )}
        <p className="jd-why">{whySentence(data)}</p>
      </section>

      {/* An invite's description is its message, already shown with the invite actions. */}
      {description && !(data.invite && description === data.invite.message) && <Description text={description} />}

      {/* Only before applying: once sent, a tailored resume can no longer be used for this job. */}
      {TAILOR_STATUSES.includes(data.status) && (
        <section className="jd-sec" aria-label="Resume">
          <button type="button" className="btn sec" onClick={() => setTailoring(true)}>Tailor resume</button>
        </section>
      )}

      {(data.messages?.length ?? 0) > 0 && <Messages items={data.messages ?? []} />}

      {job.skills.length > 0 && (
        <Section title="Skills">
          <Tags label="Skills" items={job.skills} />
        </Section>
      )}

      {!inReview && (
        <>
          <h3 className="jd-tl-h">Timeline</h3>
          <ol className={`jd-tl${events.length ? "" : " none"}`}>
            {events.length === 0 && <li className="muted">No events yet.</li>}
            {events.map((e, i) => (
              <li key={`${e.at}-${i}`} className={eventTone(e)}>
                <span className="ev">{eventLabel(e)}</span>
                <time dateTime={e.at}>{relativeTime(e.at)}</time>
              </li>
            ))}
          </ol>
        </>
      )}

      {bar && <StickyBar>{bar}</StickyBar>}

      <Sheet open={confirm} onClose={() => setConfirm(false)} title={`Apply with ${resumeName}?`}>
        <p className="t-meta">{job.title} · {job.company}</p>
        <div className="sheet">
          <button
            type="button"
            className="btn pri"
            disabled={apply.isPending}
            onClick={applyOnce}
          >
            Confirm apply
          </button>
          <button type="button" className="btn sec" onClick={() => setConfirm(false)}>Cancel</button>
        </div>
      </Sheet>
      <Sheet open={composing} onClose={() => setComposing(false)} title="Email the recruiter">
        <p className="t-meta">{job.title} · {job.company}</p>
        {composing && appId && <ComposeMail appId={appId} onDone={() => { setComposing(false); refresh(); }} />}
      </Sheet>
      <TailorSheet open={tailoring} onClose={() => setTailoring(false)} appId={appId} portal={job.portal} />
      <Sheet open={answering} onClose={() => setAnswering(false)} title="Answer questions">
        <p className="t-meta">{job.title} · {job.company}</p>
        <AnswerStepper
          questions={data.pending_questions}
          answers={draft}
          onAnswersChange={setDraft}
          onSubmit={(answers) => saveAnswers.mutateAsync(answers)}
        />
      </Sheet>
    </div>
  );
}
