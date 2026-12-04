import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { apiGet, apiSend } from "../api/client";
import type { Home } from "../api/types";
import { useToast } from "../components/Toast";

export default function More() {
  const qc = useQueryClient();
  const toast = useToast();
  const me = useQuery({ queryKey: ["me"], queryFn: () => apiGet<{ email: string }>("/api/me") });
  const home = useQuery({ queryKey: ["home"], queryFn: () => apiGet<Home>("/api/home") });
  const naukri = home.data?.worker.portals.find((p) => p.portal === "naukri");
  const loginOk = useMutation({
    mutationFn: () => apiSend<void>("POST", "/api/portals/naukri/login-ok"),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["home"] }),
    onError: (e) => toast(e instanceof Error ? e.message : "Request failed"),
  });
  const healthy = naukri?.health === "ok";

  return (
    <div className="screen">
      <h2>More</h2>
      <div className="card">
        <div className="set disabled">
          <div className="main">
            <div className="t">Tailor resume</div>
            <div className="xs muted">Coming soon</div>
          </div>
          <input type="checkbox" role="switch" aria-label="Tailor resume" disabled checked={false} readOnly />
        </div>
        <Link to="/more/answers" className="row set">
          <div className="main"><div className="t">Answer bank</div><div className="xs muted">Saved answers for application questions</div></div>
          <span className="chev" aria-hidden="true">›</span>
        </Link>
        <Link to="/more/pacing" className="row set">
          <div className="main"><div className="t">Pacing</div><div className="xs muted">Scan timing, caps and active hours</div></div>
          <span className="chev" aria-hidden="true">›</span>
        </Link>
      </div>
      <h3>Connections</h3>
      <div className="card">
        <div className="set">
          <div className="main">
            <div className="t">Google (login + Gmail)</div>
            <div className="xs muted">{me.data?.email ?? "…"}</div>
          </div>
        </div>
        <div className="set">
          <div className="main">
            <div className="t">Naukri</div>
            <div className="xs muted">
              {!naukri ? "…" : healthy ? "Logged in on the Mac" : `Needs attention: ${naukri.health}${naukri.last_error ? ` — ${naukri.last_error}` : ""}`}
            </div>
          </div>
          {naukri && <span className={`chip ${healthy ? "c-ok" : "c-bad"}`}>●</span>}
        </div>
        {naukri && !healthy && (
          <div className="btns">
            <button type="button" className="btn pri" disabled={loginOk.isPending} onClick={() => loginOk.mutate()}>
              I've logged in again
            </button>
          </div>
        )}
      </div>
      <h3>About</h3>
      <div className="card sm muted">Job App · v{__APP_VERSION__}</div>
    </div>
  );
}
