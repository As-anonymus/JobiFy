import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { apiSend } from "../api/client";
import { formatLocal, fromLocalInput, toLocalInput } from "../api/format";
import type { ApplicationCard } from "../api/types";
import { useToast } from "./ToastHost";

/** The Interview row on a job in the Interview status: a local date-time and a note, saved as UTC. */
export function InterviewEditor({ card }: { card: ApplicationCard }) {
  const qc = useQueryClient();
  const { show } = useToast();
  const [when, setWhen] = useState(toLocalInput(card.interview_at));
  const [note, setNote] = useState(card.interview_note ?? "");
  useEffect(() => {
    setWhen(toLocalInput(card.interview_at));
    setNote(card.interview_note ?? "");
  }, [card.interview_at, card.interview_note]);
  const save = useMutation({
    mutationFn: () =>
      apiSend<ApplicationCard>("PUT", `/api/applications/${card.id}/interview`, {
        interview_at: fromLocalInput(when),
        note: note.trim() || null,
      }),
    onSuccess: () => {
      for (const k of ["application", "applications", "home"]) qc.invalidateQueries({ queryKey: [k] });
      show({ text: "Interview saved" });
    },
    onError: (e) => show({ text: e instanceof Error ? e.message : "Request failed" }),
  });
  const dirty = when !== toLocalInput(card.interview_at) || note.trim() !== (card.interview_note ?? "");
  return (
    <section className="jd-sec jd-iv rail-interview" aria-label="Interview">
      <h3 className="t-section">Interview</h3>
      {card.interview_at && <div className="jd-iv-when">{formatLocal(card.interview_at)}</div>}
      <div className="row2">
        <div className="field">
          <label className="k" htmlFor="interview-at">Date and time</label>
          <input id="interview-at" type="datetime-local" value={when} onChange={(e) => setWhen(e.target.value)} />
        </div>
        <div className="field">
          <label className="k" htmlFor="interview-note">Note</label>
          <input id="interview-note" maxLength={200} autoComplete="off" placeholder="Round, link or interviewer" value={note} onChange={(e) => setNote(e.target.value)} />
        </div>
      </div>
      <div className="btns">
        <button type="button" className="btn sec" disabled={!dirty || save.isPending} onClick={() => save.mutate()}>Save interview</button>
      </div>
    </section>
  );
}
