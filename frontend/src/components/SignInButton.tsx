import { useMutation } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { apiSend } from "../api/client";
import { useToast } from "./ToastHost";

/** Sites the phone can sign in to through a live view of the app's own window. */
export const SIGN_IN_PORTALS = ["naukri", "linkedin", "instahyre"];

/** Opens the site's login page in the app's window on the Mac and shows it here, like Take over. */
export function SignInButton({ portal, className = "btn pri" }: { portal: string; className?: string }) {
  const navigate = useNavigate();
  const { show } = useToast();
  const start = useMutation({
    mutationFn: () => apiSend<{ id: number }>("POST", `/api/portals/${portal}/sign-in`),
    onSuccess: (r) => navigate(`/takeover/${r.id}`),
    onError: (e) => show({ text: e instanceof Error ? e.message : "Request failed" }),
  });
  if (!SIGN_IN_PORTALS.includes(portal)) return null;
  return (
    <button type="button" className={className} disabled={start.isPending} onClick={() => start.mutate()}>
      {start.isPending ? "Opening…" : "Sign in"}
    </button>
  );
}
