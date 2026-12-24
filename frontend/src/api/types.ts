// Mirrors backend/jobapp/api/schemas.py. Field names are identical.
export type WorkMode = "remote" | "hybrid" | "office";
export type JobType = "full_time" | "contract";

export type ChipKind =
  | "queued"
  | "applying"
  | "applied"
  | "mail_sent"
  | "followed_up"
  | "viewed"
  | "replied"
  | "replied_probable"
  | "interview"
  | "rejected"
  | "offer"
  | "failed"
  | "takeover"
  | "takeover_queued";

export interface ProfileInput {
  name: string;
  keywords: string[];
  block_words: string[];
  locations: string[];
  work_modes: WorkMode[];
  job_types: JobType[];
  company_types: string[];
  skip_companies: string[];
  exp_min: number | null;
  exp_max: number | null;
  posted_within_days: number;
  min_score: number;
  min_ctc_lpa: number | null;
  auto_apply: boolean;
  portal_auto_apply: Record<string, boolean | null>;
  email_template: string;
}

export interface Profile extends ProfileInput {
  id: number;
  /** On save: Review jobs queued because auto-apply was just switched on for their site. */
  queued_from_review?: number;
}

export interface PortalSettings {
  portal: string;
  scan_min_minutes: number;
  scan_max_minutes: number;
  gap_min_seconds: number;
  gap_max_seconds: number;
  daily_apply_cap: number;
  active_start: string;
  active_end: string;
}

export interface AppSettings {
  daily_mail_cap: number;
  tailor_enabled: boolean;
  paused: boolean;
  owner_name?: string;
  // Recruiter mail; optional so an older backend still renders.
  mail_enabled?: boolean;
  followup_days?: number;
  followup_template?: string;
}

export interface Mail {
  id: number;
  application_id: number;
  company: string;
  role: string;
  to_addr: string;
  state: "pending" | "sent" | "replied" | "failed" | "skipped";
  sent_at: string | null;
  followup_due_at: string | null;
  followup_sent_at: string | null;
  followup_state: "none" | "due" | "sent" | "cancelled";
  replied_at: string | null;
  reply_snippet: string | null;
  error: string;
  gmail_url: string | null;
}

export type MailBucket = "waiting" | "followed_up" | "replied" | "problem";

export interface MailList {
  items: Mail[];
  counts: Record<MailBucket | "queued", number>;
}

export interface Job {
  portal: string;
  title: string;
  company: string;
  url: string;
  location_text: string;
  work_mode: string | null;
  job_type: string | null;
  salary_text: string;
  posted_at: string | null;
  emails: string[];
  external_url: string | null;
  external_kind: string | null;
  skills: string[];
}

export interface PendingQuestion {
  text: string;
  kind: string; // text | number | choice | multi | date (options[0]: "date" | "month" | "year")
  options: string[];
}

export interface Invite {
  kind: "direct" | "form" | "mail";
  source: string | null;
  form_url: string | null;
  message: string;
  reply_to: string | null;
}

export interface CompanyBrief {
  key: string;
  rating: number | null;
  rating_count: number | null;
  tags: string[];
}

export interface CompanyInfo extends CompanyBrief {
  name: string;
  rating_url: string | null;
  auto_tags: string[];
  user_tags: string[];
  removed_tags: string[];
  applications: ApplicationCard[];
}

/** Where a queued or applying job stands in its site's apply queue (Tracker only). */
export interface QueueLine {
  state: "applying" | "next" | "hold" | "retry";
  site: string;
  note?: string;
  at?: string | null;
  position?: number | null;
}

