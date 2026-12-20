import { useQuery } from "@tanstack/react-query";
import { apiGet } from "./client";

// What to call the computer JobiFy runs on ("Mac", "PC"), from /api/health; remembered so a message shown before
// the server answers (or while it is unreachable) still names it. Before the first answer: "Mac".
const KEY = "jobapp-machine";

/** The machine's name for code outside React (toasts). */
export function machineName(): string {
  try {
    return localStorage.getItem(KEY) || "Mac";
  } catch {
    return "Mac";
  }
}

export function useMachine(): string {
  const q = useQuery({
    queryKey: ["health"],
    queryFn: () => apiGet<{ machine?: string }>("/api/health"),
    staleTime: Infinity,
    retry: false,
  });
  const m = q.data?.machine;
  if (m) {
    try {
      localStorage.setItem(KEY, m);
    } catch {
      /* private mode: just not remembered */
    }
    return m;
  }
  return machineName();
}
