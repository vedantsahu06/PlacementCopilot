import { useQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowRight,
  BriefcaseBusiness,
  CheckCircle2,
  FileWarning,
  Loader2,
  MapPin,
  Play,
  Target,
  TrendingUp,
} from "lucide-react";
import { useState } from "react";

import { Field, SectionHeading, Select } from "@/components/form-controls";
import { ScoreBar } from "@/components/score-bar";
import { ScoreRing } from "@/components/score-ring";
import { SkillList } from "@/components/skill-chip";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  getRoleJobs,
  type JobSummary,
  type MatchComponentScore,
  type MatchReport,
  type ResumeBundle,
  type RoleFamily,
  type RoleSummary,
} from "@/lib/api";
import { scoreTone } from "@/lib/scores";

const DIMENSION_LABELS: Record<MatchComponentScore["dimension"], string> = {
  required_skills: "Required skills",
  preferred_skills: "Preferred skills",
  experience: "Experience",
  education: "Education",
  project_relevance: "Project relevance",
  seniority: "Seniority",
};

interface MatchViewProps {
  bundle: ResumeBundle | null;
  roles: RoleSummary[];
  selectedJob: JobSummary | null;
  onSelectJob: (job: JobSummary | null) => void;
  report: MatchReport | null;
  running: boolean;
  error: string | null;
  onRun: () => void;
  onBrowseRoles: () => void;
  onUpload: () => void;
}