export interface ApplicationCard {
  id: number;
  status: string;
  score: number;
  matched_keywords: string[];
  profile_name: string | null;
  chips: string[];
  updated_at: string;
  job: Job;
  pending_questions: PendingQuestion[];
  last_error: string;
  has_screenshot: boolean;
  portal_label: string;
  found_via: string;
  found_label: string;
  invite?: Invite | null;
  /** The same job already acted on from another site (held in Review, never auto-applied). */
  duplicate_of?: { title: string; site: string; status: string } | null;
  // When the job was applied to, and the newest event. Optional so an older backend still renders.
  applied_at?: string | null;
  last_event?: ApplicationEvent | null;
  // Eligible for Take over (the backend decides); a missing value means no.
  can_takeover?: boolean;
  // The employer's rating and tags; optional so an older backend still renders.
  company?: CompanyBrief | null;
  // Percent of the job's skills the resume names, and up to six it doesn't (Review only; no AI).
  fit?: number | null;
  missing_skills?: string[];
  /** What applying still asks of the owner (backend effort.py). */
  effort?: "app" | "form" | "account" | "hand";
  linkedin_unchecked?: boolean;
  // Tracker: applying now, next in line, on hold (and why) or waiting to retry. Missing on older backends.
  queue?: QueueLine | null;
  saved_at?: string | null; // saved to apply to later on the company site (Review › Saved)
  // Interview date (UTC ISO) and note; set while the status is interview. Optional for an older backend.
  interview_at?: string | null;
  interview_note?: string | null;
  mail?: Mail | null;
}

export interface ApplicationEvent {
  kind: string;
  source: string;
  detail: string;
  at: string;
}

/** A recruiter's message from a job site's own inbox (Instahyre's): `GET /api/messages`, and on job details. */
export interface PortalMessage {
  id: number;
  portal: string;
  application_id: number | null;
  company: string;
  job_title: string;
  sender: string;
  subject: string;
  text: string;
  links: { text: string; url: string }[];
  url: string; // the conversation on the site
  state: "new" | "done";
  sent_at: string | null;
}

export interface ApplicationDetail extends ApplicationCard {
  events: ApplicationEvent[];
  messages?: PortalMessage[]; // optional so an older backend still renders
  // The job's full description (detail only). Optional so an older backend still renders.
  description?: string;
}

export interface Review {
  ready: ApplicationCard[];
  needs_answer: ApplicationCard[];
  // Server default; optional so an older backend still renders.
  skipped?: ApplicationCard[];
  saved?: ApplicationCard[]; // saved for later, not applied yet
}

export interface Tracker {
  items: ApplicationCard[];
  counts: { all: number; replied: number; interview: number; failed: number };
}

export interface PortalHealth {
  portal: string;
  health: string;
  last_error: string;
  next_scan_at: string | null;
  last_scan_at: string | null;
  applied_today: number;
  applied_by_owner?: number; // marked as applied by the owner today; not in applied_today or the cap
  daily_apply_cap: number;
  scanning: boolean;
  applying: boolean;
  queued: number;
  queue_wait: string | null;
  last_new: number;
  paused?: boolean; // this source alone is paused (the global pause is worker.paused)
  next_apply_at?: string | null; // earliest next apply (after the gap) while jobs are queued
  ready_to_queue?: number; // Review jobs this portal can apply itself: what Queue all queues
  funnel?: Funnel | null; // today's scans
  stuck?: string | null; // "found plenty, matched nothing" warning
}

export interface Funnel {
  seen: number;
  duplicate: number;
  filtered: number;
  new: number;
  filtered_by: Record<string, number>;
}

export type PipelineStatus = "applied" | "interview" | "offer" | "rejected";

export interface HomeMetrics {
  total_applied: number | null;
  matches_7d: number | null;
  replies_7d: number | null;
  interviews: number | null;
  applied_7d: number | null;
  interviews_7d: number | null;
  prev: { matches_7d: number; replies_7d: number; applied_7d: number; interviews_7d: number };
}

export interface ActivityItem {
  id: string;
  at: string;
  kind: string;
  text: string;
  app_id?: number | null;
  portal?: string | null;
}

export interface Home {
  takeover?: { id: number; title: string; company: string } | null; // open now; it may be waiting in the Chrome window
  owner_name?: string;
  // new_matches, pipeline and replies_7d have server defaults; optional so an older backend still renders.
  today: {
    applied: number; mails_sent: number; needs_review: number; replies: number; new_matches?: number;
    // Counts from the scan log; null before the first scan was logged.
    scanned?: number | null; matched?: number | null;
  };
  metrics?: HomeMetrics;
  series?: Record<"applied" | "matches" | "replies" | "interviews", number[]>; // 14 daily counts, oldest first
  last_synced_at?: string | null;
  worker: { paused: boolean; portals: PortalHealth[] };
  needs_you: ApplicationCard[];
  needs_counts?: Partial<Record<"failed" | "needs_answer", number>>; // all of them, not only the cards shown
  pipeline?: Record<PipelineStatus, number>;
  replies_7d?: number;
  upcoming?: UpcomingInterview[];
}

