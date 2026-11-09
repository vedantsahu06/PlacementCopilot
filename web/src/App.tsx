import { useMutation, useQuery } from "@tanstack/react-query";
import {
  ArrowUpRight,
  Check,
  Compass,
  Database,
  FileCheck2,
  Github,
  LockKeyhole,
  Route,
  ShieldCheck,
  Target,
  Upload,
  X,
} from "lucide-react";
import { useState } from "react";

import { AtsView, type AtsTarget } from "@/components/ats-view";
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
import { cn } from "@/lib/utils";

const RESUME_KEY = "placement-copilot.resume-id";

type StepId = "upload" | "review" | "ats" | "insights" | "match";

const steps: { id: StepId; label: string; short: string; icon: typeof Upload }[] = [
  { id: "upload", label: "Upload resume", short: "Upload", icon: Upload },
  { id: "review", label: "Review parse", short: "Review", icon: FileCheck2 },
  { id: "ats", label: "ATS report", short: "ATS", icon: ShieldCheck },
  { id: "insights", label: "Role insights", short: "Insights", icon: Compass },
  { id: "match", label: "Job match", short: "Match", icon: Target },
];

export default function App() {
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
      setNotice(`Parsed ${result.resume.filename}. Review the fields before scoring.`);
      setStep("review");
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

  const activeBundle = bundle ?? restoreQuery.data ?? null;
  const roles = rolesQuery.data ?? [];

  const stepComplete: Record<StepId, boolean> = {
    upload: Boolean(activeBundle),
    review: Boolean(activeBundle && activeBundle.parse_version > 1),
    ats: Boolean(atsReport),
    insights: false,
    match: Boolean(matchReport),
  };

  function isLocked(id: StepId): boolean {
    return (id === "review" || id === "ats") && !activeBundle;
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
                Phase 1E
              </Badge>
            </a>

            <div className="flex items-center gap-2">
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
            onContinue={() => go("review")}
          />
        ) : null}

        {step === "review" && activeBundle ? (
          <ReviewView
            key={`${activeBundle.resume.resume_id}:${activeBundle.parse_version}`}
            bundle={activeBundle}
            saving={patchMutation.isPending}
            error={readableError(patchMutation.error)}
            onSave={saveCorrections}
            onContinue={() => go("ats")}
            onReplace={() => go("upload")}
          />
        ) : null}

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
          <p>Placement Copilot · deterministic resume intelligence</p>
          <div className="flex flex-wrap items-center gap-x-5 gap-y-2 font-mono uppercase tracking-wider">
            <span>FastAPI</span>
            <span>React</span>
            <span>MongoDB</span>
            <span>Phase 1E</span>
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
