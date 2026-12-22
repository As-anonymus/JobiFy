import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { apiGet, apiSend } from "../api/client";
import { useToast } from "./Toast";

interface Missing { label: string; kind: string; options: string[]; companies: string[] }
const FIRST = 6;

function Row({ item, busy, onSave, onHide }: { item: Missing; busy: boolean; onSave: (answer: string) => void; onHide: () => void }) {
  const [value, setValue] = useState("");
  return (
    <form className="miss" onSubmit={(e) => { e.preventDefault(); if (value.trim()) onSave(value.trim()); }}>
      <label className="field">
        <span className="k">{item.label}</span>
        {item.options.length > 0 ? (
          <select value={value} onChange={(e) => setValue(e.target.value)}>
            <option value="">Choose…</option>
            {item.options.map((o) => <option key={o} value={o}>{o}</option>)}
          </select>
        ) : (
          <input value={value} inputMode={item.kind === "number" ? "decimal" : undefined} type={item.kind === "date" ? "date" : "text"} onChange={(e) => setValue(e.target.value)} />
        )}
      </label>
      <div className="xs muted">{item.companies.length ? `Asked by ${item.companies.join(", ")}` : "Common on company forms"}</div>
      <div className="btns">
        <button type="submit" className="btn sec" disabled={busy || !value.trim()}>Save</button>
        <button type="button" className="btn ter" disabled={busy} onClick={onHide}>Not needed</button>
      </div>
    </form>
  );
}

/** Questions company forms ask that have no saved answer: answered once here, used everywhere after. */
export function MissingAnswers() {
  const qc = useQueryClient();
  const toast = useToast();
  const [open, setOpen] = useState(false);
  const [all, setAll] = useState(false);
  const q = useQuery({ queryKey: ["answers-missing"], queryFn: () => apiGet<Missing[]>("/api/answers/missing") });
  const onError = (e: unknown) => toast(e instanceof Error ? e.message : "Request failed");
  const after = (list: Missing[]) => qc.setQueryData(["answers-missing"], list);
  const save = useMutation({
    mutationFn: ({ item, answer }: { item: Missing; answer: string }) =>
      apiSend<Missing[]>("POST", "/api/answers/missing", { label: item.label, kind: item.kind, options: item.options, answer }),
    onSuccess: (list) => { after(list); void qc.invalidateQueries({ queryKey: ["answers"] }); toast("Saved"); },
    onError,
  });
  const hide = useMutation({
    mutationFn: (item: Missing) => apiSend<Missing[]>("POST", "/api/answers/missing/dismiss", { label: item.label }),
    onSuccess: after,
    onError,
  });
  const list = q.data ?? [];
  if (list.length === 0) return null;
  const asked = list.filter((i) => i.companies.length > 0).length;
  return (
    <div className="same-q">
      <button type="button" className="same-q-toggle" aria-expanded={open} onClick={() => setOpen(!open)}>
        <span className="main"><span className="t">{list.length === 1 ? "1 answer is" : `${list.length} answers are`} missing</span>
          <span className="sub">{asked > 0 ? `${asked} came up on real applications. ` : ""}Answer each once and it is used from then on.</span></span>
        <span className="fold-act" aria-hidden="true">{open ? "Hide" : "Answer"}</span>
      </button>
      {open && (all ? list : list.slice(0, FIRST)).map((item) => (
        <Row key={item.label} item={item} busy={save.isPending || hide.isPending}
          onSave={(answer) => save.mutate({ item, answer })} onHide={() => hide.mutate(item)} />
      ))}
      {open && !all && list.length > FIRST && <button type="button" className="btn ter" onClick={() => setAll(true)}>Show all {list.length}</button>}
    </div>
  );
}
