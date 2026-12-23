import { useMutation, useQueries, useQuery, useQueryClient, type UseQueryResult } from "@tanstack/react-query";
import { SegBox } from "../components/Segmented";
import { Skeleton } from "../components/Skeleton";
import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { apiGet, apiSend } from "../api/client";
import { SignInButton } from "../components/SignInButton";
import { TryAgainButton } from "../components/TryAgainButton";
import { LINKEDIN_LOGIN_MESSAGE, SOURCE_LABELS, chipLabel, isApplyPortal } from "../api/format";
import { AI_PROVIDERS, type AiConnection, type AiProvider } from "../api/resume";
import type { ApifyConnection, AppSettings, Connections, Home, PortalHealth, PortalSettings, Profile } from "../api/types";
import { NotificationSettings } from "../components/NotificationSettings";
import { ThemeControl } from "../components/ThemeControl";
import { useToast } from "../components/ToastHost";
import { AppUpdates } from "../components/AppUpdates";
import { GmailAppPassword } from "../components/GmailAppPassword";
import { PinSettings } from "../components/PinSettings";
import { Backups } from "../components/Backups";
import { machineName, useMachine } from "../api/machine";

/** `GET /api/resume`: the resume file the app applies with. */
interface ResumeInfo {
  name: string;
  size_bytes: number;
  modified_at: string;
}

const summary = (p: Profile) =>
  [p.locations.join(", "), p.work_modes.map(chipLabel).join(", "), p.keywords.join(", ")]
    .filter(Boolean)
    .join(" · ");

const fileSize = (bytes: number) =>
  bytes < 1024 ? `${bytes} B` : bytes < 1024 * 1024 ? `${Math.round(bytes / 1024)} KB` : `${(bytes / (1024 * 1024)).toFixed(1)} MB`;

const shortDate = (iso: string) => new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });

const errorText = (e: unknown) => (e instanceof Error ? e.message : "Failed to load");

/** A settings group: a display-face title over one panel of rows split by rules. */
function HubCard({ title, id: anchor, foot, children }: { title: string; id?: string; foot?: ReactNode; children: ReactNode }) {
  const id = useId();
  return (
    <section className="hub" id={anchor} aria-labelledby={id}>
      <h3 id={id} className="hub-title">{title}</h3>
      <div className="hub-panel">{children}</div>
      {foot}
    </section>
  );
}

/** A setting row whose editor stays folded away until tapped, so a card reads as short rows. */
function Fold({ title, meta, open, children }: { title: string; meta: ReactNode; open?: boolean; children: ReactNode }) {
  return (
    <details className="fold" open={open}>
      <summary className="set">
        <div className="main">
          <div className="t">{title}</div>
          <div className="xs muted">{meta}</div>
        </div>
        <span className="fold-act" aria-hidden="true">Change</span>
      </summary>
      <div className="fold-body">{children}</div>
    </details>
  );
}

function SearchProfiles() {
  const { data, isError, error } = useQuery({ queryKey: ["profiles"], queryFn: () => apiGet<Profile[]>("/api/profiles") });
  return (
    <>
      {isError && <p className="xs muted">{errorText(error)}</p>}
      {!data && !isError && <Skeleton lines={2} />}
      {data?.length === 0 && <p className="xs muted">No profiles yet.</p>}
      {data?.map((p) => (
        <Link key={p.id} to={`/profile/search/${p.id}`} className="row set">
          <div className="main">
            <div className="t">{p.name}</div>
            <div className="xs muted">{summary(p)}</div>
          </div>
          <span className="chev" aria-hidden="true">›</span>
        </Link>
      ))}
      <Link to="/profile/search/new" className="row set add-row">+ New search profile</Link>
    </>
  );
}

function Resume() {
  // Until the backend serves /api/resume (or when it 404s or the network fails) the card shows a dash.
  const resume = useQuery({ queryKey: ["resume"], queryFn: () => apiGet<ResumeInfo>("/api/resume"), retry: false });
  const r = resume.data;
  return (
    <SettingsLink to="/profile/resume" title="Resume"
      meta={r ? `${r.name} · ${fileSize(r.size_bytes)} · updated ${shortDate(r.modified_at)} · versions & prompt` : resume.isPending ? "…" : "—"} />
  );
}

