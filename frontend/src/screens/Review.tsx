import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { apiGet, apiSend } from "../api/client";
import { nextScanLabel } from "../api/format";
import { freshHome, queuedMessage } from "../api/queued";
import type { ApplicationCard, Home, Review as ReviewData } from "../api/types";
import { JobCard } from "../components/JobCard";
import { QuestionInput, isAnswered, type AnswerValue } from "../components/QuestionInput";
import { useToast } from "../components/Toast";

type Action = "skip" | "mark-applied" | "apply";
type Answers = Record<string, AnswerValue>;

function NeedsAnswer({ card, busy, onSubmit, onAction }: {
  card: ApplicationCard;
  busy: boolean;
  onSubmit: (a: Answers) => void;
  onAction: (action: Action) => void;
}) {
  const [answers, setAnswers] = useState<Answers>({});
  const complete = card.pending_questions.every((q) => isAnswered(q, answers[q.text]));
  return (
    <>
      <div className="q">
        {card.pending_questions.map((q) => (
          <QuestionInput key={q.text} question={q} value={answers[q.text]} onChange={(v) => setAnswers((a) => ({ ...a, [q.text]: v }))} />
        ))}
        <div className="muted xs saved">Saved to your answer bank</div>
      </div>
      <div className="btns">
        <button type="button" className="btn" disabled={busy} onClick={() => onAction("skip")}>Skip</button>
        <button type="button" className="btn" disabled={busy} onClick={() => onAction("mark-applied")}>Applied on Naukri</button>
        <button type="button" className="btn pri" disabled={!complete || busy} onClick={() => onSubmit(answers)}>Save &amp; Apply</button>
      </div>
    </>
  );
}

const isEmail = (v: string | null | undefined): v is string =>
  !!v && /^[A-Za-z0-9._+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$/.test(v);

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

function InviteActions({ card, onSkip, onMark }: { card: ApplicationCard; onSkip: () => void; onMark: () => void }) {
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
        {inv.kind === "mail" && isEmail(inv.reply_to) && (
          <a className="btn" href={`mailto:${inv.reply_to}`}>{inv.reply_to}</a>
        )}
        <button type="button" className="btn pri" onClick={onMark}>Mark applied</button>
      </div>
    </>
  );
}

export default function Review() {
  const qc = useQueryClient();
  const toast = useToast();
  const [tab, setTab] = useState<"ready" | "needs_answer">("ready");
  const review = useQuery({ queryKey: ["review"], queryFn: () => apiGet<ReviewData>("/api/review") });
  const home = useQuery({ queryKey: ["home"], queryFn: () => apiGet<Home>("/api/home") });

  const act = useMutation({
    mutationFn: ({ id, action }: { id: number; action: Action }) =>
      apiSend<ApplicationCard>("POST", `/api/applications/${id}/${action}`),
    onMutate: async ({ id }) => {
      await qc.cancelQueries({ queryKey: ["review"] });
      const previous = qc.getQueryData<ReviewData>(["review"]);
      if (previous) {
        qc.setQueryData<ReviewData>(["review"], {
          ready: previous.ready.filter((c) => c.id !== id),
          needs_answer: previous.needs_answer.filter((c) => c.id !== id),
        });
      }
      return { previous };
    },
    onError: (e, _v, ctx) => {
      if (ctx?.previous) qc.setQueryData(["review"], ctx.previous);
      toast(e instanceof Error ? e.message : "Request failed");
    },
    onSuccess: async (card, { action }) => {
      if (action === "apply") {
        qc.invalidateQueries({ queryKey: ["review"] });
        toast(queuedMessage(await freshHome(qc), card.job.portal));
      } else {
        qc.invalidateQueries({ queryKey: ["home"] });
      }
    },
  });
  const saveAnswers = useMutation({
    mutationFn: ({ id, answers }: { id: number; answers: Answers }) =>
      apiSend<ApplicationCard>("POST", `/api/applications/${id}/answers`, {
        answers: Object.entries(answers).map(([question, answer]) => ({ question, answer })),
      }),
    onSuccess: async (card) => {
      qc.invalidateQueries({ queryKey: ["review"] });
      toast(queuedMessage(await freshHome(qc), card.job.portal));
    },
    onError: (e) => toast(e instanceof Error ? e.message : "Request failed"),
  });

  if (review.isError) return <div className="screen"><p className="muted">{review.error instanceof Error ? review.error.message : "Failed to load"}</p></div>;
  if (!review.data) return <div className="screen"><p className="muted">Loading…</p></div>;
  const { ready, needs_answer } = review.data;
  const list = tab === "ready" ? ready : needs_answer;
  return (
    <div className="screen">
      <h2>Review</h2>
      <div className="seg">
        <button type="button" className={tab === "ready" ? "on" : ""} onClick={() => setTab("ready")}>Ready · {ready.length}</button>
        <button type="button" className={tab === "needs_answer" ? "on" : ""} onClick={() => setTab("needs_answer")}>Needs answer · {needs_answer.length}</button>
      </div>
      {list.length === 0 && (
        <p className="muted">No new matches. {nextScanLabel(home.data?.worker.portals ?? []).replace(/^./, (c) => c.toUpperCase())}.</p>
      )}
      {list.map((c) => (
        <JobCard
          key={c.id}
          card={c}
          actions={
            c.invite && c.invite.kind !== "direct" ? (
              <InviteActions
                card={c}
                onSkip={() => act.mutate({ id: c.id, action: "skip" })}
                onMark={() => act.mutate({ id: c.id, action: "mark-applied" })}
              />
            ) : tab === "needs_answer" ? (
              <NeedsAnswer
                card={c}
                busy={saveAnswers.isPending && saveAnswers.variables?.id === c.id}
                onSubmit={(answers) => saveAnswers.mutate({ id: c.id, answers })}
                onAction={(action) => act.mutate({ id: c.id, action })}
              />
            ) : (
              <div className="btns">
                <button type="button" className="btn" onClick={() => act.mutate({ id: c.id, action: "skip" })}>Skip</button>
                {c.job.external_kind === "workday" ? (
                  <>
                    <a className="btn" href={c.job.external_url ?? c.job.url} target="_blank" rel="noopener noreferrer">Company site</a>
                    <button type="button" className="btn pri" onClick={() => act.mutate({ id: c.id, action: "apply" })}>Apply</button>
                  </>
                ) : c.job.external_kind ? (
                  <>
                    <a className="btn" href={c.job.external_url ?? c.job.url} target="_blank" rel="noopener noreferrer">Company site</a>
                    <button type="button" className="btn pri" onClick={() => act.mutate({ id: c.id, action: "mark-applied" })}>Mark applied</button>
                  </>
                ) : (
                  <button type="button" className="btn pri" onClick={() => act.mutate({ id: c.id, action: "apply" })}>Apply</button>
                )}
              </div>
            )
          }
        />
      ))}
    </div>
  );
}
