import { useMutation, useQuery } from "@tanstack/react-query";
import {
  ArrowUpRight,
  Bot,
  Briefcase,
  Check,
  Compass,
  Database,
  FileCheck2,
  Github,
  LockKeyhole,
  LogOut,
  Map as MapIcon,
  MessagesSquare,
  Route,
  ScanSearch,
  ShieldCheck,
  Sparkles,
  Target,
  Upload,
  X,
} from "lucide-react";
import { useRef, useState } from "react";

import { AgentsView } from "@/components/agents-view";
import { AtsView, type AtsTarget } from "@/components/ats-view";
import { CompareView } from "@/components/compare-view";
import { CopilotView } from "@/components/copilot-view";
import { InterviewView } from "@/components/interview-view";
import { JobsView, type InterviewTarget } from "@/components/jobs-view";
import { RoadmapView } from "@/components/roadmap-view";
import { InsightsView } from "@/components/insights-view";
import { MatchView } from "@/components/match-view";
import { ReviewView } from "@/components/review-view";
import { UploadView } from "@/components/upload-view";
import { Badge } from "@/components/ui/badge";
import { buttonVariants } from "@/components/ui/button";
import {
  correctResume,
  getReady,
  getResume,
  getRoles,
  readableError,
  runCareerAgents,
  scoreAts,
  scoreMatch,
  uploadResume,
  type ATSReport,
  type JobSummary,
  type MatchReport,
  type ResumeBundle,
  type ResumeCorrections,
  type RoleFamily,
} from "@/lib/api";
import { emptyRun, type AgentRunOptions, type AgentRunState } from "@/lib/agent-run";
import { logout, type SessionUser } from "@/lib/auth";
import { cn } from "@/lib/utils";

// The last-opened resume ID, remembered per user on this browser (an ID, never content).
const RESUME_KEY_PREFIX = "placement-copilot.resume-id";
// Written by builds before sign-in existed; removed so it cannot leak across accounts.
localStorage.removeItem(RESUME_KEY_PREFIX);

type StepId =
  | "upload"
  | "agents"
  | "compare"
  | "review"
  | "jobs"
  | "ats"
  | "insights"
  | "match"
  | "roadmap"
  | "interview"
  | "copilot";

const steps: { id: StepId; label: string; short: string; icon: typeof Upload }[] = [
  { id: "upload", label: "Upload resume", short: "Upload", icon: Upload },
  { id: "agents", label: "Career agents", short: "Agents", icon: Sparkles },
  { id: "jobs", label: "Live jobs + ATS", short: "Jobs", icon: Briefcase },
  { id: "compare", label: "Compare a JD", short: "Compare", icon: ScanSearch },
  { id: "roadmap", label: "Roadmap", short: "Plan", icon: MapIcon },
  { id: "interview", label: "Mock interview", short: "Interview", icon: MessagesSquare },
  { id: "copilot", label: "Copilot", short: "Copilot", icon: Bot },
  { id: "review", label: "Review parse", short: "Review", icon: FileCheck2 },
  { id: "ats", label: "Role ATS", short: "ATS", icon: ShieldCheck },
  { id: "insights", label: "Role insights", short: "Insights", icon: Compass },
  { id: "match", label: "Saved-job match", short: "Match", icon: Target },
];