function portalStatus(p: PortalHealth): string {
  if (p.health === "ok") return p.portal === "naukri" ? `Logged in on the ${machineName()}` : "Online";
  if (p.portal === "linkedin" && p.health === "needs_login") return LINKEDIN_LOGIN_MESSAGE;
  return p.last_error || "Needs attention";
}

/** A job site's connection as a rail colour and, when it needs something, a tag that says what. */
function portalRail(p: PortalHealth): { rail: string; tag?: [string, string] } {
  if (p.health === "ok") return { rail: "rail-sent" };
  if (p.health === "needs_login") return { rail: "rail-needs", tag: ["t-needs", "Needs sign-in"] };
  if (p.health === "paused" || p.paused) return { rail: "rail-idle", tag: ["t-idle", "Paused"] };
  if (p.health === "offline") return { rail: "rail-idle", tag: ["t-idle", "No internet"] };
  return { rail: "rail-failed", tag: ["t-failed", "Not working"] };
}

function JobSites({ home, conns }: { home: Home | undefined; conns: Connections | undefined }) {
  const qc = useQueryClient();
  const { show } = useToast();
  const portals = (home?.worker.portals ?? []).filter((p) => isApplyPortal(p.portal));
  const settings = useQueries({
    queries: portals.map((p) => ({
      queryKey: ["portal-settings", p.portal],
      queryFn: () => apiGet<PortalSettings>(`/api/settings/portals/${p.portal}`),
    })),
  });
  const loginOk = useMutation({
    mutationFn: (portal: string) => apiSend<void>("POST", `/api/portals/${portal}/login-ok`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["home"] }),
    onError: (e) => show({ text: e instanceof Error ? e.message : "Request failed" }),
  });
  return (
    <HubCard title="Job sites">
      {!home && <p className="xs muted">…</p>}
      {portals.map((p, i) => {
        const healthy = p.health === "ok";
        const ps = settings[i]?.data;
        const hours = ps ? `Active ${ps.active_start}–${ps.active_end} · ` : "";
        const { rail, tag } = portalRail(p);
        return (
          <div key={p.portal} className={`site ${rail}`}>
            <Link to="/profile/pacing" className="row set">
              <div className="main">
                <div className="t">{SOURCE_LABELS[p.portal] ?? chipLabel(p.portal)}{tag && <span className={`tag ${tag[0]}`}>{tag[1]}</span>}</div>
                <div className="xs muted">{healthy ? "" : `${portalStatus(p)} · `}{hours}{p.applied_today}/{p.daily_apply_cap} today</div>
              </div>
              <span className="chev" aria-hidden="true">›</span>
            </Link>
            {(p.health === "error" || p.health === "offline") && <div className="btns"><TryAgainButton portal={p.portal} /></div>}
            {p.health === "needs_login" && (
              <div className="btns">
                <SignInButton portal={p.portal} />
                <button type="button" className="btn sec" disabled={loginOk.isPending} onClick={() => loginOk.mutate(p.portal)}>
                  I've logged in again
                </button>
              </div>
            )}
          </div>
        );
      })}
      <SettingsLink to="/profile/pacing" title="Pacing" meta="Hours, daily caps and scan timing for every site" />
      <SettingsLink to="/profile/workday" title="Workday companies"
        meta={conns ? `${conns.workday_tenants.length} career sites · ${conns.workday_tenants.filter((t) => t.has_password).length} with an account` : "Career sites the app watches"} />
      <SettingsLink to="/profile/greenhouse" title="Greenhouse companies" meta="Job boards the app watches" />
      {conns?.apify && <ApifyRow key={String(conns.apify.cap_usd)} apify={conns.apify} />}
    </HubCard>
  );
}

function ConnectGmail() {
  return (
    <div className="btns">
      <button type="button" className="btn pri" onClick={() => window.location.assign("/auth/gmail/connect")}>
        Connect Gmail
      </button>
    </div>
  );
}

const usd = (n: number) => `$${n.toFixed(2)}`;

