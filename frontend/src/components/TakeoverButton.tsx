import { useMutation } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { apiSend } from "../api/client";
import type { ApplicationCard } from "../api/types";
import { useToast } from "./ToastHost";

/** Take over is offered only when the backend says this application is eligible; a missing flag is false. */
export const canTakeover = (c: Pick<ApplicationCard, "can_takeover">): boolean => c.can_takeover === true;

/** Asks the Mac to take over this application, then opens the live view. A 409 (another session is live,
 * or the application isn't eligible) shows the server's reason and stays put. */
export function TakeoverButton({ card, className = "btn sec", label = "Take over" }: { card: ApplicationCard; className?: string; label?: string }) {
  const navigate = useNavigate();
  const { show } = useToast();
  const start = useMutation({
    mutationFn: () => apiSend("POST", `/api/applications/${card.id}/takeover`),
    onSuccess: () => navigate(`/takeover/${card.id}`),
    onError: (e) => show({ text: e instanceof Error && e.message ? e.message : "Can't start Take over" }),
  });
  if (!canTakeover(card)) return null;
  return (
    <button type="button" className={className} disabled={start.isPending} onClick={() => start.mutate()}>
      {label}
    </button>
  );
}
