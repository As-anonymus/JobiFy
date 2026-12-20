import type { QueryClient } from "@tanstack/react-query";
import { apiGet } from "./client";
import { machineName } from "./machine";
import type { Home } from "./types";

// Hold reasons from the apply queue (backend/jobapp/apply_queue.py) in the words of a toast.
const WAITS: Record<string, string> = {
  "Outside active hours": "will apply in active hours",
  "Daily cap reached": "will apply tomorrow (daily cap reached)",
  Paused: "will apply after you resume",
};

/** The toast after queueing a job: "applying on the Mac", or why the queue is holding. */
export function queuedMessage(home: Home | undefined, portal: string): string {
  const wait = home?.worker.portals.find((p) => p.portal === portal)?.queue_wait;
  if (!wait) return `Queued — applying on the ${machineName()}`;
  return `Queued — ${WAITS[wait] ?? `on hold: ${wait}`}`;
}

/** Fetch Home now (the job was just queued, so its hold reason is current), or undefined on error. */
export async function freshHome(qc: QueryClient): Promise<Home | undefined> {
  try {
    return await qc.fetchQuery({ queryKey: ["home"], queryFn: () => apiGet<Home>("/api/home"), staleTime: 0 });
  } catch {
    return undefined;
  }
}