function ApifyRow({ apify }: { apify: ApifyConnection }) {
  const qc = useQueryClient();
  const { show } = useToast();
  const [token, setToken] = useState("");
  const [cap, setCap] = useState(String(apify.cap_usd));
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ["connections"] });
    void qc.invalidateQueries({ queryKey: ["home"] });
  };
  const onError = (e: unknown) => show({ text: e instanceof Error ? e.message : "Request failed" });
  const save = useMutation({
    mutationFn: (t: string) => apiSend<void>("PUT", "/api/connections/apify", { token: t }),
    onSuccess: () => {
      setToken(""); // never kept in the page once it is stored
      refresh();
    },
    onError,
  });
  const remove = useMutation({
    mutationFn: () => apiSend<void>("DELETE", "/api/connections/apify"),
    onSuccess: refresh,
    onError,
  });
  const saveCap = useMutation({
    mutationFn: (v: number) => apiSend<void>("PUT", "/api/connections/apify/cap", { cap_usd: v }),
    onSuccess: refresh,
    onError,
  });
  const scan = useMutation({
    mutationFn: (portal: string) => apiSend<{ started: boolean; reason: string }>("POST", `/api/portals/${portal}/scan`),
    onSuccess: (r) => {
      if (!r.started) show({ text: r.reason === "inactive" ? "Outside active hours" : `Not started: ${r.reason}` });
      refresh();
    },
    onError,
  });
  const capValue = Number(cap);
  const capValid = cap.trim() !== "" && Number.isFinite(capValue) && capValue >= 0 && capValue <= 5;
  return (
    <Fold title="Apify (LinkedIn, Indeed, careers feeds)" open={!apify.connected}
      meta={apify.connected ? `${usd(apify.used_usd)} of ${usd(apify.cap_usd)} this month` : "Not connected"}>
      {(
        <form
          className="btns"
          onSubmit={(e) => {
            e.preventDefault();
            if (token.trim()) save.mutate(token.trim());
          }}
        >
          <input
            type="password"
            autoComplete="off"
            aria-label={apify.connected ? "Replace Apify token" : "Apify token"}
            placeholder={apify.connected ? "Paste a new token to replace" : "Apify API token"}
            maxLength={200}
            value={token}
            onChange={(e) => setToken(e.target.value)}
          />
          <button type="submit" className="btn pri" disabled={!token.trim() || save.isPending}>{apify.connected ? "Replace token" : "Save token"}</button>
        </form>
      )}
      {apify.connected && (
        <>
          {apify.sources.map((s) => (
            <div className="set" key={s.portal}>
              <div className="main">
                <div className="t">{s.label}</div>
                <div className="xs muted">
                  {usd(s.used_usd)} of {usd(s.sub_budget_usd)}
                  {s.health === "needs_token" ? " · Token missing or invalid" : s.health === "error" ? ` · ${s.last_error || "Error"}` : ""}
                </div>
              </div>
              <button type="button" className="pill" disabled={scan.isPending} onClick={() => scan.mutate(s.portal)}>
                Scan now
              </button>
            </div>
          ))}
          <form
            className="btns"
            onSubmit={(e) => {
              e.preventDefault();
              if (capValid) saveCap.mutate(capValue);
            }}
          >
            <input type="number" inputMode="decimal" min={0} max={5} step="0.5" aria-label="Monthly cap (USD)" value={cap} onChange={(e) => setCap(e.target.value)} />
            <button type="submit" className="btn sec" disabled={!capValid || saveCap.isPending}>Save cap</button>
            <button type="button" className="btn sec" disabled={remove.isPending} onClick={() => remove.mutate()}>Disconnect</button>
          </form>
        </>
      )}
    </Fold>
  );
}

interface LocalSetup {
  ollama: boolean;
  missing: string[];
  size: string;
  install_hint: string;
  pull: { running: boolean; label: string | null; completed: number; total: number; done: string[]; error: string | null };
}

