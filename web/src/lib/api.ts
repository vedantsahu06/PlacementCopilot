import { authFetch } from "@/lib/auth";

export type RoleFamily =
  | "backend"
  | "frontend"
  | "fullstack"
  | "mobile"
  | "data_engineering"
  | "data_science"
  | "ai_ml"
  | "devops_cloud"
  | "cybersecurity"
  | "qa_automation"
  | "embedded_iot"
  | "it_network";

export type Seniority = "junior" | "mid" | "senior";
export type WorkMode = "remote" | "hybrid" | "onsite";
export type FileType = "pdf" | "docx";
export type EmploymentType =
  | "internship"
  | "full_time"
  | "part_time"
  | "contract"
  | "freelance"
  | "training"
  | "other";
export type ProviderCheck = "ok" | "configured" | "not_configured" | "error";

export interface HealthResponse {
  status: string;
  service: string;
  version: string;
  environment: string;
}

export interface ReadyResponse {
  status: string;
  ready: boolean;
  checks: {
    mongodb: ProviderCheck;
    chroma: ProviderCheck;
    gemini: ProviderCheck;
  };
  storage: "mongo" | "memory" | "uninitialized";
  persistent: boolean;
  version: string;
}

export interface ParseWarning {
  code: string;
  message: string | null;
}

export interface Link {
  label: string | null;
  url: string;
}

export interface ContactInfo {
  name: string | null;
  email: string | null;
  phone: string | null;
  location: string | null;
  links: Link[];
}

export interface DateRange {
  raw: string | null;
  start: string | null;
  end: string | null;
  is_current: boolean;
}

export interface ResumeBullet {
  text: string;
  has_metric: boolean;
  has_action_verb: boolean;
  word_count: number;
}

export interface EducationEntry {
  institution: string;
  degree: string | null;
  field_of_study: string | null;
  location: string | null;
  dates: DateRange;
  gpa: string | null;
  confidence: number;
}

export interface ExperienceEntry {
  company: string;
  title: string;
  employment_type: EmploymentType;
  location: string | null;
  work_mode: WorkMode | null;
  dates: DateRange;
  bullets: ResumeBullet[];
  skills: string[];
  raw_text: string | null;
  confidence: number;
}

export interface ProjectEntry {
  name: string;
  description: string | null;
  dates: DateRange;
  bullets: ResumeBullet[];
  skills: string[];
  links: Link[];
  confidence: number;
}

export interface CertificationEntry {
  name: string;
  issuer: string | null;
  issued: string | null;
  url: string | null;
}

export interface SkillMention {
  raw: string;
  skill_id: string;
  name: string;
  category: string;
  confidence: number;
  start: number | null;
  end: number | null;
  source_section: string | null;
}

export interface ResumeParse {
  resume_id: string | null;
  filename: string;
  file_type: FileType;
  text_hash: string | null;
  page_count: number | null;
  contact: ContactInfo;
  summary: string | null;
  education: EducationEntry[];
  experience: ExperienceEntry[];
  projects: ProjectEntry[];
  certifications: CertificationEntry[];
  achievements: ResumeBullet[];
  skills: SkillMention[];
  warnings: ParseWarning[];
  confidence: number;
  needs_review: boolean;
  parser_version: string;
  created_at: string;
}

export interface ResumeRecord {
  resume_id: string;
  filename: string;
  file_type: FileType;
  size_bytes: number;
  sha256: string;
  text_hash: string | null;
  page_count: number | null;
  text: string;
  created_at: string;
  updated_at: string;
}

export interface ResumeBundle {
  resume: ResumeRecord;
  parse: ResumeParse;
  parse_version: number;
}

export interface ResumeCorrections {
  contact?: Partial<Omit<ContactInfo, "links">> | null;
  summary?: string | null;
  education?: EducationEntry[];
  experience?: ExperienceEntry[];
  projects?: ProjectEntry[];
  certifications?: CertificationEntry[];
  achievements?: ResumeBullet[];
  skill_ids?: string[];
  mark_reviewed?: boolean;
}

export interface RoleSummary {
  role_family: RoleFamily;
  label: string;
  description: string;
  total: number;
  by_seniority: Partial<Record<Seniority, number>>;
  top_required_skills: string[];
}

