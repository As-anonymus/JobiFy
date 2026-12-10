import type { LucideIcon } from "lucide-react";
import { Link } from "react-router-dom";

/** An icon, one line, and an optional action (a button, or a link when `to` is given). */
export function EmptyState({
  icon: Icon,
  title,
  hint,
  action,
}: {
  icon: LucideIcon;
  title: string;
  hint?: string;
  action?: { label: string; onClick?: () => void; to?: string };
}) {
  return (
    <div className="state">
      <span className="ico" aria-hidden="true"><Icon size={24} /></span>
      <h3 className="t-section">{title}</h3>
      {hint && <p className="t-meta">{hint}</p>}
      {action?.to && <Link to={action.to} className="btn sec">{action.label}</Link>}
      {action && !action.to && <button type="button" className="btn sec" onClick={action.onClick}>{action.label}</button>}
    </div>
  );
}