/** Local AI setup: Ollama's install step when it isn't running, else a one-tap download of the missing models. */
function LocalSetupRow({ machine }: { machine: string }) {
  const qc = useQueryClient();
  const { show } = useToast();
  const setup = useQuery({
    queryKey: ["local-setup"],
    queryFn: () => apiGet<LocalSetup>("/api/connections/ai/local/setup"),
    retry: false,
    refetchInterval: (q) => (q.state.data?.pull.running ? 2000 : false),
  });
  const pull = useMutation({
    mutationFn: () => apiSend<LocalSetup>("POST", "/api/connections/ai/local/pull"),
    onSuccess: (d) => qc.setQueryData(["local-setup"], d),
    onError: (e) => show({ text: e instanceof Error ? e.message : "Request failed" }),
  });
  const s = setup.data;
  const running = !!s?.pull.running;
  const was = useRef(false);
  useEffect(() => {
    if (was.current && !running) {
      // A download just ended: the model list and the chosen model may have changed.
      void qc.invalidateQueries({ queryKey: ["local-models"] });
      void qc.invalidateQueries({ queryKey: ["connections"] });
    }
    was.current = running;
  }, [running, qc]);
  if (!s) return null;
  if (!s.ollama) {
    return (
      <p className="xs">
        The local AI (Ollama) isn't running on this {machine}. Install it (<code>{s.install_hint}</code>) and open it,
        then come back: the app downloads the models for you.
      </p>
    );
  }
  if (running) {
    const pct = s.pull.total ? Math.floor((s.pull.completed / s.pull.total) * 100) : 0;
    return (
      <div className="local-pull" role="status" aria-live="polite">
        <div className="xs">Downloading the {s.pull.label ?? "model"}… {s.pull.total ? `${pct}%` : "starting"}</div>
        <progress max={100} value={pct} aria-label="Download progress" />
      </div>
    );
  }
  if (s.missing.length === 0) return null;
  return (
    <div className="local-pull">
      {s.pull.error && <p className="xs bad-text">{s.pull.error}</p>}
      <p className="xs">
        Local AI needs {s.missing.length > 1 ? "two models" : "one more model"} on this {machine}
        {s.missing.length > 1 ? ` (${s.size})` : ""}.
      </p>
      <div className="btns">
        <button type="button" className="btn pri" disabled={pull.isPending} onClick={() => pull.mutate()}>
          {s.pull.error ? "Try again" : "Download models"}
        </button>
      </div>
    </div>
  );
}

