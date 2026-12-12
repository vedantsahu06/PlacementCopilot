import { useQuery } from "@tanstack/react-query";
import {
  ArrowUpRight,
  BarChart3,
  BriefcaseBusiness,
  Compass,
  GraduationCap,
  Loader2,
  MapPin,
  Sparkles,
  Target,
  TrendingUp,
} from "lucide-react";

import { SectionHeading } from "@/components/form-controls";
import { DistributionBar } from "@/components/score-bar";
import { SkillChip, SkillList } from "@/components/skill-chip";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  getRoleInsights,
  getRoleJobs,
  readableError,
  type JobSummary,
  type RoleFamily,
  type RoleSummary,
} from "@/lib/api";
import { skillLabel } from "@/lib/skills";
import { cn } from "@/lib/utils";

interface InsightsViewProps {
  roles: RoleSummary[];
  rolesLoading: boolean;
  family: RoleFamily;
  onFamilyChange: (family: RoleFamily) => void;
  onMatchJob: (job: JobSummary) => void;
}

const SENIORITY_COLORS: Record<string, string> = {
  junior: "bg-emerald-400",
  mid: "bg-teal-400",
  senior: "bg-cyan-400",
};

const WORK_MODE_COLORS: Record<string, string> = {
  remote: "bg-emerald-400",
  hybrid: "bg-teal-400",
  onsite: "bg-cyan-400",
};