export interface JobSummary {
  id: string;
  company: string;
  role: string;
  role_family: RoleFamily;
  seniority: Seniority;
  location: string;
  work_mode: WorkMode;
  source_url: string | null;
  required_skills: string[];
  preferred_skills: string[];
  min_years_experience: number | null;
  education_level: string | null;
  source?: "corpus" | "live" | "company" | "uploaded";
  apply_url?: string | null;
  publisher?: string | null;
  posted_at?: string | null;
  excerpt?: string | null;
}

export interface SkillDemand {
  skill_id: string;
  name: string;
  category: string;
  count: number;
  share: number;
  required_count: number;
  preferred_count: number;
}

export interface RoleInsights {
  role_family: RoleFamily;
  corpus_version: string;
  total: number;
  by_seniority: Partial<Record<Seniority, number>>;
  top_required_skills: SkillDemand[];
  top_preferred_skills: SkillDemand[];
  education_levels: Record<string, number>;
  experience_requirements: Record<string, number>;
  locations: Record<string, number>;
  work_modes: Partial<Record<WorkMode, number>>;
  generated_at: string;
}

export interface ATSComponentScore {
  component:
    | "parsing"
    | "section_structure"
    | "contact_info"
    | "keyword_coverage"
    | "keyword_relevance"
    | "formatting_length"
    | "bullet_quality";
  weight: number;
  score: number;
  weighted_score: number;
  evidence: string[];
}

export interface ATSReport {
  report_id: string | null;
  resume_id: string;
  target_role_family: RoleFamily;
  target_jd_ids: string[];
  weights: Record<string, number>;
  components: ATSComponentScore[];
  total_score: number;
  keyword_matches: string[];
  missing_keywords: string[];
  warnings: ParseWarning[];
  scoring_version: string;
  generated_at: string;
}

export interface MatchComponentScore {
  dimension:
    | "required_skills"
    | "preferred_skills"
    | "experience"
    | "education"
    | "project_relevance"
    | "seniority";
  weight: number;
  score: number;
  weighted_score: number;
  evidence: string[];
}

export interface MatchReport {
  report_id: string | null;
  resume_id: string;
  target_jd_id: string;
  target_role_family: RoleFamily;
  target_seniority: Seniority;
  weights: Record<string, number>;
  components: MatchComponentScore[];
  total_score: number;
  matched_skills: string[];
  missing_required_skills: string[];
  missing_preferred_skills: string[];
  strengths: string[];
  gaps: string[];
  resume_years_experience: number;
  scoring_version: string;
  generated_at: string;
}

export class ApiError extends Error {
  readonly status: number;
  readonly code?: string;

