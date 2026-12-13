import type { AnswerEntry, AppSettings, ApplicationCard, ApplicationDetail, Home, PortalSettings, ProfileInput, Tracker } from "../api/types";

export const NAUKRI_PORTAL = {
  portal: "naukri",
  health: "ok",
  last_error: "",
  next_scan_at: new Date(Date.now() + 7 * 60000).toISOString(), // relative: a fixed time would turn "overdue"
  last_scan_at: "2026-12-04T09:40:00Z",
  applied_today: 12,
  daily_apply_cap: 25,
  scanning: false,
  applying: false,
  queued: 0,
  queue_wait: null,
  last_new: 0,
};

export const CARD_92: ApplicationCard = {
  id: 1,
  status: "ready",
  score: 92,
  matched_keywords: ["python", "fastapi"],
  profile_name: "Backend",
  chips: [],
  updated_at: "2026-12-04T09:00:00Z",
  pending_questions: [],
  last_error: "",
  has_screenshot: false,
  portal_label: "Naukri",
  found_via: "search",
  found_label: "Search",
  job: {
    portal: "naukri",
    title: "Senior Python Engineer",
    company: "Zeta",
    url: "https://www.naukri.com/job-listings-1",
    location_text: "Bengaluru",
    work_mode: "hybrid",
    job_type: "full_time",
    salary_text: "₹30-40 LPA",
    posted_at: "2026-12-03T09:00:00Z",
    emails: [],
    external_url: null,
    external_kind: null,
    skills: ["Python", "FastAPI", "PostgreSQL"],
  },
};

export const CARD_60: ApplicationCard = {
  ...CARD_92,
  id: 2,
  score: 60,
  matched_keywords: ["python"],
  job: {
    ...CARD_92.job,
    title: "Data Engineer",
    company: "Kite Labs",
    url: "https://www.naukri.com/job-listings-2",
    external_url: "https://kite.example/careers/2",
    external_kind: "other",
    skills: ["Python", "Spark"],
  },
};

export const LIST: ApplicationCard[] = [CARD_92, CARD_60];

export const DETAIL_APPLIED: ApplicationDetail = {
  ...CARD_92,
  id: 7,
  status: "applied",
  chips: ["applied"],
  events: [{ kind: "applied", source: "naukri", detail: "Applied via Naukri", at: "2026-12-04T09:30:00Z" }],
};

export const HOME_FIXTURE: Home = {
  today: { applied: 12, mails_sent: 5, needs_review: 3, replies: 2 },
  worker: { paused: false, portals: [NAUKRI_PORTAL] },
  needs_you: [CARD_92],
};

export const NEW_PROFILE: ProfileInput = {
  name: "Backend",
  keywords: ["python", "fastapi"],
  block_words: [],
  locations: ["Bengaluru"],
  work_modes: ["hybrid"],
  job_types: ["full_time"],
  company_types: [],
  skip_companies: [],
  exp_min: null,
  exp_max: null,
  posted_within_days: 3,
  min_score: 40,
  min_ctc_lpa: null,
  auto_apply: false,
  portal_auto_apply: { workday: false },
  email_template: "",
};

export const PS_DEFAULT: PortalSettings = {
  portal: "naukri",
  scan_min_minutes: 15,
  scan_max_minutes: 25,
  gap_min_seconds: 45,
  gap_max_seconds: 180,
  daily_apply_cap: 25,
  active_start: "09:00",
  active_end: "21:00",
};

export const APP_DEFAULT: AppSettings = { daily_mail_cap: 15, tailor_enabled: false, paused: false };

export const TRACKER_LIST: Tracker = {
  items: [
    {
      ...CARD_92,
      id: 7,
      status: "applied",
      chips: ["applied", "mail_sent"],
      applied_at: "2026-12-04T09:30:00Z",
      last_event: { kind: "mail_sent", source: "mailer", detail: "", at: "2026-12-04T10:00:00Z" },
    },
    { ...CARD_60, id: 8, status: "interview", chips: ["interview"] },
  ],
  counts: { all: 2, replied: 0, interview: 1, failed: 0 },
};

export const CARD_NEEDS_ANSWER: ApplicationCard = {
  ...CARD_92,
  id: 3,
  status: "needs_answer",
  pending_questions: [
    { text: "Notice period?", kind: "choice", options: ["Immediate", "30 days", "60 days"] },
    { text: "Expected CTC (LPA)", kind: "number", options: [] },
  ],
};

export const DETAIL_FAILED: ApplicationDetail = {
  ...CARD_92,
  id: 9,
  status: "failed",
  chips: ["failed"],
  last_error: "Apply button not found",
  has_screenshot: true,
  events: [],
};

export const ANSWERS: AnswerEntry[] = [
  { id: 1, label: "Notice period", answer: "30 days", aliases: ["notice", "joining time"], kind: "text", sensitive: false, usage_count: 4, updated_at: "2026-12-04T09:00:00Z" },
  { id: 2, label: "Current CTC (LPA)", answer: "28", aliases: ["current salary"], kind: "number", sensitive: true, usage_count: 0, updated_at: "2026-12-04T09:00:00Z" },
  { id: 3, label: "Willing to relocate?", answer: "", aliases: [], kind: "yes_no", sensitive: false, usage_count: 1, updated_at: "2026-12-04T09:00:00Z" },
];

export const WORKDAY_CO: import("../api/types").WorkdayCompany = {
  id: 1,
  name: "Deutsche Bank",
  careers_url: "https://db.wd3.myworkdayjobs.com/DBWebsite",
  host: "db.wd3.myworkdayjobs.com",
  tenant: "db",
  site: "DBWebsite",
  source: "owner",
  enabled: true,
  last_scan_at: null,
  next_scan_at: null,
  fail_streak: 0,
  last_error: null,
  created_at: "2026-12-04T09:00:00Z",
};

export const GREENHOUSE_CO: import("../api/types").GreenhouseCompany = {
  id: 1,
  name: "Capco",
  token: "capco",
  api_host: "boards-api.greenhouse.io",
  source: "owner",
  enabled: true,
  last_scan_at: null,
  next_scan_at: null,
  fail_streak: 0,
  last_error: "",
  created_at: "2026-12-13T09:00:00Z",
};
