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
  source_url: string;
  required_skills: string[];
  preferred_skills: string[];
  min_years_experience: number | null;
  education_level: string | null;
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
  const response = await fetch(path, {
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

export function readableError(error: unknown): string | null {
  if (!error) {
    return null;
  }
  return error instanceof Error ? error.message : "Something went wrong.";
}
