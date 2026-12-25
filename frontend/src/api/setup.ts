import { useQuery } from "@tanstack/react-query";
import { ApiError, apiGet, detailMessage } from "./client";

/** `GET /api/setup/steps`: what a new install still needs. */
export type SetupSteps = {
  pin: boolean; installed: boolean; email: string; chrome: boolean; resume: boolean; name: boolean; search: boolean; gmail: boolean;
};

export const useSetupSteps = () =>
  useQuery({ queryKey: ["setup-steps"], queryFn: () => apiGet<SetupSteps>("/api/setup/steps"), retry: false });

/** What JobiFy can't work without; Gmail is optional. */
export const setupLeft = (s: SetupSteps) => [s.chrome, s.resume, s.name, s.search].filter((ok) => !ok).length;

/** The PDF goes up exactly as it is. */
export async function uploadResume(file: File): Promise<void> {
  const res = await fetch("/api/setup/resume", {
    method: "PUT", credentials: "include", headers: { "Content-Type": "application/pdf", "X-File-Name": encodeURIComponent(file.name) }, body: file,
  });
  if (res.ok) return;
  const data = await res.json().catch(() => null);
  throw new ApiError(res.status, detailMessage(data?.detail) ?? "The upload failed");
}
