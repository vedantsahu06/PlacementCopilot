import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { History, Loader2, MessageSquareText, Play, Send, Target, Upload, X } from "lucide-react";
import { useState } from "react";

import { EmptyPanel, ErrorNote, type InterviewTarget } from "@/components/jobs-view";
import { Field, SectionHeading, Select, TextArea } from "@/components/form-controls";
import { ScoreBar } from "@/components/score-bar";
import { ScoreRing } from "@/components/score-ring";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  answerInterview,
  getInterview,
  listInterviews,
  readableError,
  startInterview,
  type AnswerEvaluation,
  type InterviewSession,
  type InterviewSummary,
  type ResumeBundle,
  type RoleFamily,
  type RoleSummary,
  type Seniority,
} from "@/lib/api";

export function InterviewView({
  bundle,
  roles,
  onUpload,
  initial,
  onChange,
  target,
  onClearTarget,
}: {
  bundle: ResumeBundle | null;
  roles: RoleSummary[];
  onUpload: () => void;
  initial?: InterviewSession | null;
  onChange?: (session: InterviewSession) => void;
  /** A posting chosen on the Jobs or Compare screen to prepare for. */
  target?: InterviewTarget | null;
  onClearTarget?: () => void;
}) {
  const queryClient = useQueryClient();
  const [family, setFamily] = useState<RoleFamily>(initial?.role_family ?? "backend");
  const [seniority, setSeniority] = useState<Seniority | "">(initial?.seniority ?? "junior");
  const [count, setCount] = useState(initial?.questions.length ?? 5);
  const [session, setSession] = useState<InterviewSession | null>(initial ?? null);
  const [answer, setAnswer] = useState("");
  const [lastEvaluation, setLastEvaluation] = useState<AnswerEvaluation | null>(null);

  const start = useMutation({
    mutationFn: startInterview,
    onSuccess: (result) => {
      setSession(result);
      onChange?.(result);
      setLastEvaluation(null);
      setAnswer("");
      void queryClient.invalidateQueries({ queryKey: ["interviews"] });
    },
  });
  const resumeId = bundle?.resume.resume_id;
  const history = useQuery({
    queryKey: ["interviews", resumeId],
    queryFn: () => listInterviews(resumeId),
    enabled: Boolean(resumeId),
  });
  const reopen = useMutation({
    mutationFn: getInterview,
    onSuccess: (result) => {
      setSession(result);
      onChange?.(result);
      setLastEvaluation(null);
      setAnswer("");
    },
  });
  const submit = useMutation({
    mutationFn: ({ sid, qid, text }: { sid: string; qid: string; text: string }) =>
      answerInterview(sid, qid, text),
    onSuccess: (result) => {
      setSession(result.session);
      onChange?.(result.session);
      setLastEvaluation(result.evaluation);
      setAnswer("");
      void queryClient.invalidateQueries({ queryKey: ["interviews"] });
    },
  });

  if (!bundle) {
    return (
      <Card className="border-white/[0.07] bg-card/60 p-6 text-sm">
        <p>Upload a resume first: questions are based on your projects and skill gaps.</p>
        <Button className="mt-4" onClick={onUpload}>
          <Upload /> Upload resume
        </Button>
      </Card>
    );
  }

  const answered = new Set(session?.evaluations.map((e) => e.question_id) ?? []);
  const current = session?.questions.find((q) => !answered.has(q.question_id)) ?? null;
  const done = session !== null && current === null;
  const average =
    session && session.evaluations.length
      ? session.evaluations.reduce((sum, e) => sum + e.score, 0) / session.evaluations.length
      : null;

  return (
    <div className="space-y-6">
      <SectionHeading
        eyebrow="Mock interview"
        title="Practice with questions about your resume"
        description="Questions come from your projects and the skills the role needs. Each answer is graded on a fixed rubric: correctness, completeness, clarity, and problem solving."
      />

      <Card className="border-white/[0.07] bg-card/60 p-5">
        <form
          className="grid gap-4 md:grid-cols-4"
          onSubmit={(event) => {
            event.preventDefault();
            start.mutate(
              target
                ? { resume_id: bundle.resume.resume_id, jd_id: target.jdId, count }
                : {
                    resume_id: bundle.resume.resume_id,
                    role_family: family,
                    seniority: seniority || undefined,
                    count,
                  },
            );
          }}
        >
          {target ? (
            <div className="flex items-start justify-between gap-2 rounded-lg border border-emerald-400/20 bg-emerald-400/[0.05] px-3 py-2 text-sm md:col-span-2">
              <span className="flex items-start gap-2">
                <Target className="mt-0.5 size-4 shrink-0 text-emerald-300" />
                <span>
                  Preparing for <span className="text-emerald-100">{target.label}</span>
                  <span className="block text-xs text-zinc-500">
                    Questions focus on what this posting requires.
                  </span>
                </span>
              </span>
              <button
                type="button"
                onClick={onClearTarget}
                className="rounded p-1 text-zinc-500 hover:bg-white/5 hover:text-zinc-200"
                aria-label="Interview for a role instead"
              >
                <X className="size-3.5" />
              </button>
            </div>
          ) : null}
          {target ? null : (
          <Field label="Role">
            <Select value={family} onChange={(e) => setFamily(e.target.value as RoleFamily)}>
              {roles.map((role) => (
                <option key={role.role_family} value={role.role_family}>
                  {role.label}
                </option>
              ))}
            </Select>
          </Field>
          )}
          {target ? null : (
          <Field label="Seniority">
            <Select value={seniority} onChange={(e) => setSeniority(e.target.value as Seniority | "")}>
              <option value="">Any</option>
              <option value="junior">Junior</option>
              <option value="mid">Mid</option>
              <option value="senior">Senior</option>
            </Select>
          </Field>
          )}
          <Field label="Questions">
            <Select value={count} onChange={(e) => setCount(Number(e.target.value))}>
              {[3, 5, 8, 10].map((n) => (
                <option key={n} value={n}>
                  {n}
                </option>
              ))}
            </Select>
          </Field>
          <div className="flex items-end">
            <Button type="submit" className="w-full" disabled={start.isPending}>
              {start.isPending ? <Loader2 className="animate-spin" /> : <Play />}
              {session ? "New interview" : "Start"}
            </Button>
          </div>
        </form>
      </Card>

      <ErrorNote
        message={
          readableError(start.error) ?? readableError(submit.error) ?? readableError(reopen.error)
        }
      />
      {start.isPending ? <EmptyPanel text="Preparing questions from your resume…" loading /> : null}

      {lastEvaluation ? <EvaluationCard evaluation={lastEvaluation} /> : null}

      {session && current && !start.isPending ? (
        <Card className="border-white/[0.07] bg-card/60 p-5">
          <div className="flex flex-wrap items-center gap-2 text-xs text-zinc-500">
            <span>
              Question {answered.size + 1} of {session.questions.length}
            </span>
            <Badge variant="outline">{current.category.replace("_", " ")}</Badge>
            <Badge variant="outline">{current.difficulty}</Badge>
            {current.project_name ? <Badge variant="outline">{current.project_name}</Badge> : null}
          </div>
          <p className="mt-3 flex gap-2 text-base font-medium leading-7">
            <MessageSquareText className="mt-1 size-4 shrink-0 text-emerald-300" />
            {current.question}
          </p>
          <p className="mt-1 text-xs text-zinc-500">{current.why_relevant}</p>
          <form
            className="mt-4 space-y-3"
            onSubmit={(event) => {
              event.preventDefault();
              if (!session.session_id) return;
              submit.mutate({ sid: session.session_id, qid: current.question_id, text: answer });
            }}
          >
            <TextArea
              value={answer}
              onChange={(e) => setAnswer(e.target.value)}
              placeholder="Type your answer as you would say it in the interview…"
              rows={7}
              maxLength={6000}
              required
            />
            <Button type="submit" disabled={submit.isPending || answer.trim().length === 0}>
              {submit.isPending ? <Loader2 className="animate-spin" /> : <Send />}
              Submit answer
            </Button>
          </form>
        </Card>
      ) : null}

      {done && average !== null ? (
        <Card className="flex flex-wrap items-center gap-6 border-white/[0.07] bg-card/60 p-5">
          <ScoreRing score={average} label="Average" size={120} />
          <div className="text-sm text-zinc-300">
            <p className="font-semibold">Interview complete</p>
            <p className="mt-1 text-zinc-400">
              You answered {session?.evaluations.length} questions. Review the feedback above,
              then start a new interview to practise again.
            </p>
          </div>
        </Card>
      ) : null}
      <InterviewHistory
        items={history.data ?? []}
        loading={history.isPending}
        error={readableError(history.error)}
        activeId={session?.session_id ?? null}
        onOpen={(id) => reopen.mutate(id)}
      />
    </div>
  );
}

