import { useMutation, useQueryClient } from "@tanstack/react-query";
import { apiSend } from "../api/client";
import { SOURCE_LABELS, chipLabel } from "../api/format";
import { useToast } from "./ToastHost";

const WHY: Record<string, string> = {
  started: "Trying again now", running: "Already scanning", paused: "Error cleared. It scans when you resume.",
  inactive: "Error cleared. It scans at its next active hour.", needs_login: "Sign in first",
  credit: "The monthly credit is used up. It starts again next month.",
};

/** Clears a job site's error and scans it again now. */
export function TryAgainButton({ portal, className = "btn sec" }: { portal: string; className?: string }) {
  const qc = useQueryClient();
  const { show } = useToast();
  const retry = useMutation({
    mutationFn: () => apiSend<{ started: boolean; reason: string }>("POST", `/api/portals/${portal}/retry`),
    onSuccess: (r) => {
      show({ text: WHY[r.reason] ?? "Error cleared" });
      return qc.invalidateQueries({ queryKey: ["home"] });
    },
    onError: (e) => show({ text: e instanceof Error ? e.message : "Request failed" }),
  });
  return (
    <button type="button" className={className} aria-label={`Try ${SOURCE_LABELS[portal] ?? chipLabel(portal)} again`}
      disabled={retry.isPending} onClick={() => retry.mutate()}>
      {retry.isPending ? "Trying…" : "Try again"}
    </button>
  );
}
