import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { SegBox } from "../components/Segmented";
import { Skeleton } from "../components/Skeleton";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { apiGet, apiSend } from "../api/client";
import type { JobType, Profile, ProfileInput, WorkMode } from "../api/types";
import { TagInput } from "../components/TagInput";
import { useToast } from "../components/Toast";

const BLANK: ProfileInput = {
  name: "",
  keywords: [],
  block_words: [],
  locations: [],
  work_modes: [],
  job_types: [],
  company_types: [],
  skip_companies: [],
  exp_min: null,
  exp_max: null,
  posted_within_days: 3,
  min_score: 40,
  min_ctc_lpa: null,
  auto_apply: false,
  portal_auto_apply: { workday: false, greenhouse: false, instahyre: false },
  email_template: "",
};

const MODES: [WorkMode, string][] = [["remote", "Remote"], ["hybrid", "Hybrid"], ["office", "Office"]];
const TYPES: [JobType, string][] = [["full_time", "Full-time"], ["contract", "Contract"]];
const PORTALS: [string, string][] = [["naukri", "Naukri"], ["workday", "Workday"], ["greenhouse", "Greenhouse"], ["instahyre", "Instahyre"]];
const OVERRIDES: [string, boolean | null][] = [["Follow", null], ["Auto", true], ["Review", false]];

function Pills<T extends string>({ label, options, value, onChange }: {
  label: string; options: [T, string][]; value: T[]; onChange: (v: T[]) => void;
}) {
  return (
    <div className="field">
      <span className="k">{label}</span>
      <div className="pills" role="group" aria-label={label}>
        {options.map(([v, text]) => (
          <button
            key={v}
            type="button"
            aria-pressed={value.includes(v)}
            onClick={() => onChange(value.includes(v) ? value.filter((x) => x !== v) : [...value, v])}
          >
            {text}
          </button>
        ))}
      </div>
    </div>
  );
}

const COMPANY_TYPES = ["Foreign MNC", "Indian MNC", "Corporate", "Startup", "Others"];

// The backend matches company types lowercase; stored values are compared case-insensitively.
function CompanyTypePills({ value, onChange }: { value: string[]; onChange: (v: string[]) => void }) {
  const has = (t: string) => value.some((x) => x.toLowerCase() === t.toLowerCase());
  const toggle = (t: string) =>
    onChange(has(t) ? value.filter((x) => x.toLowerCase() !== t.toLowerCase()) : [...value, t.toLowerCase()]);
  return (
    <div className="field">
      <span className="k">Company types</span>
      <div className="pills" role="group" aria-label="Company types">
        {COMPANY_TYPES.map((t) => (
          <button key={t} type="button" aria-pressed={has(t)} onClick={() => toggle(t)}>{t}</button>
        ))}
      </div>
      <div className="xs muted">None selected means all.</div>
    </div>
  );
}

const toInt = (s: string): number | null => (s.trim() === "" ? null : Number(s));
// Whole, non-negative numbers only (years, LPA); anything else is sent as "not set".
const wholeOrNull = (n: number | null): number | null =>
  n === null || !Number.isFinite(n) ? null : Math.max(0, Math.round(n));
const cleaned = (f: ProfileInput): ProfileInput => ({
  ...f,
  exp_min: wholeOrNull(f.exp_min),
  exp_max: wholeOrNull(f.exp_max),
  min_ctc_lpa: wholeOrNull(f.min_ctc_lpa),
});