export function MatchView({
  bundle,
  roles,
  selectedJob,
  onSelectJob,
  report,
  running,
  error,
  onRun,
  onBrowseRoles,
  onUpload,
}: MatchViewProps) {
  const [family, setFamily] = useState<RoleFamily>(selectedJob?.role_family ?? "backend");
  const jobsQuery = useQuery({
    queryKey: ["match-jobs", family],
    queryFn: () => getRoleJobs(family),
    staleTime: 60_000,
  });
  const jobs = jobsQuery.data ?? [];
  const role = roles.find((item) => item.role_family === family);

  if (!bundle) {
    return (
      <div className="animate-rise space-y-6">
        <SectionHeading
          eyebrow="Step 05 · Job match"
          title="Measure fit against one real job."
          description="The match score is separate from ATS. It compares the resume to a single curated job description using six fixed dimensions."
        />
        <Card className="flex flex-col items-start gap-4 border-amber-400/20 bg-amber-400/[0.04] p-6">
          <FileWarning className="size-6 text-amber-300" />
          <div>
            <h3 className="text-sm font-semibold text-amber-100">Upload a resume first</h3>
            <p className="mt-1 max-w-xl text-xs leading-5 text-amber-100/60">
              Match scoring compares a structured resume parse with a corpus job. Upload and
              review a resume, then choose a job here or from Role insights.
            </p>
          </div>
          <Button type="button" variant="outline" onClick={onUpload}>
            Go to upload
          </Button>
        </Card>
      </div>
    );
  }

  return (
    <div className="animate-rise space-y-6">
      <SectionHeading
        eyebrow="Step 05 · Job match"
        title="Measure fit against one real job."
        description="Required skills, preferred skills, experience, education, project relevance, and seniority. Fixed weights, deterministic output, no LLM in the score."
        action={
          <Badge variant={report ? scoreTone(report.total_score) : "outline"}>
            <Target className="size-3" />
            {report ? `${report.total_score.toFixed(1)} / 100` : "No match yet"}
          </Badge>
        }
      />

      <Card className="border-white/[0.07] bg-card/60 p-5 backdrop-blur-sm">
        <div className="flex items-center gap-2">
          <Target className="size-4 text-emerald-300" />
          <h3 className="text-sm font-semibold">Choose a target job</h3>
        </div>
        <div className="mt-4 grid gap-4 lg:grid-cols-[0.8fr_1.6fr_auto_auto] lg:items-end">
          <Field label="Role family">
            <Select
              value={family}
              onChange={(event) => {
                setFamily(event.target.value as RoleFamily);
                onSelectJob(null);
              }}
            >
              {roles.map((item) => (
                <option key={item.role_family} value={item.role_family}>
                  {item.label}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="Job description">
            <Select
              value={selectedJob?.id ?? ""}
              onChange={(event) => {
                const next = jobs.find((job) => job.id === event.target.value) ?? null;
                onSelectJob(next);
              }}
              disabled={jobsQuery.isPending}
            >
              <option value="">
                {jobsQuery.isPending ? "Loading jobs…" : `Choose from ${role?.label ?? "role"} (${jobs.length})`}
              </option>
              {jobs.map((job) => (
                <option key={job.id} value={job.id}>
                  {job.company} — {job.role} ({job.seniority})
                </option>
              ))}
            </Select>
          </Field>
          <Button
            type="button"
            onClick={onRun}
            disabled={running || !selectedJob}
            className="lg:mb-[22px]"
          >
            {running ? <Loader2 className="animate-spin" /> : <Play />}
            {running ? "Matching…" : "Run match"}
          </Button>
          <Button
            type="button"
            variant="outline"
            onClick={onBrowseRoles}
            className="lg:mb-[22px]"
          >
            Browse roles
            <ArrowRight />
          </Button>
        </div>
        {error ? (
          <div className="mt-4 rounded-lg border border-rose-400/20 bg-rose-400/[0.06] px-4 py-3 text-xs leading-5 text-rose-200">
            {error}
          </div>
        ) : null}
      </Card>

      {selectedJob ? (
        <Card className="border-white/[0.07] bg-card/60 p-5 backdrop-blur-sm">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <p className="text-lg font-semibold tracking-tight">{selectedJob.company}</p>
                <Badge
                  variant={
                    selectedJob.seniority === "senior"
                      ? "warning"
                      : selectedJob.seniority === "junior"
                        ? "success"
                        : "outline"
                  }
                >
                  {selectedJob.seniority}
                </Badge>
              </div>
              <p className="mt-1 text-sm text-zinc-400">{selectedJob.role}</p>
              <div className="mt-2 flex flex-wrap items-center gap-2 text-[11px] text-zinc-500">
                <span className="inline-flex items-center gap-1">
                  <MapPin className="size-3" />
                  {selectedJob.location}
                </span>
                <span>·</span>
                <span>{selectedJob.work_mode}</span>
                {selectedJob.min_years_experience !== null ? (
                  <>
                    <span>·</span>
                    <span>{selectedJob.min_years_experience}+ years</span>
                  </>
                ) : null}
                {selectedJob.education_level ? (
                  <>
                    <span>·</span>
                    <span>{selectedJob.education_level}</span>
                  </>
                ) : null}
              </div>
            </div>
            <a
              href={selectedJob.source_url ?? undefined}
              target="_blank"
              rel="noreferrer"
              className="text-[10px] text-zinc-600 transition-colors hover:text-emerald-300"
            >
              View source listing
            </a>
          </div>
          <div className="mt-4 grid gap-4 sm:grid-cols-2">
            <div>
              <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-zinc-500">
                Required
              </p>
              <div className="mt-2">
                <SkillList ids={selectedJob.required_skills} />
              </div>
            </div>
            <div>
              <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-zinc-500">
                Preferred
              </p>
              <div className="mt-2">
                <SkillList ids={selectedJob.preferred_skills} empty="No preferred skills listed." />
              </div>
            </div>
          </div>
        </Card>
      ) : (
        <Card className="border-white/[0.07] bg-card/50 p-8">
          <div className="flex items-start gap-4">
            <div className="grid size-11 shrink-0 place-items-center rounded-xl border border-white/10 bg-white/[0.03] text-zinc-400">
              <BriefcaseBusiness className="size-5" />
            </div>
            <div>
              <h3 className="text-lg font-semibold">Pick a job to compare</h3>
              <p className="mt-1.5 max-w-xl text-sm leading-6 text-muted-foreground">
                Choose a role family and a specific listing above, or browse Role insights to
                see the market signal before selecting a job.
              </p>
            </div>
          </div>
        </Card>
      )}

      {report && selectedJob ? (
        <>
          <Card className="relative overflow-hidden border-white/[0.07] bg-card/60 p-6 backdrop-blur-sm">
            <div className="pointer-events-none absolute -right-24 -top-24 size-64 rounded-full bg-cyan-400/[0.06] blur-3xl" />
            <div className="flex flex-col gap-6 sm:flex-row sm:items-center">
              <ScoreRing score={report.total_score} label="Match score" size={156} />
              <div className="min-w-0">
                <p className="font-mono text-[10px] uppercase tracking-[0.2em] text-cyan-300/80">
                  Deterministic report
                </p>
                <h3 className="mt-1.5 text-xl font-semibold tracking-tight">
                  {selectedJob.role} at {selectedJob.company}
                </h3>
                <p className="mt-1.5 max-w-xl text-sm leading-6 text-muted-foreground">
                  {report.matched_skills.length} skills matched ·{" "}
                  {report.missing_required_skills.length} required gaps ·{" "}
                  {report.resume_years_experience.toFixed(1)} years estimated experience.
                </p>
                <div className="mt-3 flex flex-wrap gap-1.5">
                  <Badge variant="outline">{report.target_role_family.replaceAll("_", " ")}</Badge>
                  <Badge variant="outline">{report.target_seniority}</Badge>
                  <Badge variant="outline">v{report.scoring_version}</Badge>
                  <Badge variant="outline">
                    {new Date(report.generated_at).toLocaleString()}
                  </Badge>
                </div>
              </div>
            </div>
          </Card>

          <div className="grid gap-5 lg:grid-cols-[1.1fr_0.9fr]">
            <Card className="border-white/[0.07] bg-card/60 p-5 backdrop-blur-sm">
              <div className="flex items-center justify-between gap-3">
                <h3 className="text-sm font-semibold">Dimension breakdown</h3>
                <Badge variant="outline">weighted / 100</Badge>
              </div>
              <div className="mt-5 space-y-5">
                {report.components.map((component) => (
                  <ScoreBar
                    key={component.dimension}
                    label={DIMENSION_LABELS[component.dimension]}
                    score={component.score}
                    weight={component.weight}
                    evidence={component.evidence}
                  />
                ))}
              </div>
            </Card>

            <div className="space-y-5">
              <Card className="border-white/[0.07] bg-card/60 p-5 backdrop-blur-sm">
                <div className="flex items-center gap-2">
                  <CheckCircle2 className="size-4 text-emerald-300" />
                  <h3 className="text-sm font-semibold">Matched skills</h3>
                </div>
                <div className="mt-4">
                  <SkillList
                    ids={report.matched_skills}
                    tone="matched"
                    empty="No overlapping skills found."
                  />
                </div>
              </Card>

              <Card className="border-white/[0.07] bg-card/60 p-5 backdrop-blur-sm">
                <div className="flex items-center gap-2">
                  <AlertTriangle className="size-4 text-rose-300" />
                  <h3 className="text-sm font-semibold">Missing required skills</h3>
                </div>
                <div className="mt-4">
                  <SkillList
                    ids={report.missing_required_skills}
                    tone="missing"
                    empty="Every required skill is present."
                  />
                </div>
                {report.missing_preferred_skills.length > 0 ? (
                  <div className="mt-4 border-t border-white/[0.06] pt-4">
                    <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-zinc-500">
                      Preferred gaps
                    </p>
                    <div className="mt-2">
                      <SkillList ids={report.missing_preferred_skills} />
                    </div>
                  </div>
                ) : null}
              </Card>
            </div>
          </div>

          <div className="grid gap-5 lg:grid-cols-2">
            <Card className="border-emerald-400/15 bg-emerald-400/[0.03] p-5">
              <div className="flex items-center gap-2">
                <TrendingUp className="size-4 text-emerald-300" />
                <h3 className="text-sm font-semibold text-emerald-100">Strengths</h3>
              </div>
              <ul className="mt-3 space-y-2">
                {report.strengths.length === 0 ? (
                  <li className="text-xs text-zinc-500">No standout strengths detected.</li>
                ) : (
                  report.strengths.map((strength) => (
                    <li key={strength} className="flex gap-2 text-xs leading-5 text-emerald-100/70">
                      <CheckCircle2 className="mt-0.5 size-3 shrink-0 text-emerald-400" />
                      {strength}
                    </li>
                  ))
                )}
              </ul>
            </Card>

            <Card className="border-amber-400/15 bg-amber-400/[0.03] p-5">
              <div className="flex items-center gap-2">
                <AlertTriangle className="size-4 text-amber-300" />
                <h3 className="text-sm font-semibold text-amber-100">Gaps to close</h3>
              </div>
              <ul className="mt-3 space-y-2">
                {report.gaps.length === 0 ? (
                  <li className="text-xs text-zinc-500">No material gaps detected.</li>
                ) : (
                  report.gaps.map((gap) => (
                    <li key={gap} className="flex gap-2 text-xs leading-5 text-amber-100/70">
                      <span className="mt-2 size-1 shrink-0 rounded-full bg-amber-400" />
                      {gap}
                    </li>
                  ))
                )}
              </ul>
            </Card>
          </div>
        </>
      ) : selectedJob ? (
        <Card className="flex flex-col items-start border-white/[0.07] bg-card/50 p-8">
          <div className="grid size-11 place-items-center rounded-xl border border-white/10 bg-white/[0.03] text-zinc-400">
            <Target className="size-5" />
          </div>
          <h3 className="mt-4 text-lg font-semibold">Ready to compare</h3>
          <p className="mt-1.5 max-w-lg text-sm leading-6 text-muted-foreground">
            Run the match to see the six weighted dimensions, matched skills, missing
            required skills, strengths, and gaps for this job.
          </p>
        </Card>
      ) : null}
    </div>
  );
}