  constructor(message: string, status: number, code?: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

interface ErrorBody {
  detail?: unknown;
  code?: string;
}

function errorMessage(body: ErrorBody | null, status: number): string {
  if (body && typeof body.detail === "string") {
    return body.detail;
  }
  if (body && Array.isArray(body.detail)) {
    return body.detail
      .map((item) =>
        typeof item === "object" && item !== null && "msg" in item
          ? String((item as { msg: unknown }).msg)
          : String(item),
      )
      .join("; ");
  }
  return `Request failed with status ${status}`;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await authFetch(path, {
    ...init,
    headers: {
      Accept: "application/json",
      ...init?.headers,
    },
  });

  const body = (await response.json().catch(() => null)) as T | ErrorBody | null;
  if (!response.ok) {
    const error = body as ErrorBody | null;
    throw new ApiError(errorMessage(error, response.status), response.status, error?.code);
  }
  if (body === null) {
    throw new ApiError(`Empty response from ${path}`, response.status);
  }
  return body as T;
}

export function getHealth() {
  return request<HealthResponse>("/api/health");
}

export function getReady() {
  return request<ReadyResponse>("/api/ready");
}

export function uploadResume(file: File) {
  const form = new FormData();
  form.append("file", file);
  return request<ResumeBundle>("/api/resumes", { method: "POST", body: form });
}

export interface ResumeListItem {
  resume_id: string;
  filename: string;
  file_type: string;
  parse_version: number;
  candidate_name: string | null;
  skill_count: number;
  needs_review: boolean;
  created_at: string;
  updated_at: string;
}

/** The signed-in user's resume history, newest first. */
export function listResumes() {
  return request<ResumeListItem[]>("/api/resumes");
}

export function getResume(resumeId: string) {
  return request<ResumeBundle>(`/api/resumes/${encodeURIComponent(resumeId)}`);
}

export function correctResume(resumeId: string, corrections: ResumeCorrections) {
  return request<ResumeBundle>(`/api/resumes/${encodeURIComponent(resumeId)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(corrections),
  });
}

export function getRoles() {
  return request<RoleSummary[]>("/api/roles");
}

export function getRoleJobs(roleFamily: RoleFamily, seniority?: Seniority | "") {
  const query = seniority ? `?seniority=${seniority}` : "";
  return request<JobSummary[]>(`/api/roles/${roleFamily}/jobs${query}`);
}

export function getRoleInsights(roleFamily: RoleFamily, topN = 10) {
  return request<RoleInsights>(`/api/roles/${roleFamily}/insights?top_n=${topN}`);
}

export function scoreAts(payload: {
  resume_id: string;
  role_family: RoleFamily;
  seniority?: Seniority;
  jd_id?: string;
}) {
  return request<ATSReport>("/api/ats/score", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function scoreMatch(payload: { resume_id: string; jd_id: string }) {
  return request<MatchReport>("/api/match", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

// --- live jobs and job fit -------------------------------------------------------

export type DatePosted = "today" | "3days" | "week" | "month" | "all";

export interface JobSearchRequest {
  text: string;
  location?: string;
  role_family?: RoleFamily;
  seniority?: Seniority;
  remote_only?: boolean;
  date_posted?: DatePosted;
  limit?: number;
}

export interface JobSearchResult {
  source: "live" | "corpus";
  jobs: JobSummary[];
  query: string;
  cached: boolean;
  fallback_reason: string | null;
  skipped: number;
  sources?: Record<string, number>;
  note?: string | null;
}

export interface JobFitReview {
  fit_summary: string;
  semantic_matches: { requirement: string; resume_evidence: string; note: string | null }[];
  missing_requirements: {
    requirement: string;
    importance: "must_have" | "nice_to_have";
    suggestion: string | null;
  }[];
  advice: string[];
  keywords_to_add_if_true: string[];
  dropped_items: number;
}

export interface JobFitReport {
  fit_id: string | null;
  resume_id: string;
  job: JobSummary;
  ats: ATSReport;
  match: MatchReport;
  review: JobFitReview | null;
  review_unavailable_reason: string | null;
  company?: CompanyProfile | null;
  company_unavailable_reason?: string | null;
  generated_at: string;
}

function postJson<T>(path: string, payload: unknown) {
  return request<T>(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function searchJobs(payload: JobSearchRequest) {
  return postJson<JobSearchResult>("/api/jobs/search", payload);
}

export function jobFit(payload: { resume_id: string; jd_id: string; include_review?: boolean }) {
  return postJson<JobFitReport>("/api/jobs/fit", payload);
}

// --- roadmap -------------------------------------------------------------------------

export type RoadmapStatus = "draft" | "accepted" | "superseded";

export interface RoadmapItem {
  skill_id: string;
  name: string;
  order: number;
  start_week: number;
  end_week: number;
  hours: number;
  reason: string;
  builds_on: string[];
  objectives: string[];
  topics: string[];
  practice_tasks: string[];
  mini_project: { title: string; description: string; deliverables: string[] } | null;
  completion_criteria: string[];
  resources?: LearningResource[];
}

/** Curated, link-checked documentation; never written by the model. */
export interface LearningResource {
  title: string;
  url: string;
  kind: "docs" | "tutorial" | "guide" | "book" | "course" | "reference";
}

export interface Roadmap {
  roadmap_id: string | null;
  resume_id: string;
  skill_gap_id: string | null;
  role_family: RoleFamily;
  seniority: Seniority | null;
  weeks: number;
  hours_per_week: number;
  summary: string;
  items: RoadmapItem[];
  milestones: { week: number; title: string; skill_ids: string[] }[];
  deferred_skill_ids: string[];
  soft_skill_ids: string[];
  status: RoadmapStatus;
  version: number;
  generated_at: string;
  accepted_at?: string | null;
}

export function createRoadmap(payload: {
  resume_id: string;
  role_family: RoleFamily;
  seniority?: Seniority;
  weeks: number;
  hours_per_week: number;
}) {
  return postJson<Roadmap>("/api/roadmaps", payload);
}

export function setRoadmapStatus(roadmapId: string, status: RoadmapStatus) {
  return postJson<Roadmap>(`/api/roadmaps/${encodeURIComponent(roadmapId)}/status`, { status });
}

// --- interview -----------------------------------------------------------------------

export interface InterviewQuestion {
  question_id: string;
  question: string;
  category: string;
  difficulty: "easy" | "medium" | "hard";
  skill_ids: string[];
  project_name: string | null;
  why_relevant: string;
  expected_concepts: string[];
  answer_guidance: string | null;
}

export interface AnswerEvaluation {
  question_id: string;
  answer: string;
  score: number;
  rubric: { correctness: number; completeness: number; clarity: number; problem_solving: number };
  strengths: string[];
  missing_concepts: string[];
  improvements: string[];
  follow_up_question: string | null;
}

export interface InterviewSession {
  session_id: string | null;
  resume_id: string;
  role_family: RoleFamily;
  seniority: Seniority | null;
  questions: InterviewQuestion[];
  evaluations: AnswerEvaluation[];
  created_at?: string;
  jd_id?: string | null;
  target_label?: string | null;
}

export interface InterviewSummary {
  session_id: string;
  resume_id: string;
  role_family: RoleFamily;
  seniority: Seniority | null;
  target_label: string | null;
  jd_id: string | null;
  created_at: string;
  questions: number;
  answered: number;
  average_score: number | null;
}

export function startInterview(payload: {
  resume_id: string;
  role_family?: RoleFamily;
  seniority?: Seniority;
  count?: number;
  /** Prepare for one specific posting. */
  jd_id?: string;
}) {
  return postJson<InterviewSession>("/api/interviews", payload);
}

export function listInterviews(resumeId?: string) {
  const query = resumeId ? `?resume_id=${encodeURIComponent(resumeId)}` : "";
  return request<InterviewSummary[]>(`/api/interviews${query}`);
}

export function getInterview(sessionId: string) {
  return request<InterviewSession>(`/api/interviews/${encodeURIComponent(sessionId)}`);
}

// --- progress ------------------------------------------------------------------------

export interface RoadmapProgress {
  roadmap_id: string;
  total_items: number;
  completed_items: number;
  percent: number;
  next_skill_id: string | null;
  remaining_skill_ids: string[];
}

export interface ProgressResponse {
  profile: { completed_skill_ids: string[]; accepted_roadmap_id: string | null };
  roadmap: RoadmapProgress | null;
}

export function getProgress() {
  return request<ProgressResponse>("/api/progress");
}

export function updateProgress(skillId: string, completed: boolean) {
  return postJson<ProgressResponse>("/api/progress/update", { skill_id: skillId, completed });
}

export function answerInterview(sessionId: string, questionId: string, answer: string) {
  return postJson<{ evaluation: AnswerEvaluation; session: InterviewSession }>(
    `/api/interviews/${encodeURIComponent(sessionId)}/answers`,
    { question_id: questionId, answer },
  );
}

// --- copilot -------------------------------------------------------------------------

export interface ApprovalPreview {
  title: string;
  changes: { label: string; before: string | null; after: string | null }[];
  notes: string[];
}

export interface PendingApproval {
  interrupt_id: string;
  tool: string;
  args: Record<string, unknown>;
  description: string;
  /** What approving changes, read from storage by the server. */
  preview?: ApprovalPreview | null;
}

export interface CopilotTurn {
  thread_id: string;
  status: "completed" | "awaiting_approval" | "failed";
  message: string;
  trace: { tool: string; specialist_steps: string[] }[];
  artifacts: Record<string, unknown>;
  pending_approvals: PendingApproval[];
  notices: string[];
  mode: string;
}

export function copilotChat(payload: { message: string; thread_id?: string; resume_id?: string }) {
  return postJson<CopilotTurn>("/api/copilot/chat", payload);
}

export function copilotDecide(
  threadId: string,
  decisions: { interrupt_id: string; decision: "approve" | "reject"; message?: string }[],
) {
  return postJson<CopilotTurn>(`/api/copilot/threads/${encodeURIComponent(threadId)}/decisions`, {
    decisions,
  });
}

export interface CopilotHistory {
  thread_id: string;
  resume_id: string | null;
  messages: { role: "user" | "assistant"; content: string }[];
  pending_approvals: PendingApproval[];
}

export function getCopilotHistory(threadId: string) {
  return request<CopilotHistory>(`/api/copilot/threads/${encodeURIComponent(threadId)}`);
}

export function readableError(error: unknown): string | null {
  if (!error) {
    return null;
  }
  return error instanceof Error ? error.message : "Something went wrong.";
}

// --- career agents run ----------------------------------------------------------------

export type AgentName =
  | "resume_agent"
  | "job_market_agent"
  | "ats_agent"
  | "learning_agent"
  | "interview_agent";
export type StepStatus = "running" | "done" | "skipped" | "error";

export interface AgentRunRequest {
  resume_id: string;
  role_family?: RoleFamily;
  seniority?: Seniority;
  query?: string;
  location?: string;
  remote_only?: boolean;
  fit_count?: number;
  weeks?: number;
  hours_per_week?: number;
  interview_questions?: number;
}

export interface AgentStep {
  type: "step";
  step: string;
  agent: AgentName;
  status: StepStatus;
  message: string;
  data: { reasons?: string[]; source?: string } | null;
}

export interface CareerProfile {
  role_family: RoleFamily;
  seniority: Seniority;
  experience_years: number;
  location: string | null;
  query: string;
  reasons: string[];
}

export interface SkillGapSkill {
  skill_id: string;
  name: string;
  status: "matched" | "adjacent" | "missing";
  priority: number;
  required_share: number;
}

export interface SkillGapReport {
  report_id: string | null;
  role_family: RoleFamily;
  target_jd_ids: string[];
  skills: SkillGapSkill[];
  required_coverage: number;
  matched: string[];
}

export interface AgentRunResult {
  type: "result";
  resume_id: string;
  profile: CareerProfile | null;
  search: JobSearchResult | null;
  fits: JobFitReport[];
  skill_gap: SkillGapReport | null;
  roadmap: Roadmap | null;
  interview: InterviewSession | null;
  errors: Record<string, string>;
}

/** Streams NDJSON events: one per agent step, then the final result. */
export async function runCareerAgents(
  payload: AgentRunRequest,
  onEvent: (event: AgentStep | AgentRunResult) => void,
  signal?: AbortSignal,
): Promise<void> {
  const response = await authFetch("/api/autopilot/runs", {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "application/x-ndjson" },
    body: JSON.stringify(payload),
    signal,
  });
  if (!response.ok || !response.body) {
    const body = (await response.json().catch(() => null)) as ErrorBody | null;
    throw new ApiError(errorMessage(body, response.status), response.status, body?.code);
  }
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += value;
    let newline = buffer.indexOf("\n");
    while (newline >= 0) {
      const line = buffer.slice(0, newline).trim();
      buffer = buffer.slice(newline + 1);
      if (line) onEvent(JSON.parse(line) as AgentStep | AgentRunResult);
      newline = buffer.indexOf("\n");
    }
  }
}

// --- uploaded job descriptions ------------------------------------------------------

export interface CompanyProfile {
  company: string;
  source: "career_page" | "job_search";
  board_url: string | null;
  open_roles: number;
  analyzed_roles: number;
  skills: { skill_id: string; name: string; share: number; you_have: boolean }[];
  similar_roles: { title: string; location: string; url: string | null }[];
}

export interface UploadedJD {
  jd_id: string;
  job: JobSummary;
  read_as: "text" | "pdf" | "docx" | "image";
  characters: number;
  warnings: string[];
}

export function uploadJd(input: {
  file?: File | null;
  text?: string;
  title?: string;
  company?: string;
  location?: string;
}) {
  const form = new FormData();
  if (input.file) form.append("file", input.file);
  for (const key of ["text", "title", "company", "location"] as const) {
    const value = input[key]?.trim();
    if (value) form.append(key, value);
  }
  return request<UploadedJD>("/api/jobs/upload", { method: "POST", body: form });
}
