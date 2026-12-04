import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { apiGet, apiSend } from "../api/client";
import { nextScanLabel } from "../api/format";
import type { ApplicationCard, Home, Review as ReviewData } from "../api/types";
import { JobCard } from "../components/JobCard";
import { useToast } from "../components/Toast";

type Action = "skip" | "mark-applied";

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
    onSuccess: () => qc.invalidateQueries({ queryKey: ["home"] }),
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
            <div className="btns">
              <button type="button" className="btn" onClick={() => act.mutate({ id: c.id, action: "skip" })}>Skip</button>
              <a className="btn" href={c.job.external_url ?? c.job.url} target="_blank" rel="noopener noreferrer">Open</a>
              <button type="button" className="btn pri" onClick={() => act.mutate({ id: c.id, action: "mark-applied" })}>Mark applied</button>
            </div>
          }
        />
      ))}
    </div>
  );
}
