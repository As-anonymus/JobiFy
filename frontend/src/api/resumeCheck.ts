import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiGet, apiSend } from "./client";
import { versionsKey } from "./resume";

/** What to score against: a resume version (default when absent) and optionally a job or a pasted description. */
export interface Target {
  version?: number;
  app_id?: number;
  job_text?: string;
}

export interface Check {
  key: string;
  label: string;
  status: "pass" | "warn" | "fail";
  points: number;
  max_points: number;
  fix: string | null;
}

export interface Extracted {
  name: string;
  contact: string[];
  sections: { title: string; items: { heading: string; dates: string | null; bullets: number }[] }[];
  skills: string[];
  words: number;
  pages: number;
  raw_text: string;
}

export interface ScoreResult {
  score: number;
  format_score: number;
  coverage: number | null;
  checks: Check[];
  matched: string[];
  missing: string[];
  version?: number;
  extracted?: Extracted;
}

export interface TurnResult {
  reply: string;
  score: ScoreResult;
  changed: { before: string | null; after: string }[];
  warnings: string[];
  pdf_url: string;
  turns: number;
}

export interface JobOption {
  app_id: number;
  title: string;
  company: string;
}

const BASE = "/api/resume-check";

export const useScore = (target: Target) =>
  useQuery({ queryKey: ["resume-check-score", target], queryFn: () => apiSend<ScoreResult>("POST", `${BASE}/score`, target) });

export const useJobSearch = (q: string, enabled: boolean) =>
  useQuery({
    queryKey: ["resume-check-jobs", q],
    queryFn: () => apiGet<JobOption[]>(`${BASE}/jobs?q=${encodeURIComponent(q)}`),
    enabled,
  });

export const useSuggest = () =>
  useMutation({ mutationFn: (target: Target) => apiSend<{ suggestions: { title: string; detail: string }[] }>("POST", `${BASE}/suggest`, target) });

/** The chat editor's calls; Update refreshes the resume versions list. */
export function useChat() {
  const qc = useQueryClient();
  return {
    start: useMutation({ mutationFn: (target: Target) => apiSend<{ session_id: string }>("POST", `${BASE}/chat`, target) }),
    send: useMutation({
      mutationFn: ({ id, message, fromSuggestion }: { id: string; message: string; fromSuggestion?: boolean }) =>
        apiSend<TurnResult>("POST", `${BASE}/chat/${id}`, fromSuggestion ? { message, from_suggestion: true } : { message }),
    }),
    undo: useMutation({ mutationFn: (id: string) => apiSend<TurnResult>("POST", `${BASE}/chat/${id}/undo`) }),
    reset: useMutation({ mutationFn: (id: string) => apiSend<TurnResult>("POST", `${BASE}/chat/${id}/reset`) }),
    update: useMutation({
      mutationFn: (id: string) => apiSend<{ number: number }>("POST", `${BASE}/chat/${id}/update`),
      onSuccess: () => qc.invalidateQueries({ queryKey: versionsKey }),
    }),
    discard: (id: string) => apiSend<void>("DELETE", `${BASE}/chat/${id}`).catch(() => undefined),
  };
}

export const pdfHref = (id: string, download = false) => `${BASE}/chat/${id}/pdf${download ? "?download=1" : ""}`;