export function InsightsView({
  roles,
  rolesLoading,
  family,
  onFamilyChange,
  onMatchJob,
}: InsightsViewProps) {
  const insightsQuery = useQuery({
    queryKey: ["role-insights", family],
    queryFn: () => getRoleInsights(family, 8),
    staleTime: 5 * 60_000,
  });
  const jobsQuery = useQuery({
    queryKey: ["role-jobs", family],
    queryFn: () => getRoleJobs(family),
    staleTime: 5 * 60_000,
  });

  const selectedRole = roles.find((role) => role.role_family === family);
  const insights = insightsQuery.data;
  const jobs = jobsQuery.data ?? [];
  const maxRequired = Math.max(
    1,
    ...(insights?.top_required_skills.map((skill) => skill.count) ?? [1]),
  );

  return (
    <div className="animate-rise space-y-6">
      <SectionHeading
        eyebrow="Step 04 · Role insights"
        title="Read the market before you rewrite the resume."
        description="Deterministic aggregates from 96 hand-curated public job descriptions: demand by role family, seniority mix, skill frequency, education expectations, and work mode. No scraping at request time."
        action={
          <Badge variant="outline">
            <Compass className="size-3" />
            {insights ? `corpus v${insights.corpus_version}` : "curated corpus"}
          </Badge>
        }
      />

      <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
        {rolesLoading
          ? Array.from({ length: 12 }).map((_, index) => (
              <div
                key={index}
                className="h-[92px] animate-pulse rounded-xl border border-white/[0.06] bg-white/[0.02]"
              />
            ))
          : roles.map((role) => {
              const active = role.role_family === family;
              return (
                <button
                  key={role.role_family}
                  type="button"
                  onClick={() => onFamilyChange(role.role_family)}
                  className={cn(
                    "rounded-xl border p-4 text-left transition-colors",
                    active
                      ? "border-emerald-400/30 bg-emerald-400/[0.06]"
                      : "border-white/[0.07] bg-white/[0.015] hover:border-white/[0.14] hover:bg-white/[0.035]",
                  )}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span
                      className={cn(
                        "text-sm font-semibold",
                        active ? "text-emerald-100" : "text-zinc-200",
                      )}
                    >
                      {role.label}
                    </span>
                    <span className="font-mono text-[10px] text-zinc-500">{role.total}</span>
                  </div>
                  <p className="mt-1.5 line-clamp-2 text-[11px] leading-5 text-zinc-500">
                    {role.top_required_skills.slice(0, 3).map(skillLabel).join(" · ")}
                  </p>
                </button>
              );
            })}
      </div>

      {insightsQuery.isError ? (
        <Card className="flex flex-wrap items-center justify-between gap-3 border-rose-400/20 bg-rose-400/[0.04] p-5">
          <p className="text-sm text-rose-200">
            {readableError(insightsQuery.error) ?? "Role insights could not be loaded."}
          </p>
          <Button type="button" variant="outline" size="sm" onClick={() => insightsQuery.refetch()}>
            Retry
          </Button>
        </Card>
      ) : null}

      <div className="grid gap-5 lg:grid-cols-[1.1fr_0.9fr]">
        <Card className="border-white/[0.07] bg-card/60 p-5 backdrop-blur-sm">
          <div className="flex items-start justify-between gap-3">
            <div>
              <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-emerald-300/80">
                {selectedRole?.label ?? "Selected role"}
              </p>
              <h3 className="mt-1 text-lg font-semibold">{selectedRole?.description}</h3>
            </div>
            <Badge variant="outline">
              <BriefcaseBusiness className="size-3" />
              {insights?.total ?? selectedRole?.total ?? 0} jobs
            </Badge>
          </div>

          <div className="mt-5">
            <div className="flex items-center justify-between text-[11px] text-zinc-500">
              <span className="inline-flex items-center gap-1.5">
                <BarChart3 className="size-3.5" />
                Seniority mix
              </span>
              <span className="font-mono">
                {insights
                  ? `${insights.by_seniority.junior ?? 0}J · ${insights.by_seniority.mid ?? 0}M · ${insights.by_seniority.senior ?? 0}S`
                  : "—"}
              </span>
            </div>
            <div className="mt-2">
              <DistributionBar
                segments={(["junior", "mid", "senior"] as const).map((level) => ({
                  label: level,
                  value: insights?.by_seniority[level] ?? 0,
                  className: SENIORITY_COLORS[level],
                }))}
              />
            </div>
            <div className="mt-2 flex flex-wrap gap-3 font-mono text-[10px] text-zinc-500">
              {(["junior", "mid", "senior"] as const).map((level) => (
                <span key={level} className="inline-flex items-center gap-1.5">
                  <span className={cn("size-1.5 rounded-full", SENIORITY_COLORS[level])} />
                  {level} · {insights?.by_seniority[level] ?? 0}
                </span>
              ))}
            </div>
          </div>

          <div className="mt-6">
            <div className="flex items-center justify-between text-[11px] text-zinc-500">
              <span className="inline-flex items-center gap-1.5">
                <Sparkles className="size-3.5" />
                Work mode
              </span>
            </div>
            <div className="mt-2">
              <DistributionBar
                segments={(["remote", "hybrid", "onsite"] as const).map((mode) => ({
                  label: mode,
                  value: insights?.work_modes[mode] ?? 0,
                  className: WORK_MODE_COLORS[mode],
                }))}
              />
            </div>
            <div className="mt-2 flex flex-wrap gap-3 font-mono text-[10px] text-zinc-500">
              {(["remote", "hybrid", "onsite"] as const).map((mode) => (
                <span key={mode} className="inline-flex items-center gap-1.5">
                  <span className={cn("size-1.5 rounded-full", WORK_MODE_COLORS[mode])} />
                  {mode} · {insights?.work_modes[mode] ?? 0}
                </span>
              ))}
            </div>
          </div>

          <div className="mt-6 grid gap-4 sm:grid-cols-2">
            <div>
              <div className="flex items-center gap-1.5 text-[11px] text-zinc-500">
                <GraduationCap className="size-3.5" />
                Education
              </div>
              <div className="mt-2 space-y-1.5">
                {insights
                  ? Object.entries(insights.education_levels)
                      .sort(([, a], [, b]) => b - a)
                      .slice(0, 4)
                      .map(([level, count]) => (
                        <div key={level} className="flex items-center justify-between text-[11px]">
                          <span className="truncate text-zinc-400">{level}</span>
                          <span className="ml-2 shrink-0 font-mono text-zinc-600">{count}</span>
                        </div>
                      ))
                  : null}
              </div>
            </div>
            <div>
              <div className="flex items-center gap-1.5 text-[11px] text-zinc-500">
                <TrendingUp className="size-3.5" />
                Experience ask
              </div>
              <div className="mt-2 space-y-1.5">
                {insights
                  ? Object.entries(insights.experience_requirements)
                      .sort(([, a], [, b]) => b - a)
                      .slice(0, 4)
                      .map(([level, count]) => (
                        <div key={level} className="flex items-center justify-between text-[11px]">
                          <span className="truncate text-zinc-400">{level}</span>
                          <span className="ml-2 shrink-0 font-mono text-zinc-600">{count}</span>
                        </div>
                      ))
                  : null}
              </div>
            </div>
          </div>
        </Card>

        <Card className="border-white/[0.07] bg-card/60 p-5 backdrop-blur-sm">
          <div className="flex items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <Sparkles className="size-4 text-emerald-300" />
              <h3 className="text-sm font-semibold">Top required skills</h3>
            </div>
            <Badge variant="outline">{insights?.total ?? 0} listings</Badge>
          </div>
          <div className="mt-5 space-y-3.5">
            {insightsQuery.isPending
              ? Array.from({ length: 6 }).map((_, index) => (
                  <div key={index} className="animate-pulse space-y-2">
                    <div className="h-3 w-1/3 rounded bg-white/[0.05]" />
                    <div className="h-1.5 rounded bg-white/[0.04]" />
                  </div>
                ))
              : (insights?.top_required_skills ?? []).map((skill, index) => (
                  <div key={skill.skill_id}>
                    <div className="flex items-baseline justify-between gap-2 text-xs">
                      <span className="inline-flex min-w-0 items-center gap-2">
                        <span className="w-4 shrink-0 font-mono text-[9px] text-zinc-600">
                          {String(index + 1).padStart(2, "0")}
                        </span>
                        <span className="truncate text-zinc-300">{skill.name}</span>
                      </span>
                      <span className="shrink-0 font-mono text-[10px] text-zinc-500">
                        {skill.count}/{insights?.total ?? 0}
                      </span>
                    </div>
                    <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-white/[0.05]">
                      <div
                        className="h-full rounded-full bg-gradient-to-r from-emerald-400 to-teal-400"
                        style={{ width: `${Math.max(3, (skill.count / maxRequired) * 100)}%` }}
                      />
                    </div>
                  </div>
                ))}
          </div>
          {insights && insights.top_preferred_skills.length > 0 ? (
            <div className="mt-6 border-t border-white/[0.06] pt-4">
              <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-zinc-500">
                Also preferred
              </p>
              <div className="mt-2.5 flex flex-wrap gap-1.5">
                {insights.top_preferred_skills.slice(0, 6).map((skill) => (
                  <SkillChip
                    key={skill.skill_id}
                    id={skill.skill_id}
                    label={`${skill.name} · ${skill.preferred_count}`}
                  />
                ))}
              </div>
            </div>
          ) : null}
        </Card>
      </div>

      <div>
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <p className="font-mono text-[10px] uppercase tracking-[0.2em] text-emerald-300/80">
              Curated openings
            </p>
            <h3 className="mt-1 text-lg font-semibold tracking-tight">
              {selectedRole?.label ?? "Role"} jobs
            </h3>
          </div>
          <p className="text-xs text-zinc-500">
            {jobs.length} entries · seniority ordered · source links included
          </p>
        </div>

        {jobsQuery.isPending ? (
          <div className="mt-4 grid gap-3 lg:grid-cols-2">
            {Array.from({ length: 4 }).map((_, index) => (
              <div
                key={index}
                className="h-40 animate-pulse rounded-xl border border-white/[0.06] bg-white/[0.02]"
              />
            ))}
          </div>
        ) : jobsQuery.isError ? (
          <Card className="mt-4 border-rose-400/20 bg-rose-400/[0.04] p-5 text-sm text-rose-200">
            {readableError(jobsQuery.error) ?? "Jobs could not be loaded."}
          </Card>
        ) : (
          <div className="mt-4 grid gap-3 lg:grid-cols-2">
            {jobs.map((job) => (
              <Card
                key={job.id}
                className="flex flex-col border-white/[0.07] bg-card/50 p-4 transition-colors hover:border-white/[0.13]"
              >
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <p className="truncate text-sm font-semibold text-zinc-100">{job.company}</p>
                    <p className="mt-0.5 text-xs text-zinc-400">{job.role}</p>
                  </div>
                  <Badge
                    variant={
                      job.seniority === "senior"
                        ? "warning"
                        : job.seniority === "junior"
                          ? "success"
                          : "outline"
                    }
                  >
                    {job.seniority}
                  </Badge>
                </div>
                <div className="mt-2 flex flex-wrap gap-1.5 text-[10px] text-zinc-500">
                  <span className="inline-flex items-center gap-1">
                    <MapPin className="size-3" />
                    {job.location}
                  </span>
                  <span>·</span>
                  <span>{job.work_mode}</span>
                  {job.min_years_experience !== null ? (
                    <>
                      <span>·</span>
                      <span>{job.min_years_experience}+ yrs</span>
                    </>
                  ) : null}
                  {job.education_level ? (
                    <>
                      <span>·</span>
                      <span>{job.education_level}</span>
                    </>
                  ) : null}
                </div>
                <div className="mt-3">
                  <SkillList ids={job.required_skills.slice(0, 10)} />
                </div>
                <div className="mt-auto flex items-center justify-between gap-3 pt-4">
                  <a
                    href={job.source_url ?? undefined}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 text-[10px] text-zinc-600 transition-colors hover:text-zinc-300"
                  >
                    <ArrowUpRight className="size-3" />
                    Source listing
                  </a>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    onClick={() => onMatchJob(job)}
                  >
                    <Target />
                    Match this job
                  </Button>
                </div>
              </Card>
            ))}
          </div>
        )}
      </div>

      {jobsQuery.isFetching && !jobsQuery.isPending ? (
        <p className="inline-flex items-center gap-2 text-[11px] text-zinc-600">
          <Loader2 className="size-3 animate-spin" />
          Refreshing corpus jobs…
        </p>
      ) : null}

      <p className="text-[11px] leading-5 text-zinc-600">
        Corpus counts and skill demand are computed from the committed JSONL file, not from
        live scraping. Empty education or experience buckets mean the listing did not state a
        requirement.
      </p>
    </div>
  );
}