function ProfileForm({ id, initial }: { id?: string; initial: ProfileInput }) {
  const [f, setF] = useState<ProfileInput>(initial);
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const qc = useQueryClient();
  const nav = useNavigate();
  const toast = useToast();
  const set = <K extends keyof ProfileInput>(k: K, v: ProfileInput[K]) => setF((p) => ({ ...p, [k]: v }));
  const setOverride = (portal: string, v: boolean | null) =>
    setF((p) => {
      const next = { ...p.portal_auto_apply };
      if (v === null) delete next[portal];
      else next[portal] = v;
      return { ...p, portal_auto_apply: next };
    });

  const save = useMutation({
    mutationFn: () =>
      id ? apiSend<Profile>("PUT", `/api/profiles/${id}`, cleaned(f)) : apiSend<Profile>("POST", "/api/profiles", cleaned(f)),
    onSuccess: (saved) => {
      qc.setQueryData(["profiles", String(saved.id)], saved);
      qc.invalidateQueries({ queryKey: ["profiles"], exact: true });
      const n = saved.queued_from_review ?? 0;
      toast(n ? `Saved · ${n} waiting job${n === 1 ? "" : "s"} from Review queued to apply` : "Saved");
      if (n) qc.invalidateQueries({ queryKey: ["home"] });
      nav("/profile");
    },
    onError: (e) => setError(e instanceof Error ? e.message : "Save failed"),
  });
  const del = useMutation({
    mutationFn: () => apiSend<void>("DELETE", `/api/profiles/${id}`),
    onSuccess: () => {
      qc.removeQueries({ queryKey: ["profiles", id] });
      qc.invalidateQueries({ queryKey: ["profiles"], exact: true });
      nav("/profile");
    },
    onError: (e) => {
      setConfirming(false);
      setError(e instanceof Error ? e.message : "Delete failed");
    },
  });

  return (
    <div className="screen profile">
      <Link to="/profile" className="back">‹ Back to Profile</Link>
      <h2>{id ? "Edit profile" : "New profile"}</h2>
      <h3>Search</h3>
      <div className="card">
        <label className="field">
          <span className="k">Name</span>
          <input value={f.name} onChange={(e) => set("name", e.target.value)} />
        </label>
        <TagInput label="Keywords" value={f.keywords} onChange={(v) => set("keywords", v)} />
        <TagInput label="Block words" value={f.block_words} onChange={(v) => set("block_words", v)} />
        <TagInput label="Locations" value={f.locations} onChange={(v) => set("locations", v)} />
        <TagInput label="Skip companies" value={f.skip_companies} onChange={(v) => set("skip_companies", v)} />
      </div>
      <h3>Filters</h3>
      <div className="card">
        <Pills label="Work mode" options={MODES} value={f.work_modes} onChange={(v) => set("work_modes", v)} />
        <Pills label="Job type" options={TYPES} value={f.job_types} onChange={(v) => set("job_types", v)} />
        <CompanyTypePills value={f.company_types} onChange={(v) => set("company_types", v)} />
        <div className="row2">
          <label className="field">
            <span className="k">Experience min (yrs)</span>
            <input type="number" min={0} step={1} value={f.exp_min ?? ""} onChange={(e) => set("exp_min", toInt(e.target.value))} />
          </label>
          <label className="field">
            <span className="k">Experience max (yrs)</span>
            <input type="number" min={0} step={1} value={f.exp_max ?? ""} onChange={(e) => set("exp_max", toInt(e.target.value))} />
          </label>
        </div>
        <label className="field">
          <span className="k">Posted within (days)</span>
          <input
            type="number"
            min={1}
            max={30}
            value={f.posted_within_days}
            onChange={(e) => set("posted_within_days", Number(e.target.value))}
          />
        </label>
        <label className="field">
          <span className="k">Minimum CTC (LPA)</span>
          <input type="number" min={0} step={1} value={f.min_ctc_lpa ?? ""} onChange={(e) => set("min_ctc_lpa", toInt(e.target.value))} />
        </label>
        <div className="xs muted note">Jobs showing a lower salary are skipped. 'Not disclosed' always passes.</div>
        <label className="field">
          <span className="k">Minimum score: {f.min_score}</span>
          <input
            type="range"
            min={0}
            max={100}
            value={f.min_score}
            aria-label="Minimum score"
            onChange={(e) => set("min_score", Number(e.target.value))}
          />
        </label>
      </div>
      <h3>Auto-apply</h3>
      <div className="card">
        <div className="set">
          <div className="main">
            <div className="t">Auto-apply</div>
            <div className="xs muted">Apply without review when all answers exist</div>
          </div>
          <input type="checkbox" role="switch" aria-label="Auto-apply" checked={f.auto_apply} onChange={(e) => set("auto_apply", e.target.checked)} />
        </div>
        {PORTALS.map(([portal, name]) => {
          // Greenhouse and Instahyre never follow the overall switch (backend OFF_UNTIL_SET): unset means Review.
          const own = portal === "greenhouse" || portal === "instahyre";
          const cur = f.portal_auto_apply[portal] ?? (own ? false : null);
          return (
            <div className="set" key={portal}>
              <div className="main"><div className="t">{name}</div></div>
              <SegBox label={`${name} auto-apply`}>
                {OVERRIDES.filter(([, v]) => !own || v !== null).map(([text, v]) => (
                  <button key={text} type="button" className={cur === v ? "on" : ""} aria-pressed={cur === v} onClick={() => setOverride(portal, v)}>
                    {text}
                  </button>
                ))}
              </SegBox>
            </div>
          );
        })}
      </div>
      <h3>Mail</h3>
      <div className="card">
        <label className="field">
          <span className="k">Email template</span>
          <textarea rows={5} value={f.email_template} onChange={(e) => set("email_template", e.target.value)} />
        </label>
        <div className="xs muted">{"{role} {company} {matched_skills} {name}"}</div>
      </div>
      {error && <div className="err" role="alert">{error}</div>}
      <div className="btns">
        {id && !confirming && <button type="button" className="btn bad" onClick={() => setConfirming(true)}>Delete</button>}
        <button type="button" className="btn pri" disabled={save.isPending} onClick={() => { setError(null); save.mutate(); }}>
          Save
        </button>
      </div>
      {confirming && (
        <div className="card sheet" role="dialog" aria-label="Confirm delete">
          <div>Delete this profile?</div>
          <div className="btns">
            <button type="button" className="btn" onClick={() => setConfirming(false)}>Cancel</button>
            <button type="button" className="btn bad" disabled={del.isPending} onClick={() => del.mutate()}>Delete</button>
          </div>
        </div>
      )}
    </div>
  );
}

export default function ProfileEdit() {
  const { id } = useParams();
  const { data, isError, error } = useQuery({
    queryKey: ["profiles", id],
    queryFn: () => apiGet<Profile>(`/api/profiles/${id}`),
    enabled: !!id,
  });
  if (!id) return <ProfileForm initial={BLANK} />;
  if (isError)
    return (
      <div className="screen">
        <Link to="/profile" className="back">‹ Back to Profile</Link>
        <p className="muted">{error instanceof Error ? error.message : "Failed to load"}</p>
      </div>
    );
  if (!data) return <div className="screen"><Skeleton block lines={4} /></div>;
  const { id: _id, ...initial } = data;
  return <ProfileForm key={id} id={id} initial={initial} />;
}