export default function App({ user }: { user: SessionUser }) {
  const RESUME_KEY = `${RESUME_KEY_PREFIX}.${user.user_id}`;
  const [step, setStep] = useState<StepId>("upload");
  const [bundle, setBundle] = useState<ResumeBundle | null>(null);
  const [resumeId, setResumeId] = useState<string | null>(() => localStorage.getItem(RESUME_KEY));
  const [notice, setNotice] = useState<string | null>(null);

  const [atsTarget, setAtsTarget] = useState<AtsTarget>({
    family: "backend",
    seniority: "",
    jdId: "",
  });
  const [atsReport, setAtsReport] = useState<ATSReport | null>(null);
  const [matchJob, setMatchJob] = useState<JobSummary | null>(null);
  const [matchReport, setMatchReport] = useState<MatchReport | null>(null);
  const [insightsFamily, setInsightsFamily] = useState<RoleFamily>("backend");
  const [run, setRun] = useState<AgentRunState>(emptyRun);
  const [jobsSelected, setJobsSelected] = useState<string | undefined>(undefined);
  const [interviewTarget, setInterviewTarget] = useState<InterviewTarget | null>(null);

  function prepareInterview(target: InterviewTarget) {
    setInterviewTarget(target);
    go("interview");
  }
  const runAbort = useRef<AbortController | null>(null);

  function startAgents(id: string, options: AgentRunOptions = {}) {
    runAbort.current?.abort();
    const controller = new AbortController();
    runAbort.current = controller;
    setJobsSelected(undefined);
    setRun({ ...emptyRun, running: true, startedAt: Date.now() });
    runCareerAgents(
      { resume_id: id, ...options },
      (event) =>
        setRun((prev) =>
          event.type === "step"
            ? { ...prev, steps: { ...prev.steps, [event.step]: event } }
            : { ...prev, result: event },
        ),
      controller.signal,
    )
      .catch((error: unknown) => {
        if (controller.signal.aborted) return;
        setRun((prev) => ({ ...prev, error: readableError(error) ?? "The agents run failed." }));
      })
      .finally(() => {
        if (runAbort.current !== controller) return;
        setRun((prev) => ({ ...prev, running: false, finishedAt: Date.now() }));
      });
  }

  function updateResult(patch: Partial<NonNullable<AgentRunState["result"]>>) {
    setRun((prev) => (prev.result ? { ...prev, result: { ...prev.result, ...patch } } : prev));
  }

  const ready = useQuery({
    queryKey: ["ready"],
    queryFn: getReady,
    refetchInterval: 30_000,
    retry: 1,
  });
  const rolesQuery = useQuery({
    queryKey: ["roles"],
    queryFn: getRoles,
    staleTime: Number.POSITIVE_INFINITY,
  });
  const restoreQuery = useQuery({
    queryKey: ["resume", resumeId],
    queryFn: () => getResume(resumeId as string),
    enabled: Boolean(resumeId) && !bundle,
    retry: false,
  });

  const uploadMutation = useMutation({
    mutationFn: uploadResume,
    onSuccess: (result) => {
      setBundle(result);
      setResumeId(result.resume.resume_id);
      localStorage.setItem(RESUME_KEY, result.resume.resume_id);
      setAtsReport(null);
      setMatchJob(null);
      setMatchReport(null);
      setNotice(
        `Parsed ${result.resume.filename}. Your agents are on it; fix any parsed field in Review parse.`,
      );
      setStep("agents");
      startAgents(result.resume.resume_id);
    },
  });

  const patchMutation = useMutation({
    mutationFn: ({ id, corrections }: { id: string; corrections: ResumeCorrections }) =>
      correctResume(id, corrections),
    onSuccess: (result) => {
      setBundle(result);
      setNotice(`Corrections saved as parse v${result.parse_version}.`);
    },
  });

  const atsMutation = useMutation({
    mutationFn: scoreAts,
    onSuccess: (report) => {
      setAtsReport(report);
      setNotice(null);
    },
  });

  const matchMutation = useMutation({
    mutationFn: scoreMatch,
    onSuccess: (report) => {
      setMatchReport(report);
      setNotice(null);
    },
  });

  if (restoreQuery.isError && resumeId) {
    // The remembered resume is gone or not this user's: forget it.
    localStorage.removeItem(RESUME_KEY);
    setResumeId(null);
  }

  function selectResume(id: string) {
    if (id === activeBundle?.resume.resume_id) {
      go("agents");
      return;
    }
    runAbort.current?.abort();
    setRun(emptyRun);
    setBundle(null);
    setAtsReport(null);
    setMatchReport(null);
    setResumeId(id);
    localStorage.setItem(RESUME_KEY, id);
    setNotice("Switched to a saved resume. Run the career agents again for fresh results.");
  }

  const activeBundle = bundle ?? restoreQuery.data ?? null;
  const roles = rolesQuery.data ?? [];

  const stepComplete: Record<StepId, boolean> = {
    upload: Boolean(activeBundle),
    agents: Boolean(run.result),
    compare: false,
    review: Boolean(activeBundle && activeBundle.parse_version > 1),
    ats: Boolean(atsReport),
    insights: false,
    match: Boolean(matchReport),
    jobs: false,
    roadmap: false,
    interview: false,
    copilot: false,
  };

  function isLocked(id: StepId): boolean {
    return (id === "review" || id === "ats" || id === "agents") && !activeBundle;
  }

  function go(next: StepId) {
    if (isLocked(next)) {
      return;
    }
    setNotice(null);
    setStep(next);
  }

  function changeAtsTarget(next: AtsTarget) {
    setAtsTarget(next);
    setAtsReport(null);
    atsMutation.reset();
  }

  function selectMatchJob(job: JobSummary | null) {
    setMatchJob(job);
    setMatchReport(null);
    matchMutation.reset();
  }

  function saveCorrections(corrections: ResumeCorrections) {
    if (!activeBundle) {
      return;
    }
    patchMutation.mutate({ id: activeBundle.resume.resume_id, corrections });
  }

  function runAts() {
    if (!activeBundle) {
      return;
    }
    atsMutation.mutate({
      resume_id: activeBundle.resume.resume_id,
      role_family: atsTarget.family,
      seniority: atsTarget.seniority || undefined,
      jd_id: atsTarget.jdId || undefined,
    });
  }

  function runMatch() {
    if (!activeBundle || !matchJob) {
      return;
    }
    matchMutation.mutate({
      resume_id: activeBundle.resume.resume_id,
      jd_id: matchJob.id,
    });
  }

  const storage = ready.data?.storage;
  const readinessBadge = ready.isError
    ? { variant: "danger" as const, label: "API offline" }
    : storage === "mongo"
      ? { variant: "success" as const, label: "MongoDB" }
      : storage === "memory"
        ? { variant: "warning" as const, label: "Demo storage" }
        : { variant: "outline" as const, label: "Checking API" };

  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-50 border-b border-white/[0.06] bg-background/80 backdrop-blur-xl">
        <div className="mx-auto max-w-7xl px-4 sm:px-6">
          <div className="flex h-16 items-center justify-between gap-4">
            <a href="/" className="group flex min-w-0 items-center gap-3">
              <span className="grid size-8 shrink-0 place-items-center rounded-lg border border-emerald-400/20 bg-emerald-400/10 text-emerald-300 transition-colors group-hover:bg-emerald-400/15">
                <Route className="size-4" />
              </span>
              <span className="truncate text-sm font-semibold tracking-tight">
                Placement Copilot
              </span>
              <Badge variant="success" className="hidden sm:inline-flex">
                Multi-agent
              </Badge>
            </a>

            <div className="flex items-center gap-2">
              <span className="hidden max-w-48 truncate text-xs text-zinc-500 md:inline" title={user.email}>
                {user.name || user.email}
              </span>
              <button
                type="button"
                onClick={() => {
                  runAbort.current?.abort();
                  void logout();
                }}
                className={buttonVariants({ variant: "ghost", size: "sm" })}
              >
                <LogOut />
                <span className="hidden sm:inline">Sign out</span>
              </button>
              <Badge variant={readinessBadge.variant} title={storageLabel(ready.data)}>
                <Database className="size-3" />
                <span className="hidden sm:inline">{readinessBadge.label}</span>
              </Badge>
              <a
                href="https://github.com/vedantsahu06/PlacementCopilot"
                target="_blank"
                rel="noreferrer"
                className={buttonVariants({ variant: "ghost", size: "sm" })}
              >
                <Github />
                <span className="hidden md:inline">GitHub</span>
              </a>
              <a
                href="/docs"
                target="_blank"
                rel="noreferrer"
                className={buttonVariants({ variant: "outline", size: "sm" })}
              >
                API docs
                <ArrowUpRight />
              </a>
            </div>
          </div>

          <nav className="flex gap-1 overflow-x-auto pb-2" aria-label="Workflow steps">
            {steps.map(({ id, label, short, icon: Icon }, index) => {
              const locked = isLocked(id);
              const active = step === id;
              const complete = stepComplete[id];
              return (
                <button
                  key={id}
                  type="button"
                  onClick={() => go(id)}
                  disabled={locked}
                  aria-current={active ? "step" : undefined}
                  title={locked ? "Upload a resume first" : label}
                  className={cn(
                    "flex shrink-0 items-center gap-2 rounded-lg px-3 py-2 text-xs font-medium transition-colors",
                    active
                      ? "bg-emerald-400/10 text-emerald-200"
                      : locked
                        ? "cursor-not-allowed text-zinc-700"
                        : "text-zinc-500 hover:bg-white/[0.04] hover:text-zinc-200",
                  )}
                >
                  <span
                    className={cn(
                      "grid size-5 place-items-center rounded-full border font-mono text-[9px]",
                      active
                        ? "border-emerald-400/30 bg-emerald-400/15 text-emerald-300"
                        : complete
                          ? "border-emerald-400/20 bg-emerald-400/10 text-emerald-300"
                          : "border-white/10 bg-white/[0.02] text-zinc-600",
                    )}
                  >
                    {complete ? <Check className="size-3" /> : locked ? <LockKeyhole className="size-2.5" /> : index + 1}
                  </span>
                  <Icon className="size-3.5 sm:hidden" />
                  <span className="hidden sm:inline">{label}</span>
                  <span className="sm:hidden">{short}</span>
                </button>
              );
            })}
          </nav>
        </div>
      </header>

      <main className="mx-auto max-w-7xl px-4 py-8 sm:px-6 sm:py-10">
        {notice ? (
          <div className="mb-6 flex items-start justify-between gap-3 rounded-lg border border-emerald-400/20 bg-emerald-400/[0.06] px-4 py-3 text-sm text-emerald-200">
            <span className="inline-flex items-start gap-2">
              <Check className="mt-0.5 size-4 shrink-0" />
              {notice}
            </span>
            <button
              type="button"
              onClick={() => setNotice(null)}
              className="rounded p-0.5 text-emerald-300/60 transition-colors hover:bg-white/5 hover:text-emerald-200"
              aria-label="Dismiss notification"
            >
              <X className="size-3.5" />
            </button>
          </div>
        ) : null}

        {step === "upload" ? (
          <UploadView
            onUpload={(file) => uploadMutation.mutate(file)}
            uploading={uploadMutation.isPending}
            error={readableError(uploadMutation.error)}
            ready={ready.data}
            readyLoading={ready.isPending}
            savedBundle={activeBundle}
            onContinue={() => go("agents")}
            onSelectResume={selectResume}
          />
        ) : null}

        {step === "review" && activeBundle ? (
          <ReviewView
            key={`${activeBundle.resume.resume_id}:${activeBundle.parse_version}`}
            bundle={activeBundle}
            saving={patchMutation.isPending}
            error={readableError(patchMutation.error)}
            onSave={saveCorrections}
            onContinue={() => go("agents")}
            onReplace={() => go("upload")}
          />
        ) : null}

        {step === "agents" ? (
          <AgentsView
            bundle={activeBundle}
            roles={roles}
            run={run}
            onRun={(options) => activeBundle && startAgents(activeBundle.resume.resume_id, options)}
            onOpenJob={(fit) => {
              setJobsSelected(fit.job.id);
              go("jobs");
            }}
            onOpen={go}
            onUpload={() => go("upload")}
          />
        ) : null}

        {step === "jobs" ? (
          <JobsView
            key={jobsSelected ?? "jobs"}
            bundle={activeBundle}
            roles={roles}
            onUpload={() => go("upload")}
            onPrepare={prepareInterview}
            initial={
              run.result?.search
                ? { search: run.result.search, fits: run.result.fits, selectedId: jobsSelected }
                : undefined
            }
          />
        ) : null}

        {step === "compare" ? (
          <CompareView bundle={activeBundle} onUpload={() => go("upload")} onPrepare={prepareInterview} />
        ) : null}

        {step === "roadmap" ? (
          <RoadmapView
            bundle={activeBundle}
            roles={roles}
            onUpload={() => go("upload")}
            initial={run.result?.roadmap}
            onChange={(roadmap) => updateResult({ roadmap })}
          />
        ) : null}

        {step === "interview" ? (
          <InterviewView
            bundle={activeBundle}
            roles={roles}
            onUpload={() => go("upload")}
            initial={run.result?.interview}
            onChange={(interview) => updateResult({ interview })}
            target={interviewTarget}
            onClearTarget={() => setInterviewTarget(null)}
          />
        ) : null}

        {step === "copilot" ? <CopilotView bundle={activeBundle} /> : null}

        {step === "ats" ? (
          <AtsView
            bundle={activeBundle}
            roles={roles}
            target={atsTarget}
            onTargetChange={changeAtsTarget}
            report={atsReport}
            running={atsMutation.isPending}
            error={readableError(atsMutation.error)}
            onRun={runAts}
            onUpload={() => go("upload")}
          />
        ) : null}

        {step === "insights" ? (
          <InsightsView
            roles={roles}
            rolesLoading={rolesQuery.isPending}
            family={insightsFamily}
            onFamilyChange={setInsightsFamily}
            onMatchJob={(job) => {
              selectMatchJob(job);
              go("match");
            }}
          />
        ) : null}

        {step === "match" ? (
          <MatchView
            bundle={activeBundle}
            roles={roles}
            selectedJob={matchJob}
            onSelectJob={selectMatchJob}
            report={matchReport}
            running={matchMutation.isPending}
            error={readableError(matchMutation.error)}
            onRun={runMatch}
            onBrowseRoles={() => go("insights")}
            onUpload={() => go("upload")}
          />
        ) : null}
      </main>

      <footer className="border-t border-white/[0.06]">
        <div className="mx-auto flex max-w-7xl flex-col gap-3 px-4 py-7 text-[11px] text-zinc-500 sm:flex-row sm:items-center sm:justify-between sm:px-6">
          <p>Placement Copilot · rule-based scores, AI explanations, approval before changes</p>
          <div className="flex flex-wrap items-center gap-x-5 gap-y-2 font-mono uppercase tracking-wider">
            <span>FastAPI</span>
            <span>React</span>
            <span>LangGraph</span>
            <span>MongoDB</span>
          </div>
        </div>
      </footer>
    </div>
  );
}

function storageLabel(
  ready:
    | {
        storage: string;
        persistent: boolean;
      }
    | undefined,
): string {
  if (!ready) {
    return "Checking workspace storage";
  }
  return ready.persistent
    ? "MongoDB Atlas · persistent workspace"
    : "Ephemeral demo store · data resets on restart";
}