function EvaluationCard({ evaluation }: { evaluation: AnswerEvaluation }) {
  const rubric = evaluation.rubric;
  return (
    <Card className="border-white/[0.07] bg-card/60 p-5">
      <div className="flex flex-wrap items-start gap-6">
        <ScoreRing score={evaluation.score} label="Answer" size={112} />
        <div className="min-w-56 flex-1 space-y-3">
          <ScoreBar label="Correctness" score={rubric.correctness * 20} />
          <ScoreBar label="Completeness" score={rubric.completeness * 20} />
          <ScoreBar label="Clarity" score={rubric.clarity * 20} />
          <ScoreBar label="Problem solving" score={rubric.problem_solving * 20} />
        </div>
      </div>
      <div className="mt-5 grid gap-4 text-sm md:grid-cols-3">
        <Bullets title="Strengths" items={evaluation.strengths} />
        <Bullets title="Missing concepts" items={evaluation.missing_concepts} />
        <Bullets title="Improve by" items={evaluation.improvements} />
      </div>
      {evaluation.follow_up_question ? (
        <p className="mt-4 text-xs text-zinc-500">Possible follow-up: {evaluation.follow_up_question}</p>
      ) : null}
    </Card>
  );
}

function Bullets({ title, items }: { title: string; items: string[] }) {
  return (
    <div>
      <p className="mb-1.5 font-mono text-[10px] uppercase tracking-[0.16em] text-zinc-500">{title}</p>
      {items.length ? (
        <ul className="list-disc space-y-1 pl-4 text-zinc-300">
          {items.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      ) : (
        <p className="text-xs text-zinc-600">—</p>
      )}
    </div>
  );
}

function InterviewHistory({
  items,
  loading,
  error,
  activeId,
  onOpen,
}: {
  items: InterviewSummary[];
  loading: boolean;
  error: string | null;
  activeId: string | null;
  onOpen: (sessionId: string) => void;
}) {
  return (
    <Card className="border-white/[0.07] bg-card/60 p-5">
      <p className="flex items-center gap-2 text-sm font-semibold">
        <History className="size-4 text-emerald-300" /> Past interviews
      </p>
      {loading ? (
        <p className="mt-3 text-xs text-zinc-500">Loading…</p>
      ) : error ? (
        <p className="mt-3 text-xs text-rose-300">{error}</p>
      ) : items.length === 0 ? (
        <p className="mt-3 text-xs text-zinc-500">No interviews for this resume yet.</p>
      ) : (
        <ul className="mt-3 divide-y divide-white/[0.05]">
          {items.map((item) => (
            <li key={item.session_id}>
              <button
                type="button"
                onClick={() => onOpen(item.session_id)}
                aria-current={item.session_id === activeId ? "true" : undefined}
                className="flex w-full items-center justify-between gap-3 py-2 text-left text-sm hover:text-emerald-200"
              >
                <span className="min-w-0">
                  <span className="block truncate">
                    {item.target_label ?? item.role_family.replaceAll("_", " ")}
                  </span>
                  <span className="text-[11px] text-zinc-500">
                    {new Date(item.created_at).toLocaleDateString()} · {item.answered}/
                    {item.questions} answered
                  </span>
                </span>
                {item.average_score !== null ? (
                  <Badge variant="outline">{Math.round(item.average_score)}</Badge>
                ) : null}
              </button>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
