import { CircleAlert } from "lucide-react";

/** A message and a Retry button. */
export function ErrorState({ title = "Something went wrong", message, onRetry }: { title?: string; message?: string; onRetry?: () => void }) {
  return (
    <div className="state bad" role="alert">
      <span className="ico" aria-hidden="true"><CircleAlert size={24} /></span>
      <h2 className="t-section">{title}</h2>
      {message && <p className="t-meta">{message}</p>}
      {onRetry && <button type="button" className="btn pri" onClick={onRetry}>Retry</button>}
    </div>
  );
}