export interface UpcomingInterview {
  app_id: number;
  company: string;
  title: string;
  interview_at: string;
  note: string | null;
}

export type AnswerKind = "text" | "number" | "yes_no" | "choice" | "date" | "month" | "year";

export interface AnswerInput {
  label: string;
  answer: string;
  aliases: string[];
  kind: AnswerKind;
  sensitive: boolean;
}

export interface AnswerEntry extends AnswerInput {
  id: number;
  usage_count: number;
  updated_at: string;
}

/** `GET /api/inbox/signals`: an email the local model read as news about an application. */
export interface InboxSignal {
  id: number;
  application_id: number | null; // null for a recruiter's outreach (no application yet)
  company: string;
  title: string;
  status: string | null;
  kind: "interview" | "shortlisted" | "assessment" | "rejection" | "offer" | "outreach";
  subject: string;
  evidence: string;
  mark_as: "interview" | "rejected" | "offer" | null;
  sender?: string; // outreach: who wrote
  received_at: string | null;
}

/** `GET /api/answers/similar`: two entries that look like the same question. */
export interface SimilarPair {
  a: AnswerEntry;
  b: AnswerEntry;
  how: "wording" | "meaning";
  score: number;
}

/** `POST /api/answers/suggest`: a saved answer that probably fits a new question ({} when none). */
export interface AnswerSuggestion {
  entry_id?: number;
  label?: string;
  value?: string | string[];
  how?: "wording" | "meaning" | "ai";
  topic?: { key: string; label: string }; // a common question the owner can answer once for every wording
}

/** A common question (Answer bank): answered in any wording once confirmed; "" = asked each time. */
export interface CommonAnswer { topic: string; label: string; answer: "" | "Yes" | "No" }

export interface GreenhouseCompany {
  id: number;
  name: string;
  token: string;
  api_host: string;
  source: string;
  enabled: boolean;
  last_scan_at: string | null;
  next_scan_at: string | null;
  fail_streak: number;
  last_error: string;
  created_at: string;
}

export interface WorkdayCompany {
  id: number;
  name: string;
  careers_url: string;
  host: string;
  tenant: string;
  site: string;
  source: "owner" | "naukri";
  enabled: boolean;
  last_scan_at: string | null;
  next_scan_at: string | null;
  fail_streak: number;
  last_error: string | null;
  created_at: string;
  account?: "none" | "set" | "ok" | "saved" | "unconfirmed" | "refused";
  waiting?: number;
  sign_in_url?: string;
}

export interface ApifySource {
  portal: string;
  label: string;
  used_usd: number;
  sub_budget_usd: number;
  health: string;
  last_error: string;
  last_scan_at: string | null;
  next_scan_at: string | null;
}

export interface ApifyConnection {
  connected: boolean;
  cap_usd: number;
  used_usd: number;
  sources: ApifySource[];
}

export interface Connections {
  apify?: ApifyConnection; // absent from an older backend
  ai?: { provider: "openai" | "gemini" | "xai" | null; model: string | null; connected: boolean; local?: { use: boolean; model: string | null } }; // absent from an older backend
  google: boolean;
  gmail: { connected: boolean; can_send?: boolean };
  workday_tenants: { tenant: string; has_password: boolean }[];
}

/** The owner's jobs and schools (Profile › My work and education). Dates: YYYY-MM for jobs, YYYY for schools. */
export interface WorkItem {
  title: string; company: string; location: string; start: string; end: string; current: boolean; description: string;
}
export interface EducationItem {
  school: string; degree: string; field: string; start: string; end: string; grade: string;
}
export interface WorkHistory { work: WorkItem[]; education: EducationItem[] }