/** Online (the saved provider) or Local (Ollama on this Mac). Switching keeps the online key and model. */
function AiSection({ ai }: { ai: AiConnection }) {
  const qc = useQueryClient();
  const { show } = useToast();
  const local = ai.local ?? { use: false, model: null };
  const machine = useMachine();
  const onError = (e: unknown) => show({ text: e instanceof Error ? e.message : "Request failed" });
  const models = useQuery({
    queryKey: ["local-models"],
    queryFn: () => apiGet<{ models: string[] }>("/api/connections/ai/local/models"),
    enabled: local.use,
    retry: false,
  });
  const save = useMutation({
    mutationFn: (body: { use: boolean; model?: string }) => apiSend<void>("PUT", "/api/connections/ai/local", body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["connections"] }),
    onError,
  });
  const turnOn = async () => {
    // Pick the Mac's first writing model when none is chosen yet, so Local works straight away.
    const list = local.model ? null : await apiGet<{ models: string[] }>("/api/connections/ai/local/models").catch(() => null);
    save.mutate({ use: true, ...(list?.models[0] ? { model: list.models[0] } : {}) });
  };
  return (
    <>
      <div className="hub-group">
      <div className="set">
        <div className="main">
          <div className="t">AI writing</div>
          <div className="xs muted">
            {local.use
              ? `Local (this ${machine})${local.model ? ` · ${local.model.replace(/^hf\.co\/[^/]+\//, "")}` : " · no model chosen"}`
              : "Online provider below"}
          </div>
        </div>
      </div>
      <SegBox label="AI source">
        <button type="button" className={local.use ? "" : "on"} aria-pressed={!local.use}
          disabled={save.isPending} onClick={() => local.use && save.mutate({ use: false })}>Online</button>
        <button type="button" className={local.use ? "on" : ""} aria-pressed={local.use}
          disabled={save.isPending} onClick={() => !local.use && void turnOn()}>Local (this {machine})</button>
      </SegBox>
      <p className="xs muted">Local is free and private, but slower: about 6–12 seconds per email instead of 2–4.</p>
      {local.use && <LocalSetupRow machine={machine} />}
      {local.use && models.data && models.data.models.length > 0 && (
        <div className="btns">
          <select aria-label="Local model" value={local.model ?? ""} onChange={(e) => e.target.value && save.mutate({ use: true, model: e.target.value })}>
            {!local.model && <option value="">Choose a model</option>}
            {models.data.models.map((m) => <option key={m} value={m}>{m.replace(/^hf\.co\/[^/]+\//, "")}</option>)}
          </select>
        </div>
      )}
      </div>
      {!local.use && <AiRow ai={ai} />}
    </>
  );
}

function AiRow({ ai }: { ai: AiConnection }) {
  const qc = useQueryClient();
  const { show } = useToast();
  const [provider, setProvider] = useState<AiProvider>(ai.provider ?? "openai");
  const [key, setKey] = useState("");
  const [models, setModels] = useState<string[]>(ai.model ? [ai.model] : []);
  const [model, setModel] = useState(ai.model ?? "");
  const refresh = () => qc.invalidateQueries({ queryKey: ["connections"] });
  const onError = (e: unknown) => show({ text: e instanceof Error ? e.message : "Request failed" });
  const connect = useMutation({
    mutationFn: async () => {
      // The key goes to the Mac once and is cleared from the page; it is never read back.
      await apiSend<void>("PUT", "/api/connections/ai", { provider, ...(key.trim() ? { key: key.trim() } : {}) });
      setKey("");
      return apiGet<{ models: string[] }>(`/api/connections/ai/models?provider=${provider}`);
    },
    onSuccess: (r) => {
      setModels(r.models);
      if (!r.models.includes(model)) setModel("");
      void refresh();
    },
    onError,
  });
  const pick = useMutation({
    mutationFn: (m: string) => apiSend<void>("PUT", "/api/connections/ai", { provider, model: m }),
    onSuccess: refresh,
    onError,
  });
  const test = useMutation({
    mutationFn: () => apiSend<{ ok: boolean; message: string }>("POST", "/api/connections/ai/test"),
    onSuccess: (r) => show({ text: r.ok ? "AI connection works" : r.message || "Test failed" }),
    onError,
  });
  const remove = useMutation({
    mutationFn: () => apiSend<void>("DELETE", "/api/connections/ai"),
    onSuccess: () => {
      setModels([]);
      setModel("");
      void refresh();
    },
    onError,
  });
  const label = AI_PROVIDERS.find((p) => p.value === ai.provider)?.label;
  return (
    <Fold title="Online provider" open={!ai.connected}
      meta={ai.connected ? `${label ?? ai.provider}${ai.model ? ` · ${ai.model}` : " · no model chosen"}` : "Not connected"}>
      <form
        className="btns"
        onSubmit={(e) => {
          e.preventDefault();
          if (key.trim() || ai.connected) connect.mutate();
        }}
      >
        <select aria-label="AI provider" value={provider} onChange={(e) => setProvider(e.target.value as AiProvider)}>
          {AI_PROVIDERS.map((p) => <option key={p.value} value={p.value}>{p.label}</option>)}
        </select>
        <input
          type="password"
          autoComplete="off"
          aria-label={ai.connected ? "Replace key" : "AI key"}
          placeholder={ai.connected ? "Paste a new key to replace" : "API key"}
          maxLength={300}
          value={key}
          onChange={(e) => setKey(e.target.value)}
        />
        <button type="submit" className="btn sec" disabled={(!key.trim() && !ai.connected) || connect.isPending}>Load models</button>
      </form>
      {models.length > 0 && (
        <div className="btns">
          <select
            aria-label="AI model"
            value={model}
            onChange={(e) => {
              setModel(e.target.value);
              if (e.target.value) pick.mutate(e.target.value);
            }}
          >
            <option value="">Choose a model</option>
            {models.map((m) => <option key={m} value={m}>{m}</option>)}
          </select>
        </div>
      )}
      {ai.connected && (
        <div className="btns">
          <button type="button" className="btn sec" disabled={test.isPending || !ai.model} onClick={() => test.mutate()}>Test</button>
          <button type="button" className="btn sec" disabled={remove.isPending} onClick={() => remove.mutate()}>Disconnect</button>
        </div>
      )}
    </Fold>
  );
}

/** Recruiter emails: the switch, the follow-up delay and the follow-up text. The endpoint takes the whole body. */
function MailSettings() {
  const qc = useQueryClient();
  const { show } = useToast();
  const app = useQuery({ queryKey: ["app-settings"], queryFn: () => apiGet<AppSettings>("/api/settings/app") });
  const [template, setTemplate] = useState("");
  const savedTemplate = app.data?.followup_template;
  useEffect(() => {
    // Only a change to the saved template resets the box: a refetch or a toggle save keeps unsaved edits.
    if (savedTemplate !== undefined) setTemplate(savedTemplate ?? "");
  }, [savedTemplate]);
  const save = useMutation({
    mutationFn: (change: Partial<AppSettings>) =>
      apiSend<AppSettings>("PUT", "/api/settings/app", {
        daily_mail_cap: app.data?.daily_mail_cap ?? 0,
        tailor_enabled: app.data?.tailor_enabled ?? false,
        ...change,
      }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["app-settings"] });
      void qc.invalidateQueries({ queryKey: ["mail"] });
    },
    onError: (e) => show({ text: e instanceof Error ? e.message : "Request failed" }),
  });
  const a = app.data;
  const days = a?.followup_days ?? 4;
  const dirty = !!a && template.trim() !== (a.followup_template ?? "").trim();
  return (
    <>
      <div className="set">
        <div className="main">
          <div className="t">Recruiter emails</div>
          <div className="xs muted">Email the recruiter after you apply</div>
        </div>
        <input
          type="checkbox"
          role="switch"
          aria-label="Recruiter emails"
          checked={a?.mail_enabled ?? false}
          disabled={!a || save.isPending}
          onChange={(e) => save.mutate({ mail_enabled: e.target.checked })}
        />
      </div>
      <Fold title="Follow-up" meta={`After ${days} ${days === 1 ? "day" : "days"} with no reply`}>
      <div className="set">
        <div className="main">
          <div className="t">Follow up after</div>
          <div className="xs muted">{days} {days === 1 ? "day" : "days"}</div>
        </div>
        <div className="btns">
          <button type="button" className="pill" aria-label="Fewer days" disabled={!a || days <= 1 || save.isPending} onClick={() => save.mutate({ followup_days: days - 1 })}>−</button>
          <button type="button" className="pill" aria-label="More days" disabled={!a || days >= 14 || save.isPending} onClick={() => save.mutate({ followup_days: days + 1 })}>+</button>
        </div>
      </div>
      <form
        className="owner-form"
        onSubmit={(e) => {
          e.preventDefault();
          if (dirty) save.mutate({ followup_template: template.trim() });
        }}
      >
        <label className="xs muted" htmlFor="followup-template">Follow-up email</label>
        <textarea id="followup-template" rows={5} maxLength={4000} disabled={!a} value={template} onChange={(e) => setTemplate(e.target.value)} />
        <div className="btns">
          <button type="submit" className="btn sec" disabled={!dirty || save.isPending}>Save follow-up</button>
        </div>
      </form>
      </Fold>
    </>
  );
}

function EmailAndAi({ conns }: { conns: UseQueryResult<Connections> }) {
  return (
    <HubCard title="Email & AI" id="connections">
      {conns.isError && (
        <>
          <div className="set rail-failed">
            <div className="main">
              <div className="t">Gmail</div>
              <div className="xs muted">Couldn't check Gmail</div>
            </div>
          </div>
          <ConnectGmail />
        </>
      )}
      {conns.data && (
        <>
          <div className={`set ${conns.data.gmail.connected ? "rail-sent" : "rail-needs"}`}>
            <div className="main">
              <div className="t">Gmail</div>
              <div className="xs muted">
                {conns.data.gmail.connected ? "Connected · sends your recruiter emails, reads replies" : "Sends recruiter emails and reads replies and verification codes"}
              </div>
            </div>
          </div>
          {conns.data.google === false ? <GmailAppPassword connected={conns.data.gmail.connected} /> : !conns.data.gmail.connected && <ConnectGmail />}
          {conns.data.google !== false && conns.data.gmail.connected && !conns.data.gmail.can_send && (
            <div className="set">
              <div className="main">
                <div className="xs muted">Read only — reconnect to send</div>
              </div>
              <a className="pill acc" href="/auth/gmail/connect">Reconnect</a>
            </div>
          )}
          {conns.data.gmail.connected && <MailSettings />}
          {conns.data.ai && <AiSection key={`${conns.data.ai.provider}|${conns.data.ai.model}|${conns.data.ai.connected}`} ai={conns.data.ai} />}
        </>
      )}
    </HubCard>
  );
}

/** One link row inside a card: label, hint and a chevron. */
function SettingsLink({ to, title, meta, hash }: { to: string; title: string; meta: string; hash?: boolean }) {
  const body = (
    <>
      <div className="main">
        <div className="t">{title}</div>
        <div className="xs muted">{meta}</div>
      </div>
      <span className="chev" aria-hidden="true">›</span>
    </>
  );
  return hash ? <a href={to} className="row set">{body}</a> : <Link to={to} className="row set">{body}</Link>;
}

function OwnerName() {
  const qc = useQueryClient();
  const { show } = useToast();
  const app = useQuery({ queryKey: ["app-settings"], queryFn: () => apiGet<AppSettings>("/api/settings/app") });
  const [name, setName] = useState("");
  useEffect(() => {
    if (app.data) setName(app.data.owner_name ?? "");
  }, [app.data]);
  const save = useMutation({
    // The endpoint takes the whole app settings body; the other two fields go back as they are.
    mutationFn: () =>
      apiSend<AppSettings>("PUT", "/api/settings/app", {
        daily_mail_cap: app.data?.daily_mail_cap ?? 0,
        tailor_enabled: app.data?.tailor_enabled ?? false,
        owner_name: name.trim(),
      }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["app-settings"] });
      void qc.invalidateQueries({ queryKey: ["home"] });
      show({ text: "Name saved" });
    },
    onError: (e) => show({ text: e instanceof Error ? e.message : "Request failed" }),
  });
  const dirty = !!app.data && name.trim() !== (app.data.owner_name ?? "");
  return (
    <Fold title="Your name" meta={app.data?.owner_name || "Shown in the greeting and your emails"}>
    <form
      className="owner-form"
      onSubmit={(e) => {
        e.preventDefault();
        if (dirty) save.mutate();
      }}
    >
      <label className="sr-only" htmlFor="owner-name">Owner name</label>
      <div className="btns">
        <input id="owner-name" maxLength={80} autoComplete="off" placeholder="Shown in the greeting" disabled={!app.data} value={name} onChange={(e) => setName(e.target.value)} />
        <button type="submit" className="btn sec" disabled={!dirty || save.isPending}>Save name</button>
      </div>
    </form>
    </Fold>
  );
}

function AppCard() {
  const me = useQuery({ queryKey: ["me"], queryFn: () => apiGet<{ email: string }>("/api/me") });
  return (
    <HubCard title="App" foot={<p className="xs muted about">Signed in as {me.data?.email ?? "…"} · JobiFy v{__APP_VERSION__}</p>}>
      <OwnerName />
      <div className="set">
        <div className="main">
          <div className="t">Theme</div>
        </div>
        <ThemeControl />
      </div>
      <NotificationSettings />
      <Backups />
      <AppUpdates />
      <PinSettings />
      <SettingsLink to="/help" title="Help & questions" meta="How things work, and ask a question" />
    </HubCard>
  );
}

/** Profile tab: search profiles, resume, answers, portals and pacing, Workday companies, connections. */
export default function ProfileHub() {
  const home = useQuery({ queryKey: ["home"], queryFn: () => apiGet<Home>("/api/home") });
  const conns = useQuery({ queryKey: ["connections"], queryFn: () => apiGet<Connections>("/api/connections") });
  return (
    <div className="screen profile">
      <h2>Profile</h2>
      <HubCard title="Job search">
        <SearchProfiles />
        <Resume />
        <SettingsLink to="/profile/answers" title="Answer bank" meta="Saved answers for application questions" />
        <SettingsLink to="/profile/history" title="My work and education" meta="Corrects what Workday reads from your resume" />
      </HubCard>
      <JobSites home={home.data} conns={conns.data} />
      <EmailAndAi conns={conns} />
      <AppCard />
    </div>
  );
}
