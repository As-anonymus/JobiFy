import { useMutation, useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import { Skeleton } from "../components/Skeleton";
import { useEffect, useId, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { apiGet, apiSend } from "../api/client";
import { LINKEDIN_LOGIN_MESSAGE, SOURCE_LABELS, chipLabel, isApplyPortal } from "../api/format";
import { AI_PROVIDERS, type AiConnection, type AiProvider } from "../api/resume";
import type { ApifyConnection, AppSettings, Connections, Home, PortalHealth, PortalSettings, Profile } from "../api/types";
import { NotificationSettings } from "../components/NotificationSettings";
import { ThemeControl } from "../components/ThemeControl";
import { useToast } from "../components/ToastHost";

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

function HubCard({ title, id: anchor, children }: { title: string; id?: string; children: ReactNode }) {
  const id = useId();
  return (
    <section className="card hub" id={anchor} aria-labelledby={id}>
      <h3 id={id} className="card-title">{title}</h3>
      {children}
    </section>
  );
}

/** A card that is one link to an editor: the whole card is the tap target. */
function LinkCard({ title, to, meta }: { title: string; to: string; meta: string }) {
  const id = useId();
  return (
    <section className="card hub" aria-labelledby={id}>
      <Link to={to} className="hub-link">
        <div className="main">
          <h3 id={id} className="card-title">{title}</h3>
          <div className="xs muted">{meta}</div>
        </div>
        <span className="chev" aria-hidden="true">›</span>
      </Link>
    </section>
  );
}

function SearchProfiles() {
  const { data, isError, error } = useQuery({ queryKey: ["profiles"], queryFn: () => apiGet<Profile[]>("/api/profiles") });
  return (
    <HubCard title="Search profiles">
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
      <div className="btns">
        <Link to="/profile/search/new" className="btn sec">+ New profile</Link>
      </div>
    </HubCard>
  );
}

function Resume() {
  // Until the backend serves /api/resume (or when it 404s or the network fails) the card shows a dash.
  const resume = useQuery({ queryKey: ["resume"], queryFn: () => apiGet<ResumeInfo>("/api/resume"), retry: false });
  const r = resume.data;
  return (
    <HubCard title="Resume">
      <div className="set">
        <div className="main">
          <div className="t">{r ? r.name : resume.isPending ? "…" : "—"}</div>
          {r && <div className="xs muted">{fileSize(r.size_bytes)} · Updated {shortDate(r.modified_at)}</div>}
        </div>
      </div>
      <SettingsLink to="/profile/resume" title="Versions & prompt" meta="Tailored resumes and the default prompt" />
    </HubCard>
  );
}

function portalStatus(p: PortalHealth): string {
  if (p.health === "ok") return p.portal === "naukri" ? "Logged in on the Mac" : "Online";
  if (p.portal === "linkedin" && p.health === "needs_login") return LINKEDIN_LOGIN_MESSAGE;
  return `Needs attention: ${p.health}${p.last_error ? ` — ${p.last_error}` : ""}`;
}

function Portals({ home }: { home: Home | undefined }) {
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
    <HubCard title="Portals & pacing">
      {!home && <p className="xs muted">…</p>}
      {portals.map((p, i) => {
        const healthy = p.health === "ok";
        const ps = settings[i]?.data;
        const hours = ps ? `Active ${ps.active_start}–${ps.active_end} · ` : "";
        return (
          <div key={p.portal}>
            <div className="set">
              <div className="main">
                <div className="t">{SOURCE_LABELS[p.portal] ?? chipLabel(p.portal)}</div>
                <div className="xs muted">{portalStatus(p)}</div>
                <div className="xs muted">{hours}{p.applied_today} / {p.daily_apply_cap} today</div>
              </div>
              <span className={`chip ${healthy ? "c-ok" : "c-bad"}`} aria-hidden="true">●</span>
            </div>
            {(p.portal === "naukri" || p.portal === "linkedin") && !healthy && (
              <div className="btns">
                <button type="button" className="btn pri" disabled={loginOk.isPending} onClick={() => loginOk.mutate(p.portal)}>
                  I've logged in again
                </button>
              </div>
            )}
          </div>
        );
      })}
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
    <>
      <div className="set">
        <div className="main">
          <div className="t">Apify</div>
          <div className="xs muted">
            {apify.connected ? `${usd(apify.used_usd)} of ${usd(apify.cap_usd)} this month` : "Not connected"}
          </div>
        </div>
        {apify.connected && <span className="chip c-ok" aria-hidden="true">●</span>}
      </div>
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
    </>
  );
}

/** Online (the saved provider) or Local (Ollama on this Mac). Switching keeps the online key and model. */
function AiSection({ ai }: { ai: AiConnection }) {
  const qc = useQueryClient();
  const { show } = useToast();
  const local = ai.local ?? { use: false, model: null };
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
      <div className="set">
        <div className="main">
          <div className="t">AI for emails and replies</div>
          <div className="xs muted">
            {local.use
              ? `Local (this Mac)${local.model ? ` · ${local.model.replace(/^hf\.co\/[^/]+\//, "")}` : " · no model chosen"}`
              : "Online provider below"}
          </div>
        </div>
      </div>
      <div className="btns" role="group" aria-label="AI source">
        <button type="button" className={`btn ${local.use ? "sec" : "pri"}`} aria-pressed={!local.use}
          disabled={save.isPending} onClick={() => local.use && save.mutate({ use: false })}>Online</button>
        <button type="button" className={`btn ${local.use ? "pri" : "sec"}`} aria-pressed={local.use}
          disabled={save.isPending} onClick={() => !local.use && void turnOn()}>Local (this Mac)</button>
      </div>
      <p className="xs muted">
        Local runs on this Mac: free, and your resume never leaves it. It takes a little longer, about 6–12 seconds
        per email instead of 2–4. Your online key stays saved, so you can switch back any time.
      </p>
      {local.use && models.isError && <p className="xs">The local AI (Ollama) isn't running on this Mac.</p>}
      {local.use && models.data && models.data.models.length > 0 && (
        <div className="btns">
          <select aria-label="Local model" value={local.model ?? ""} onChange={(e) => e.target.value && save.mutate({ use: true, model: e.target.value })}>
            {!local.model && <option value="">Choose a model</option>}
            {models.data.models.map((m) => <option key={m} value={m}>{m.replace(/^hf\.co\/[^/]+\//, "")}</option>)}
          </select>
        </div>
      )}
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
    <>
      <div className="set">
        <div className="main">
          <div className="t">AI provider</div>
          <div className="xs muted">
            {ai.connected ? `${label ?? ai.provider}${ai.model ? ` · ${ai.model}` : " · no model chosen"}` : "Not connected. Used to tailor your resume."}
          </div>
        </div>
        {ai.connected && <span className="chip c-ok" aria-hidden="true">●</span>}
      </div>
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
    </>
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
          <div className="xs muted">Email the recruiter after you apply, and follow up if there is no reply.</div>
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
    </>
  );
}

function ConnectionsCard() {
  const me = useQuery({ queryKey: ["me"], queryFn: () => apiGet<{ email: string }>("/api/me") });
  const conns = useQuery({ queryKey: ["connections"], queryFn: () => apiGet<Connections>("/api/connections") });
  return (
    <HubCard title="Connections" id="connections">
      <div className="set">
        <div className="main">
          <div className="t">Google sign-in</div>
          <div className="xs muted">{me.data?.email ?? "…"}</div>
        </div>
      </div>
      {conns.isError && (
        <>
          <div className="set">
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
          <div className="set">
            <div className="main">
              <div className="t">Gmail</div>
              <div className="xs muted">
                {conns.data.gmail.connected ? "Connected" : "Lets the app read Workday verification emails (read-only)."}
              </div>
            </div>
            {conns.data.gmail.connected && <span className="chip c-ok" aria-hidden="true">●</span>}
          </div>
          {!conns.data.gmail.connected && <ConnectGmail />}
          {conns.data.gmail.connected && !conns.data.gmail.can_send && (
            <div className="set">
              <div className="main">
                <div className="xs muted">Read only — reconnect to send</div>
              </div>
              <a className="pill acc" href="/auth/gmail/connect">Reconnect</a>
            </div>
          )}
          {conns.data.gmail.connected && <MailSettings />}
          {conns.data.apify && <ApifyRow key={String(conns.data.apify.cap_usd)} apify={conns.data.apify} />}
          {conns.data.ai && <AiSection key={`${conns.data.ai.provider}|${conns.data.ai.model}|${conns.data.ai.connected}`} ai={conns.data.ai} />}
          <div className="set">
            <div className="main">
              <div className="t">Workday accounts</div>
              {conns.data.workday_tenants.length === 0 && <div className="xs muted">None yet</div>}
              {conns.data.workday_tenants.map((t) => (
                <div className="xs muted" key={t.tenant}>
                  <span>{t.tenant}</span> · <span>{t.has_password ? "account ✓" : "no account yet"}</span>
                </div>
              ))}
            </div>
          </div>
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
    <form
      className="owner-form"
      onSubmit={(e) => {
        e.preventDefault();
        if (dirty) save.mutate();
      }}
    >
      <label className="xs muted" htmlFor="owner-name">Owner name</label>
      <div className="btns">
        <input id="owner-name" maxLength={80} autoComplete="off" placeholder="Shown in the greeting" disabled={!app.data} value={name} onChange={(e) => setName(e.target.value)} />
        <button type="submit" className="btn sec" disabled={!dirty || save.isPending}>Save name</button>
      </div>
    </form>
  );
}

function Settings() {
  return (
    <HubCard title="Settings">
      <div className="set">
        <div className="main">
          <div className="t">Theme</div>
          <ThemeControl />
        </div>
      </div>
      <OwnerName />
      <NotificationSettings />
      <SettingsLink to="/profile/pacing" title="Pacing" meta="Scan timing, caps and active hours" />
      <SettingsLink to="#connections" hash title="Connections" meta="Gmail, Apify and Workday accounts" />
      <SettingsLink to="/profile/workday" title="Workday companies" meta="Career sites the app watches" />
      <SettingsLink to="/profile/greenhouse" title="Greenhouse companies" meta="Job boards the app watches" />
      <SettingsLink to="/help" title="Help & questions" meta="How things work, and ask a question" />
    </HubCard>
  );
}

/** Profile tab: search profiles, resume, answers, portals and pacing, Workday companies, connections. */
export default function ProfileHub() {
  const home = useQuery({ queryKey: ["home"], queryFn: () => apiGet<Home>("/api/home") });
  return (
    <div className="screen">
      <h2>Profile</h2>
      <SearchProfiles />
      <Resume />
      <LinkCard title="Answer bank" to="/profile/answers" meta="Saved answers for application questions" />
      <Portals home={home.data} />
      <Settings />
      <ConnectionsCard />
      <p className="xs muted about">Job App · v{__APP_VERSION__}</p>
    </div>
  );
}
