import { Link } from "react-router-dom";

/** The small "?" in a screen header that opens the Help page. */
export function HelpButton() {
  return (
    <Link to="/help" className="icon-btn help-btn" aria-label="Help">
      <span aria-hidden="true">?</span>
    </Link>
  );
}
