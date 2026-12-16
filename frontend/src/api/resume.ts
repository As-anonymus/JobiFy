import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiGet, apiSend } from "./client";

export type AiProvider = "openai" | "gemini" | "xai";

export const AI_PROVIDERS: { value: AiProvider; label: string }[] = [
  { value: "openai", label: "OpenAI" },
  { value: "gemini", label: "Gemini" },
  { value: "xai", label: "xAI" },
];

/** The `ai` block of `GET /api/connections`. The key itself is never sent. */
export interface AiConnection {
  provider: AiProvider | null;
  model: string | null;
  connected: boolean;
  /** Local AI (Ollama on this Mac): used instead of the online provider while `use` is on. */
  local?: { use: boolean; model: string | null };
}

export interface ResumeVersion {
  number: number;
  label: string | null;
  job_id: number | null;
  job_title: string | null;
  company: string | null;
  created_at: string;
  is_default: boolean;
  provider: string | null;
  model: string | null;
}

export interface TailorDraft {
  draft_id: string;
  warnings: string[];
  changed: { before: string | null; after: string }[];
  pdf_url: string;
}

export const CONNECT_AI_HINT = "Connect an AI provider in Profile › Connections";

export const versionsKey = ["resume-versions"] as const;
export const promptKey = ["resume-prompt"] as const;

export const useResumeVersions = () => useQuery({ queryKey: versionsKey, queryFn: () => apiGet<ResumeVersion[]>("/api/resume/versions") });
export const useResumePrompt = () => useQuery({ queryKey: promptKey, queryFn: () => apiGet<{ prompt: string; is_default: boolean }>("/api/resume/prompt") });

/** `PUT /api/resume/prompt`: a string saves it as the default, null resets to the built-in one. */
export function useSavePrompt() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (prompt: string | null) => apiSend<void>("PUT", "/api/resume/prompt", { prompt }),
    onSuccess: () => qc.invalidateQueries({ queryKey: promptKey }),
  });
}

export function useVersionActions() {
  const qc = useQueryClient();
  const done = () => qc.invalidateQueries({ queryKey: versionsKey });
  return {
    makeDefault: useMutation({ mutationFn: (n: number) => apiSend<void>("POST", `/api/resume/versions/${n}/default`), onSuccess: done }),
    remove: useMutation({ mutationFn: (n: number) => apiSend<void>("DELETE", `/api/resume/versions/${n}`), onSuccess: done }),
  };
}

export const useGenerateTailor = (appId: string | undefined) =>
  useMutation({ mutationFn: (prompt: string) => apiSend<TailorDraft>("POST", `/api/jobs/${appId}/tailor`, { prompt }) });

export function useSaveDraft() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => apiSend<{ number: number }>("POST", `/api/tailor/drafts/${id}/save`),
    onSuccess: () => qc.invalidateQueries({ queryKey: versionsKey }),
  });
}

export const useDiscardDraft = () => useMutation({ mutationFn: (id: string) => apiSend<void>("DELETE", `/api/tailor/drafts/${id}`) });
