import { useMutation } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowUpRight,
  Building2,
  Globe2,
  Loader2,
  MapPin,
  Search,
  Sparkles,
  Upload,
  MessagesSquare,
} from "lucide-react";
import { useState } from "react";

import { Field, SectionHeading, Select, TextInput } from "@/components/form-controls";
import { ScoreRing } from "@/components/score-ring";
import { SkillChip } from "@/components/skill-chip";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  jobFit,
  readableError,
  searchJobs,
  type DatePosted,
  type JobFitReport,
  type JobSearchResult,
  type JobSummary,
  type ResumeBundle,
  type RoleFamily,
  type RoleSummary,
} from "@/lib/api";
import { cn } from "@/lib/utils";

export function JobsView({
  bundle,
  roles,
  onUpload,
  initial,
  onPrepare,
}: {
  bundle: ResumeBundle | null;
  roles: RoleSummary[];
  onUpload: () => void;
  /** Start a mock interview aimed at one posting. */
  onPrepare?: (target: InterviewTarget) => void;
  /** Results from the career agents run, shown until the user searches again. */
  initial?: { search: JobSearchResult; fits: JobFitReport[]; selectedId?: string };
}) {
  const [text, setText] = useState(initial?.search.query.split(" in ")[0] ?? "python backend developer");
  const [location, setLocation] = useState("");
  const [family, setFamily] = useState<RoleFamily | "">("");
  const [remote, setRemote] = useState(false);
  const [datePosted, setDatePosted] = useState<DatePosted>("month");
  const [selected, setSelected] = useState<JobSummary | null>(
    () => initial?.search.jobs.find((job) => job.id === initial.selectedId) ?? null,
  );

  const search = useMutation({ mutationFn: searchJobs });
  const fit = useMutation({ mutationFn: jobFit });

  function runSearch(event: React.FormEvent) {
    event.preventDefault();
    setSelected(null);
    fit.reset();
    search.mutate({
      text,
      location: location || undefined,
      role_family: family || undefined,
      remote_only: remote,
      date_posted: datePosted,
      limit: 10,
    });
  }

  const agentFit = (job: JobSummary | null) =>
    job ? initial?.fits.find((report) => report.job.id === job.id) : undefined;

  function checkFit(job: JobSummary) {
    setSelected(job);
    if (!bundle) return;
    if (agentFit(job)) {
      fit.reset(); // already scored and reviewed by the agents
      return;
    }
    fit.mutate({ resume_id: bundle.resume.resume_id, jd_id: job.id });
  }

  const result = search.data ?? initial?.search;
  const report = fit.data ?? agentFit(selected);

  return (
    <div className="space-y-6">
      <SectionHeading
        eyebrow="Live job search"
        title="Find current openings and check your fit"
        description="Postings are fetched from job boards in real time. Pick one to run the rule-based ATS and match scores plus an AI review that reads the actual posting."
      />

      <Card className="border-white/[0.07] bg-card/60 p-5">
        <form onSubmit={runSearch} className="grid gap-4 md:grid-cols-12">
          <Field label="Role or keywords" className="md:col-span-4">
            <TextInput value={text} onChange={(e) => setText(e.target.value)} required maxLength={120} />
          </Field>
          <Field label="Location" className="md:col-span-3">
            <TextInput
              value={location}
              onChange={(e) => setLocation(e.target.value)}
              placeholder="e.g. Bengaluru"
              maxLength={80}
            />
          </Field>
          <Field label="Role family" className="md:col-span-2">
            <Select value={family} onChange={(e) => setFamily(e.target.value as RoleFamily | "")}>
              <option value="">Any</option>
              {roles.map((role) => (
                <option key={role.role_family} value={role.role_family}>
                  {role.label}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="Posted" className="md:col-span-2">
            <Select value={datePosted} onChange={(e) => setDatePosted(e.target.value as DatePosted)}>
              <option value="today">Today</option>
              <option value="3days">3 days</option>
              <option value="week">This week</option>
              <option value="month">This month</option>
              <option value="all">Any time</option>
            </Select>
          </Field>
          <div className="flex items-end md:col-span-1">
            <Button type="submit" className="w-full" disabled={search.isPending}>
              {search.isPending ? <Loader2 className="animate-spin" /> : <Search />}
            </Button>
          </div>
          <label className="flex items-center gap-2 text-xs text-zinc-400 md:col-span-12">
            <input type="checkbox" checked={remote} onChange={(e) => setRemote(e.target.checked)} />
            Remote only
          </label>
        </form>
      </Card>

      {search.error ? <ErrorNote message={readableError(search.error)} /> : null}

      {result ? (
        <div className="grid gap-6 lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
          <div className="space-y-3">
            <div className="flex flex-wrap items-center gap-2 text-xs text-zinc-500">
              <Badge variant={result.source === "live" ? "success" : "warning"}>
                <Globe2 className="size-3" />
                {result.source === "live" ? "Live postings" : "Saved snapshot"}
              </Badge>
              {result.cached ? <Badge variant="outline">cached</Badge> : null}
              {result.sources?.company_pages ? (
                <Badge variant="outline">{result.sources.company_pages} from company career pages</Badge>
              ) : null}
              <span>{result.jobs.length} results</span>
              {result.skipped ? <span>· {result.skipped} unusable postings skipped</span> : null}
            </div>
            {result.note ? (
              <div className="rounded-lg border border-amber-400/20 bg-amber-400/[0.06] px-3 py-2 text-xs text-amber-200">
                {result.note}
              </div>
            ) : null}
            {result.fallback_reason ? (
              <div className="rounded-lg border border-amber-400/20 bg-amber-400/[0.06] px-3 py-2 text-xs text-amber-200">
                {result.fallback_reason}
              </div>
            ) : null}
            {result.jobs.length === 0 ? (
              <p className="text-sm text-zinc-500">No postings found. Try broader keywords.</p>
            ) : null}
            {result.jobs.map((job) => (
              <button
                key={job.id}
                type="button"
                onClick={() => checkFit(job)}
                className={cn(
                  "w-full rounded-xl border p-4 text-left transition-colors",
                  selected?.id === job.id
                    ? "border-emerald-400/30 bg-emerald-400/[0.05]"
                    : "border-white/[0.07] bg-card/50 hover:border-white/15",
                )}
              >
                <p className="text-sm font-semibold">
                  {job.role}
                  {job.source === "company" ? (
                    <Badge variant="success" className="ml-2 align-middle">
                      Official career page
                    </Badge>
                  ) : null}
                </p>
                <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-zinc-400">
                  <span className="inline-flex items-center gap-1">
                    <Building2 className="size-3" />
                    {job.company}
                  </span>
                  <span className="inline-flex items-center gap-1">
                    <MapPin className="size-3" />
                    {job.location}
                  </span>
                  <span>{job.work_mode}</span>
                  {job.publisher ? <span>via {job.publisher}</span> : null}
                </p>
                <div className="mt-2 flex flex-wrap gap-1">
                  {job.required_skills.slice(0, 6).map((skill) => (
                    <SkillChip key={skill} id={skill} />
                  ))}
                </div>
              </button>
            ))}
          </div>

          <div>
            {!selected ? (
              <EmptyPanel text="Select a posting to check your fit." />
            ) : !bundle ? (
              <Card className="border-white/[0.07] bg-card/60 p-6 text-sm">
                <p>Upload a resume to check your fit for this posting.</p>
                <Button className="mt-4" onClick={onUpload}>
                  <Upload /> Upload resume
                </Button>
              </Card>
            ) : fit.isPending ? (
              <EmptyPanel text="Scoring your resume and reading the posting…" loading />
            ) : fit.error ? (
              <ErrorNote message={readableError(fit.error)} />
            ) : report ? (
              <FitReport report={report} onPrepare={onPrepare} />
            ) : null}
          </div>
        </div>
      ) : null}
    </div>
  );
}

export interface InterviewTarget {
  jdId: string;
  label: string;
}

export function FitReport({
  report,
  onPrepare,
}: {
  report: JobFitReport;
  onPrepare?: (target: InterviewTarget) => void;
}) {
  const { job, ats, match, review } = report;
  const applyUrl = job.apply_url || job.source_url || undefined;
  return (
    <div className="space-y-4">
      <Card className="border-white/[0.07] bg-card/60 p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <p className="text-base font-semibold">{job.role}</p>
            <p className="text-xs text-zinc-400">
              {job.company} · {job.location}
            </p>
          </div>
          {applyUrl ? (
            <a
              href={applyUrl}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1 text-xs text-emerald-300 hover:underline"
            >
              View / apply <ArrowUpRight className="size-3" />
            </a>
          ) : null}
        </div>
        {onPrepare ? (
          <Button
            size="sm"
            variant="outline"
            className="mt-3"
            onClick={() => onPrepare({ jdId: job.id, label: `${job.role} at ${job.company}` })}
          >
            <MessagesSquare /> Prepare an interview for this job
          </Button>
        ) : null}
        <div className="mt-6 flex flex-wrap justify-around gap-6">
          <ScoreRing score={ats.total_score} label="ATS score" size={128} />
          <ScoreRing score={match.total_score} label="Match" size={128} />
        </div>
        <p className="mt-6 text-[11px] text-zinc-500">
          Scores are rule-based and repeatable: skills from the resume and posting are mapped
          to a fixed skill list and weighted.
        </p>
        <div className="mt-4 grid gap-4 sm:grid-cols-2">
          <SkillList title="Matched skills" ids={match.matched_skills} tone="matched" />
          <SkillList title="Missing required" ids={match.missing_required_skills} tone="missing" />
        </div>
      </Card>

      <CompanyPanel report={report} />

      <Card className="border-white/[0.07] bg-card/60 p-5">
        <p className="flex items-center gap-2 text-sm font-semibold">
          <Sparkles className="size-4 text-emerald-300" /> AI review of this posting
        </p>
        {!review ? (
          <p className="mt-3 text-sm text-zinc-400">
            {report.review_unavailable_reason ?? "No AI review available."}
          </p>
        ) : (
          <div className="mt-3 space-y-5 text-sm">
            {review.fit_summary ? <p className="leading-6 text-zinc-300">{review.fit_summary}</p> : null}
            {review.semantic_matches.length ? (
              <Section title="Requirements you meet (in other words)">
                {review.semantic_matches.map((item) => (
                  <li key={item.requirement}>
                    <span className="text-zinc-200">{item.requirement}</span>
                    <span className="mt-0.5 block text-xs text-zinc-500">
                      Your resume: “{item.resume_evidence}”
                    </span>
                  </li>
                ))}
              </Section>
            ) : null}
            {review.missing_requirements.length ? (
              <Section title="Not shown on your resume">
                {review.missing_requirements.map((item) => (
                  <li key={item.requirement}>
                    <span className="text-zinc-200">{item.requirement}</span>{" "}
                    <Badge variant={item.importance === "must_have" ? "danger" : "outline"}>
                      {item.importance === "must_have" ? "must have" : "nice to have"}
                    </Badge>
                    {item.suggestion ? (
                      <span className="mt-0.5 block text-xs text-zinc-500">{item.suggestion}</span>
                    ) : null}
                  </li>
                ))}
              </Section>
            ) : null}
            {review.advice.length ? (
              <Section title="Advice">
                {review.advice.map((line) => (
                  <li key={line} className="text-zinc-300">
                    {line}
                  </li>
                ))}
              </Section>
            ) : null}
            {review.keywords_to_add_if_true.length ? (
              <div>
                <p className="mb-2 font-mono text-[10px] uppercase tracking-[0.16em] text-zinc-500">
                  Posting keywords — add only if you genuinely have the experience
                </p>
                <div className="flex flex-wrap gap-1.5">
                  {review.keywords_to_add_if_true.map((word) => (
                    <Badge key={word} variant="outline">
                      {word}
                    </Badge>
                  ))}
                </div>
              </div>
            ) : null}
            {review.dropped_items ? (
              <p className="text-[11px] text-zinc-600">
                {review.dropped_items} AI claim(s) were removed because they could not be found
                in your resume or the posting.
              </p>
            ) : null}
          </div>
        )}
      </Card>
    </div>
  );
}

function CompanyPanel({ report }: { report: JobFitReport }) {
  const profile = report.company;
  if (!profile) {
    return report.company_unavailable_reason ? (
      <Card className="border-white/[0.07] bg-card/60 p-5 text-xs text-zinc-500">
        <p className="mb-1 flex items-center gap-2 text-sm font-semibold text-zinc-200">
          <Building2 className="size-4 text-zinc-400" /> {report.job.company}
        </p>
        {report.company_unavailable_reason}
      </Card>
    ) : null;
  }
  const lacking = profile.skills.filter((s) => !s.you_have);
  return (
    <Card className="border-white/[0.07] bg-card/60 p-5">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <p className="flex items-center gap-2 text-sm font-semibold">
          <Building2 className="size-4 text-emerald-300" /> What {profile.company} asks for across its roles
        </p>
        {profile.board_url ? (
          <a
            href={profile.board_url}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1 text-xs text-emerald-300 hover:underline"
          >
            Career page <ArrowUpRight className="size-3" />
          </a>
        ) : null}
      </div>
      <p className="mt-1 text-xs text-zinc-500">
        From {profile.analyzed_roles} other open {report.job.role_family.replace("_", " ")} role
        {profile.analyzed_roles === 1 ? "" : "s"}
        {profile.source === "career_page" ? " on its official career page" : " found on job boards"} (
        {profile.open_roles} openings in total). Skills that recur across roles matter beyond this one
        posting.
      </p>
      <ul className="mt-4 space-y-2">
        {profile.skills.map((skill) => (
          <li key={skill.skill_id} className="flex items-center gap-3 text-xs">
            <span className={cn("w-36 shrink-0", skill.you_have ? "text-zinc-300" : "text-rose-200")}>
              {skill.name}
            </span>
            <div className="h-1.5 flex-1 rounded-full bg-white/[0.06]">
              <div
                className={cn("h-1.5 rounded-full", skill.you_have ? "bg-emerald-400" : "bg-rose-400")}
                style={{ width: `${Math.round(skill.share * 100)}%` }}
              />
            </div>
            <span className="w-24 shrink-0 text-right text-zinc-500">
              {Math.round(skill.share * 100)}% · {skill.you_have ? "on resume" : "missing"}
            </span>
          </li>
        ))}
      </ul>
      {lacking.length ? (
        <p className="mt-4 text-xs text-zinc-400">
          Focus first on {lacking.slice(0, 3).map((s) => s.name).join(", ")}: {profile.company} keeps asking
          for {lacking.length === 1 ? "it" : "them"}, and your resume doesn't show {lacking.length === 1 ? "it" : "them"}.
        </p>
      ) : null}
      {profile.similar_roles.length ? (
        <div className="mt-4">
          <p className="mb-1.5 font-mono text-[10px] uppercase tracking-[0.16em] text-zinc-500">Other roles analyzed</p>
          <ul className="space-y-1 text-xs">
            {profile.similar_roles.map((role) => (
              <li key={`${role.title}-${role.location}`} className="text-zinc-400">
                {role.url ? (
                  <a href={role.url} target="_blank" rel="noreferrer" className="hover:text-emerald-300">
                    {role.title}
                  </a>
                ) : (
                  role.title
                )}{" "}
                <span className="text-zinc-600">· {role.location}</span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </Card>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div>
      <p className="mb-2 font-mono text-[10px] uppercase tracking-[0.16em] text-zinc-500">{title}</p>
      <ul className="space-y-2">{children}</ul>
    </div>
  );
}

function SkillList({ title, ids, tone }: { title: string; ids: string[]; tone: "matched" | "missing" }) {
  return (
    <div>
      <p className="mb-2 font-mono text-[10px] uppercase tracking-[0.16em] text-zinc-500">{title}</p>
      {ids.length ? (
        <div className="flex flex-wrap gap-1">
          {ids.map((id) => (
            <SkillChip key={id} id={id} tone={tone} />
          ))}
        </div>
      ) : (
        <p className="text-xs text-zinc-600">None</p>
      )}
    </div>
  );
}

export function EmptyPanel({ text, loading = false }: { text: string; loading?: boolean }) {
  return (
    <div className="flex min-h-48 items-center justify-center gap-2 rounded-xl border border-dashed border-white/10 p-6 text-sm text-zinc-500">
      {loading ? <Loader2 className="size-4 animate-spin" /> : null}
      {text}
    </div>
  );
}

export function ErrorNote({ message }: { message: string | null }) {
  if (!message) return null;
  return (
    <div className="flex items-start gap-2 rounded-lg border border-rose-400/20 bg-rose-400/[0.06] px-4 py-3 text-sm text-rose-200">
      <AlertTriangle className="mt-0.5 size-4 shrink-0" />
      {message}
    </div>
  );
}
