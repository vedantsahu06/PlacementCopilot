import {
  ArrowRight,
  ArrowUpRight,
  CheckCircle2,
  Circle,
  FileSearch,
  Gauge,
  Globe2,
  GraduationCap,
  Loader2,
  MessagesSquare,
  MinusCircle,
  RotateCw,
  SlidersHorizontal,
  Sparkles,
  Upload,
  XCircle,
} from "lucide-react";
import { useEffect, useState } from "react";

import { Field, SectionHeading, Select, TextInput } from "@/components/form-controls";
import { ErrorNote } from "@/components/jobs-view";
import { SkillChip } from "@/components/skill-chip";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import type {
  AgentName,
  AgentRunResult,
  JobFitReport,
  ResumeBundle,
  RoleFamily,
  RoleSummary,
  StepStatus,
} from "@/lib/api";
import type { AgentRunOptions, AgentRunState } from "@/lib/agent-run";
import { cn } from "@/lib/utils";

const AGENTS: { id: AgentName; name: string; role: string; icon: typeof Circle; steps: [string, string][] }[] = [
  {
    id: "resume_agent",
    name: "Resume agent",
    role: "Reads your resume and picks a target role, seniority and location",
    icon: FileSearch,
    steps: [["profile", "Pick a target"]],
  },
  {
    id: "job_market_agent",
    name: "Job market agent",
    role: "Searches job boards for current openings",
    icon: Globe2,
    steps: [["search", "Search live postings"]],
  },
  {
    id: "ats_agent",
    name: "ATS agent",
    role: "Scores every posting, then has Gemini review the best ones",
    icon: Gauge,
    steps: [
      ["ats", "Rule-based ATS on every posting"],
      ["review", "AI review of the top matches"],
    ],
  },
  {
    id: "learning_agent",
    name: "Learning agent",
    role: "Finds your skill gaps and plans how to close them",
    icon: GraduationCap,
    steps: [
      ["gap", "Skill gap against these postings"],
      ["roadmap", "Week-by-week roadmap"],
    ],
  },
  {
    id: "interview_agent",
    name: "Interview agent",
    role: "Prepares questions from your projects and gaps",
    icon: MessagesSquare,
    steps: [["interview", "Mock interview questions"]],
  },
];

export function AgentsView({
  bundle,
  roles,
  run,
  onRun,
  onOpenJob,
  onOpen,
  onUpload,
}: {
  bundle: ResumeBundle | null;
  roles: RoleSummary[];
  run: AgentRunState;
  onRun: (options: AgentRunOptions) => void;
  onOpenJob: (fit: JobFitReport) => void;
  onOpen: (step: "roadmap" | "interview" | "review" | "copilot") => void;
  onUpload: () => void;
}) {
  const [showOptions, setShowOptions] = useState(false);
  const [family, setFamily] = useState<RoleFamily | "">("");
  const [location, setLocation] = useState("");
  const [remote, setRemote] = useState(false);
  const [weeks, setWeeks] = useState(8);
  const [hours, setHours] = useState(10);
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    if (!run.running) return;
    const timer = window.setInterval(() => setNow(Date.now()), 200);
    return () => window.clearInterval(timer);
  }, [run.running]);

  if (!bundle) {
    return (
      <Card className="border-white/[0.07] bg-card/60 p-6 text-sm">
        <p>Upload a resume and the agents start working on it straight away.</p>
        <Button className="mt-4" onClick={onUpload}>
          <Upload /> Upload resume
        </Button>
      </Card>
    );
  }

  function rerun(event?: React.FormEvent) {
    event?.preventDefault();
    onRun({
      role_family: family || undefined,
      location: location.trim() || undefined,
      remote_only: remote,
      weeks,
      hours_per_week: hours,
    });
  }

  const { result } = run;
  const elapsed =
    run.startedAt !== null ? Math.max(0, (run.finishedAt ?? now) - run.startedAt) / 1000 : null;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <SectionHeading
          eyebrow="Career agents"
          title={run.running ? "Your agents are working on it" : "Five agents, one run"}
          description={`Working from ${bundle.resume.filename}. Each agent hands its result to the next: live job search, ATS on every posting, AI review, skill gaps, a roadmap and interview prep.`}
        />
        <div className="flex gap-2">
          <Button variant="outline" onClick={() => setShowOptions((v) => !v)}>
            <SlidersHorizontal /> Adjust
          </Button>
          <Button onClick={() => rerun()} disabled={run.running}>
            {run.running ? <Loader2 className="animate-spin" /> : <RotateCw />}
            {run.running ? "Running…" : result ? "Run again" : "Run agents"}
          </Button>
        </div>
      </div>

      {showOptions ? (
        <Card className="border-white/[0.07] bg-card/60 p-5">
          <form onSubmit={rerun} className="grid gap-4 md:grid-cols-12">
            <Field label="Target role" className="md:col-span-3">
              <Select value={family} onChange={(e) => setFamily(e.target.value as RoleFamily | "")}>
                <option value="">Auto (from resume)</option>
                {roles.map((role) => (
                  <option key={role.role_family} value={role.role_family}>
                    {role.label}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="Location" className="md:col-span-3">
              <TextInput
                value={location}
                onChange={(e) => setLocation(e.target.value)}
                placeholder="Auto (from resume)"
                maxLength={80}
              />
            </Field>
            <Field label="Weeks" className="md:col-span-2">
              <TextInput type="number" min={1} max={52} value={weeks} onChange={(e) => setWeeks(Number(e.target.value))} />
            </Field>
            <Field label="Hours / week" className="md:col-span-2">
              <TextInput type="number" min={1} max={60} value={hours} onChange={(e) => setHours(Number(e.target.value))} />
            </Field>
            <div className="flex items-end md:col-span-2">
              <Button type="submit" className="w-full" disabled={run.running}>
                Run
              </Button>
            </div>
            <label className="flex items-center gap-2 text-xs text-zinc-400 md:col-span-12">
              <input type="checkbox" checked={remote} onChange={(e) => setRemote(e.target.checked)} />
              Remote only
            </label>
          </form>
        </Card>
      ) : null}

      <ErrorNote message={run.error} />

      <Card className="border-white/[0.07] bg-card/60 p-5">
        <div className="mb-4 flex items-center justify-between text-xs text-zinc-500">
          <span className="font-mono uppercase tracking-[0.16em]">Agent activity</span>
          {elapsed !== null ? <span>{elapsed.toFixed(1)} s</span> : null}
        </div>
        <ol className="grid gap-3 md:grid-cols-2 xl:grid-cols-5">
          {AGENTS.map((agent) => {
            const statuses = agent.steps.map(([id]) => run.steps[id]?.status);
            const active = statuses.includes("running");
            const Icon = agent.icon;
            return (
              <li
                key={agent.id}
                className={cn(
                  "rounded-xl border p-4 transition-colors",
                  active ? "border-emerald-400/40 bg-emerald-400/[0.06]" : "border-white/[0.07] bg-black/20",
                )}
              >
                <div className="flex items-center gap-2">
                  <Icon className={cn("size-4", active ? "text-emerald-300" : "text-zinc-400")} />
                  <p className="text-sm font-semibold">{agent.name}</p>
                </div>
                <p className="mt-1 text-[11px] leading-relaxed text-zinc-500">{agent.role}</p>
                <ul className="mt-3 space-y-2">
                  {agent.steps.map(([id, label]) => {
                    const step = run.steps[id];
                    return (
                      <li key={id} className="text-xs">
                        <div className="flex items-center gap-1.5 font-medium text-zinc-300">
                          <StatusIcon status={step?.status} waiting={run.running} />
                          {label}
                        </div>
                        {step?.message ? (
                          <p
                            className={cn(
                              "mt-1 pl-5 leading-relaxed",
                              step.status === "error" ? "text-rose-300" : "text-zinc-400",
                            )}
                          >
                            {step.message}
                          </p>
                        ) : null}
                      </li>
                    );
                  })}
                </ul>
              </li>
            );
          })}
        </ol>
      </Card>

      {result ? <Results result={result} onOpenJob={onOpenJob} onOpen={onOpen} /> : null}
    </div>
  );
}

function StatusIcon({ status, waiting }: { status?: StepStatus; waiting: boolean }) {
  if (status === "running") return <Loader2 className="size-3.5 animate-spin text-emerald-300" />;
  if (status === "done") return <CheckCircle2 className="size-3.5 text-emerald-400" />;
  if (status === "error") return <XCircle className="size-3.5 text-rose-400" />;
  if (status === "skipped") return <MinusCircle className="size-3.5 text-zinc-500" />;
  return <Circle className={cn("size-3.5 text-zinc-600", waiting && "animate-pulse")} />;
}

function Results({
  result,
  onOpenJob,
  onOpen,
}: {
  result: AgentRunResult;
  onOpenJob: (fit: JobFitReport) => void;
  onOpen: (step: "roadmap" | "interview" | "review" | "copilot") => void;
}) {
  const { profile, search, fits, skill_gap: gap, roadmap, interview } = result;
  const gaps = gap
    ? gap.skills
        .filter((s) => s.status !== "matched")
        .sort((a, b) => b.priority - a.priority)
        .slice(0, 8)
    : [];

  return (
    <div className="space-y-6">
      {profile ? (
        <Card className="border-white/[0.07] bg-card/60 p-5">
          <div className="flex flex-wrap items-center gap-2">
            <Sparkles className="size-4 text-emerald-300" />
            <p className="text-sm font-semibold">
              Target: {profile.seniority} {profile.role_family.replace("_", " ")}
              {profile.location ? ` · ${profile.location}` : ""}
            </p>
            {search ? (
              <Badge variant={search.source === "live" ? "success" : "warning"}>
                {search.source === "live" ? `${search.jobs.length} live postings` : "Saved snapshot"}
              </Badge>
            ) : null}
          </div>
          <ul className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-zinc-500">
            {profile.reasons.map((reason) => (
              <li key={reason}>{reason}</li>
            ))}
          </ul>
          {search?.fallback_reason ? (
            <p className="mt-3 rounded-lg border border-amber-400/20 bg-amber-400/[0.06] px-3 py-2 text-xs text-amber-200">
              {search.fallback_reason}
            </p>
          ) : null}
        </Card>
      ) : null}

      {fits.length ? (
        <div>
          <p className="mb-3 font-mono text-[10px] uppercase tracking-[0.16em] text-zinc-500">
            Your best matches
          </p>
          <div className="grid gap-4 lg:grid-cols-3">
            {fits.map((fit) => (
              <FitCard key={fit.job.id} fit={fit} onOpen={() => onOpenJob(fit)} />
            ))}
          </div>
        </div>
      ) : null}

      <div className="grid gap-4 lg:grid-cols-3">
        {gap ? (
          <Card className="border-white/[0.07] bg-card/60 p-5">
            <p className="text-sm font-semibold">Skill gap</p>
            <p className="mt-1 text-xs text-zinc-500">
              Across {gap.target_jd_ids.length} postings you cover{" "}
              <span className="font-semibold text-zinc-200">{gap.required_coverage.toFixed(0)}%</span> of
              required skills.
            </p>
            <p className="mt-4 mb-2 font-mono text-[10px] uppercase tracking-[0.16em] text-zinc-500">
              Learn next
            </p>
            <div className="flex flex-wrap gap-1">
              {gaps.map((skill) => (
                <SkillChip key={skill.skill_id} id={skill.skill_id} tone="missing" />
              ))}
              {!gaps.length ? <p className="text-xs text-zinc-500">No gaps found.</p> : null}
            </div>
          </Card>
        ) : null}

        {roadmap ? (
          <Card className="border-white/[0.07] bg-card/60 p-5">
            <p className="text-sm font-semibold">
              {roadmap.weeks}-week roadmap · {roadmap.hours_per_week} h/week
            </p>
            <ol className="mt-3 space-y-2">
              {roadmap.items.slice(0, 5).map((item) => (
                <li key={item.skill_id} className="flex items-baseline justify-between gap-3 text-xs">
                  <span className="text-zinc-200">{item.name}</span>
                  <span className="shrink-0 font-mono text-zinc-500">
                    wk {item.start_week}
                    {item.end_week !== item.start_week ? `–${item.end_week}` : ""}
                  </span>
                </li>
              ))}
            </ol>
            <Button variant="outline" size="sm" className="mt-4" onClick={() => onOpen("roadmap")}>
              Open roadmap <ArrowRight />
            </Button>
          </Card>
        ) : (
          <MissingCard title="Roadmap" reason={result.errors.roadmap} />
        )}

        {interview ? (
          <Card className="border-white/[0.07] bg-card/60 p-5">
            <p className="text-sm font-semibold">{interview.questions.length} interview questions</p>
            <p className="mt-3 text-xs leading-relaxed text-zinc-300">
              “{interview.questions[0]?.question}”
            </p>
            <Button size="sm" className="mt-4" onClick={() => onOpen("interview")}>
              Start practising <ArrowRight />
            </Button>
          </Card>
        ) : (
          <MissingCard title="Mock interview" reason={result.errors.interview} />
        )}
      </div>

      <div className="flex flex-wrap gap-2 text-xs text-zinc-500">
        <span>Want to go further?</span>
        <button type="button" className="text-emerald-300 hover:underline" onClick={() => onOpen("copilot")}>
          Ask the copilot
        </button>
        <span>·</span>
        <button type="button" className="text-emerald-300 hover:underline" onClick={() => onOpen("review")}>
          Fix parsed resume fields
        </button>
      </div>
    </div>
  );
}

function FitCard({ fit, onOpen }: { fit: JobFitReport; onOpen: () => void }) {
  const { job, ats, match, review } = fit;
  const applyUrl = job.apply_url || job.source_url || undefined;
  const missing = review?.missing_requirements.slice(0, 3) ?? [];
  return (
    <Card className="flex flex-col border-white/[0.07] bg-card/60 p-5">
      <p className="text-sm font-semibold leading-snug">{job.role}</p>
      <p className="mt-1 text-xs text-zinc-400">
        {job.company} · {job.location}
      </p>
      <div className="mt-4 grid grid-cols-2 gap-3">
        <Score label="ATS" value={ats.total_score} />
        <Score label="Match" value={match.total_score} />
      </div>
      {review ? (
        <p className="mt-4 text-xs leading-relaxed text-zinc-300">{review.fit_summary}</p>
      ) : fit.review_unavailable_reason ? (
        <p className="mt-4 text-xs text-zinc-500">{fit.review_unavailable_reason}</p>
      ) : null}
      {missing.length ? (
        <ul className="mt-3 space-y-1 text-xs text-rose-200/90">
          {missing.map((m) => (
            <li key={m.requirement}>• Missing: {m.requirement}</li>
          ))}
        </ul>
      ) : null}
      <div className="mt-auto flex flex-wrap gap-2 pt-4">
        <Button size="sm" variant="outline" onClick={onOpen}>
          Full report <ArrowRight />
        </Button>
        {applyUrl ? (
          <a
            href={applyUrl}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1 rounded-md px-2 text-xs text-emerald-300 hover:underline"
          >
            Apply <ArrowUpRight className="size-3" />
          </a>
        ) : null}
      </div>
    </Card>
  );
}

function Score({ label, value }: { label: string; value: number }) {
  const tone = value >= 70 ? "bg-emerald-400" : value >= 50 ? "bg-amber-400" : "bg-rose-400";
  return (
    <div>
      <div className="flex items-baseline justify-between text-xs">
        <span className="text-zinc-500">{label}</span>
        <span className="font-semibold text-zinc-100">{value.toFixed(0)}</span>
      </div>
      <div className="mt-1 h-1.5 rounded-full bg-white/[0.06]">
        <div className={cn("h-1.5 rounded-full", tone)} style={{ width: `${Math.min(100, value)}%` }} />
      </div>
    </div>
  );
}

function MissingCard({ title, reason }: { title: string; reason?: string }) {
  return (
    <Card className="border-white/[0.07] bg-card/60 p-5">
      <p className="text-sm font-semibold">{title}</p>
      <p className="mt-2 text-xs text-zinc-500">{reason ?? "Not produced in this run."}</p>
    </Card>
  );
}
