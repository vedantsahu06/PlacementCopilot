import {
  AlertTriangle,
  ArrowRight,
  Award,
  BadgeCheck,
  BookOpen,
  BriefcaseBusiness,
  ExternalLink,
  FolderGit2,
  Link2,
  Loader2,
  Plus,
  Save,
  Sparkles,
  Trophy,
  Upload,
} from "lucide-react";
import { useState } from "react";

import { Field, SectionHeading, TextArea, TextInput } from "@/components/form-controls";
import { ScoreRing } from "@/components/score-ring";
import { SkillChip } from "@/components/skill-chip";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import type {
  DateRange,
  ResumeBullet,
  ResumeBundle,
  ResumeCorrections,
} from "@/lib/api";
import { skillLabel } from "@/lib/skills";

const COMMON_SKILL_IDS = [
  "python",
  "javascript",
  "typescript",
  "java",
  "sql",
  "fastapi",
  "django",
  "react",
  "nodejs",
  "postgresql",
  "mongodb",
  "redis",
  "docker",
  "kubernetes",
  "aws",
  "gcp",
  "git",
  "github_actions",
  "ci_cd",
  "rest",
  "graphql",
  "pytorch",
  "pandas",
  "numpy",
  "langchain",
  "langgraph",
];

interface ReviewViewProps {
  bundle: ResumeBundle;
  saving: boolean;
  error: string | null;
  onSave: (corrections: ResumeCorrections) => void;
  onContinue: () => void;
  onReplace: () => void;
}

function humanize(value: string): string {
  return value
    .split("_")
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(" ");
}

function dateText(range: DateRange): string {
  if (range.raw) {
    return range.raw;
  }
  const parts = [range.start, range.end].filter(Boolean);
  return parts.length > 0 ? parts.join(" – ") : "";
}

function warningLabel(code: string): string {
  if (code.startsWith("MISSING_SECTION:")) {
    return `Missing ${code.split(":")[1]} section`;
  }
  return humanize(code.toLowerCase());
}

function BulletLine({ bullet }: { bullet: ResumeBullet }) {
  return (
    <li className="flex gap-2 text-xs leading-5 text-zinc-400">
      <span className="mt-2 size-1 shrink-0 rounded-full bg-zinc-600" />
      <span>
        {bullet.text}
        {bullet.has_metric ? (
          <span className="ml-1.5 rounded border border-emerald-400/15 bg-emerald-400/[0.06] px-1 py-0.5 font-mono text-[9px] uppercase tracking-wider text-emerald-300/80">
            metric
          </span>
        ) : null}
      </span>
    </li>
  );
}

function CountTile({ value, label }: { value: number; label: string }) {
  return (
    <div className="rounded-lg border border-white/[0.06] bg-black/15 px-3 py-2.5">
      <p className="font-mono text-lg font-semibold tabular-nums text-zinc-100">{value}</p>
      <p className="mt-0.5 text-[10px] uppercase tracking-wider text-zinc-500">{label}</p>
    </div>
  );
}

export function ReviewView({
  bundle,
  saving,
  error,
  onSave,
  onContinue,
  onReplace,
}: ReviewViewProps) {
  const { parse, resume, parse_version: parseVersion } = bundle;
  const [contact, setContact] = useState({
    name: parse.contact.name ?? "",
    email: parse.contact.email ?? "",
    phone: parse.contact.phone ?? "",
    location: parse.contact.location ?? "",
  });
  const [summary, setSummary] = useState(parse.summary ?? "");
  const [skillIds, setSkillIds] = useState(parse.skills.map((skill) => skill.skill_id));
  const [newSkill, setNewSkill] = useState("");
  const [markReviewed, setMarkReviewed] = useState(true);
  const [skillError, setSkillError] = useState<string | null>(null);

  const confidence = Math.round(parse.confidence * 100);

  function addSkill() {
    const id = newSkill.trim().toLowerCase().replaceAll(" ", "_");
    if (!id) {
      return;
    }
    if (skillIds.includes(id)) {
      setSkillError(`${skillLabel(id)} is already in the list.`);
      return;
    }
    setSkillIds((current) => [...current, id]);
    setNewSkill("");
    setSkillError(null);
  }

  function save() {
    onSave({
      contact: {
        name: contact.name.trim() || null,
        email: contact.email.trim() || null,
        phone: contact.phone.trim() || null,
        location: contact.location.trim() || null,
      },
      summary: summary.trim() || null,
      skill_ids: skillIds,
      mark_reviewed: markReviewed,
    });
  }

  return (
    <div className="animate-rise space-y-6">
      <SectionHeading
        eyebrow="Step 02 · Parse review"
        title="Check the facts before the scores."
        description="Everything in the ATS and match reports comes from this structured parse. Fix identity fields, the summary, and the skill list; every save creates a new parse version."
        action={
          <Button type="button" variant="outline" size="sm" onClick={onReplace}>
            <Upload />
            Upload another
          </Button>
        }
      />

      <Card className="border-white/[0.07] bg-card/60 p-5 backdrop-blur-sm">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex min-w-0 items-start gap-3">
            <div className="grid size-11 shrink-0 place-items-center rounded-xl border border-emerald-400/20 bg-emerald-400/10 text-emerald-300">
              <BookOpen className="size-5" />
            </div>
            <div className="min-w-0">
              <p className="truncate text-base font-semibold">{resume.filename}</p>
              <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                <Badge variant="outline">{resume.file_type.toUpperCase()}</Badge>
                <Badge variant="outline">
                  {(resume.size_bytes / 1024).toFixed(1)} KB
                </Badge>
                {resume.page_count ? (
                  <Badge variant="outline">
                    {resume.page_count} page{resume.page_count === 1 ? "" : "s"}
                  </Badge>
                ) : null}
                <Badge variant="outline">parse v{parseVersion}</Badge>
                <Badge variant={parse.needs_review ? "warning" : "success"}>
                  {parse.needs_review ? "Review recommended" : "Reviewed"}
                </Badge>
              </div>
            </div>
          </div>
          <ScoreRing score={confidence} label="confidence" size={104} />
        </div>
      </Card>

      <div className="grid gap-5 xl:grid-cols-[1.4fr_0.6fr]">
        <div className="space-y-5">
          <Card className="border-white/[0.07] bg-card/60 p-5 backdrop-blur-sm">
            <div className="flex items-center gap-2">
              <BadgeCheck className="size-4 text-emerald-300" />
              <h3 className="text-sm font-semibold">Identity</h3>
            </div>
            <div className="mt-4 grid gap-4 sm:grid-cols-2">
              <Field label="Name">
                <TextInput
                  value={contact.name}
                  onChange={(event) => setContact({ ...contact, name: event.target.value })}
                  placeholder="Full name"
                />
              </Field>
              <Field label="Email">
                <TextInput
                  type="email"
                  value={contact.email}
                  onChange={(event) => setContact({ ...contact, email: event.target.value })}
                  placeholder="name@example.com"
                />
              </Field>
              <Field label="Phone">
                <TextInput
                  value={contact.phone}
                  onChange={(event) => setContact({ ...contact, phone: event.target.value })}
                  placeholder="+91 …"
                />
              </Field>
              <Field label="Location">
                <TextInput
                  value={contact.location}
                  onChange={(event) => setContact({ ...contact, location: event.target.value })}
                  placeholder="City, Country"
                />
              </Field>
            </div>
            {parse.contact.links.length > 0 ? (
              <div className="mt-4 flex flex-wrap gap-3">
                {parse.contact.links.map((link) => (
                  <a
                    key={link.url}
                    href={link.url}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1.5 text-[11px] text-zinc-500 transition-colors hover:text-emerald-300"
                  >
                    <Link2 className="size-3" />
                    {link.label ?? link.url}
                    <ExternalLink className="size-2.5" />
                  </a>
                ))}
              </div>
            ) : null}
          </Card>

          <Card className="border-white/[0.07] bg-card/60 p-5 backdrop-blur-sm">
            <div className="flex items-center justify-between gap-3">
              <div className="flex items-center gap-2">
                <Sparkles className="size-4 text-emerald-300" />
                <h3 className="text-sm font-semibold">Summary</h3>
              </div>
              <span className="font-mono text-[10px] text-zinc-600">{summary.length} chars</span>
            </div>
            <TextArea
              className="mt-4"
              value={summary}
              onChange={(event) => setSummary(event.target.value)}
              placeholder="A two or three line professional summary."
            />
          </Card>

          <Card className="border-white/[0.07] bg-card/60 p-5 backdrop-blur-sm">
            <div className="flex items-center justify-between gap-3">
              <div className="flex items-center gap-2">
                <FolderGit2 className="size-4 text-emerald-300" />
                <h3 className="text-sm font-semibold">Skills</h3>
              </div>
              <span className="font-mono text-[10px] text-zinc-600">
                {skillIds.length} taxonomy linked
              </span>
            </div>
            <div className="mt-4 flex flex-wrap gap-1.5">
              {skillIds.length === 0 ? (
                <p className="text-xs text-zinc-500">No skills detected. Add a few below.</p>
              ) : (
                skillIds.map((id) => (
                  <SkillChip
                    key={id}
                    id={id}
                    onRemove={() =>
                      setSkillIds((current) => current.filter((skill) => skill !== id))
                    }
                  />
                ))
              )}
            </div>
            <div className="mt-4 flex gap-2">
              <TextInput
                list="skill-suggestions"
                value={newSkill}
                onChange={(event) => {
                  setNewSkill(event.target.value);
                  setSkillError(null);
                }}
                onKeyDown={(event) => {
                  if (event.key === "Enter") {
                    event.preventDefault();
                    addSkill();
                  }
                }}
                placeholder="Add a skill id, e.g. postgresql"
              />
              <Button type="button" variant="outline" onClick={addSkill}>
                <Plus />
                Add
              </Button>
            </div>
            <datalist id="skill-suggestions">
              {COMMON_SKILL_IDS.map((id) => (
                <option key={id} value={id} />
              ))}
            </datalist>
            <p className="mt-2 text-[11px] leading-5 text-zinc-600">
              Skills must resolve to the curated taxonomy. Adding an unknown id returns a
              validation error instead of silently storing free text.
            </p>
            {skillError ? <p className="mt-1 text-[11px] text-amber-300">{skillError}</p> : null}
          </Card>
        </div>

        <div className="space-y-5">
          <Card className="border-white/[0.07] bg-card/60 p-5 backdrop-blur-sm">
            <h3 className="text-sm font-semibold">Parse health</h3>
            <div className="mt-4 grid grid-cols-2 gap-2">
              <CountTile value={parse.education.length} label="Education" />
              <CountTile value={parse.experience.length} label="Experience" />
              <CountTile value={parse.projects.length} label="Projects" />
              <CountTile value={parse.skills.length} label="Skills" />
            </div>
            <div className="mt-4">
              <div className="flex items-center justify-between text-[11px] text-zinc-500">
                <span>Overall confidence</span>
                <span className="font-mono text-zinc-300">{confidence}%</span>
              </div>
              <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-white/[0.06]">
                <div
                  className={
                    confidence >= 70
                      ? "h-full rounded-full bg-emerald-400"
                      : confidence >= 50
                        ? "h-full rounded-full bg-amber-400"
                        : "h-full rounded-full bg-rose-400"
                  }
                  style={{ width: `${Math.max(2, confidence)}%` }}
                />
              </div>
            </div>

            <div className="mt-5">
              <div className="flex items-center justify-between">
                <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-zinc-500">
                  Warnings
                </p>
                <Badge variant={parse.warnings.length === 0 ? "success" : "warning"}>
                  {parse.warnings.length}
                </Badge>
              </div>
              {parse.warnings.length === 0 ? (
                <p className="mt-2 text-xs leading-5 text-zinc-500">
                  No parser warnings. The structure looks clean.
                </p>
              ) : (
                <ul className="mt-3 space-y-2">
                  {parse.warnings.map((warning) => (
                    <li key={warning.code} className="flex gap-2 text-[11px] leading-5 text-amber-200/80">
                      <AlertTriangle className="mt-0.5 size-3 shrink-0 text-amber-400" />
                      <span>
                        <span className="font-medium text-amber-200">
                          {warningLabel(warning.code)}
                        </span>
                        {warning.message ? ` — ${warning.message}` : null}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </Card>

          <Card className="border-emerald-400/15 bg-emerald-400/[0.035] p-5 xl:sticky xl:top-24">
            <h3 className="text-sm font-semibold">Save a new parse version</h3>
            <p className="mt-1.5 text-xs leading-5 text-muted-foreground">
              Changes create parse v{parseVersion + 1}. The previous version stays available
              in storage for auditability.
            </p>
            <label className="mt-4 flex items-start gap-2.5 text-xs text-zinc-400">
              <input
                type="checkbox"
                checked={markReviewed}
                onChange={(event) => setMarkReviewed(event.target.checked)}
                className="mt-0.5 size-3.5 rounded border-white/20 bg-black/20 accent-emerald-400"
              />
              Mark this parse as reviewed
            </label>
            {error ? (
              <div className="mt-4 rounded-lg border border-rose-400/20 bg-rose-400/[0.06] px-3 py-2.5 text-xs leading-5 text-rose-200">
                {error}
              </div>
            ) : null}
            <Button type="button" className="mt-4 w-full" onClick={save} disabled={saving}>
              {saving ? <Loader2 className="animate-spin" /> : <Save />}
              {saving ? "Saving corrections…" : "Save corrections"}
            </Button>
            <Button
              type="button"
              variant="outline"
              className="mt-2 w-full"
              onClick={onContinue}
            >
              Continue to ATS score
              <ArrowRight />
            </Button>
          </Card>
        </div>
      </div>

      <div className="grid gap-5 lg:grid-cols-2">
        <Card className="border-white/[0.07] bg-card/60 p-5 backdrop-blur-sm">
          <div className="flex items-center gap-2">
            <BriefcaseBusiness className="size-4 text-emerald-300" />
            <h3 className="text-sm font-semibold">Experience</h3>
          </div>
          <div className="mt-4 space-y-4">
            {parse.experience.length === 0 ? (
              <p className="text-xs text-zinc-500">No experience entries detected.</p>
            ) : (
              parse.experience.map((entry, index) => (
                <div
                  key={`${entry.company}-${entry.title}-${index}`}
                  className="rounded-lg border border-white/[0.06] bg-black/15 p-4"
                >
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <p className="text-sm font-semibold">{entry.title}</p>
                      <p className="mt-0.5 text-xs text-zinc-400">{entry.company}</p>
                    </div>
                    <span className="font-mono text-[10px] text-zinc-500">
                      {dateText(entry.dates)}
                    </span>
                  </div>
                  <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                    <Badge variant="outline">{humanize(entry.employment_type)}</Badge>
                    {entry.location ? <Badge variant="outline">{entry.location}</Badge> : null}
                    {entry.work_mode ? <Badge variant="outline">{humanize(entry.work_mode)}</Badge> : null}
                  </div>
                  {entry.bullets.length > 0 ? (
                    <ul className="mt-3 space-y-1.5">
                      {entry.bullets.map((bullet) => (
                        <BulletLine key={bullet.text} bullet={bullet} />
                      ))}
                    </ul>
                  ) : null}
                  {entry.skills.length > 0 ? (
                    <div className="mt-3 flex flex-wrap gap-1.5">
                      {entry.skills.map((skill) => (
                        <SkillChip key={skill} id={skill} />
                      ))}
                    </div>
                  ) : null}
                </div>
              ))
            )}
          </div>
        </Card>

        <div className="space-y-5">
          <Card className="border-white/[0.07] bg-card/60 p-5 backdrop-blur-sm">
            <div className="flex items-center gap-2">
              <Award className="size-4 text-emerald-300" />
              <h3 className="text-sm font-semibold">Education</h3>
            </div>
            <div className="mt-4 space-y-3">
              {parse.education.length === 0 ? (
                <p className="text-xs text-zinc-500">No education entries detected.</p>
              ) : (
                parse.education.map((entry, index) => (
                  <div
                    key={`${entry.institution}-${index}`}
                    className="rounded-lg border border-white/[0.06] bg-black/15 p-3.5"
                  >
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <p className="text-sm font-semibold">{entry.institution}</p>
                      <span className="font-mono text-[10px] text-zinc-500">
                        {dateText(entry.dates)}
                      </span>
                    </div>
                    <p className="mt-1 text-xs text-zinc-400">
                      {[entry.degree, entry.field_of_study].filter(Boolean).join(" · ")}
                    </p>
                    <div className="mt-1.5 flex flex-wrap gap-1.5">
                      {entry.location ? <Badge variant="outline">{entry.location}</Badge> : null}
                      {entry.gpa ? <Badge variant="outline">GPA {entry.gpa}</Badge> : null}
                    </div>
                  </div>
                ))
              )}
            </div>
          </Card>

          <Card className="border-white/[0.07] bg-card/60 p-5 backdrop-blur-sm">
            <div className="flex items-center gap-2">
              <FolderGit2 className="size-4 text-emerald-300" />
              <h3 className="text-sm font-semibold">Projects</h3>
            </div>
            <div className="mt-4 space-y-3">
              {parse.projects.length === 0 ? (
                <p className="text-xs text-zinc-500">No projects detected.</p>
              ) : (
                parse.projects.map((entry, index) => (
                  <div
                    key={`${entry.name}-${index}`}
                    className="rounded-lg border border-white/[0.06] bg-black/15 p-3.5"
                  >
                    <p className="text-sm font-semibold">{entry.name}</p>
                    {entry.description ? (
                      <p className="mt-1 text-xs leading-5 text-zinc-400">{entry.description}</p>
                    ) : null}
                    {entry.bullets.length > 0 ? (
                      <ul className="mt-2 space-y-1.5">
                        {entry.bullets.map((bullet) => (
                          <BulletLine key={bullet.text} bullet={bullet} />
                        ))}
                      </ul>
                    ) : null}
                    {entry.skills.length > 0 ? (
                      <div className="mt-2 flex flex-wrap gap-1.5">
                        {entry.skills.map((skill) => (
                          <SkillChip key={skill} id={skill} />
                        ))}
                      </div>
                    ) : null}
                    {entry.links.length > 0 ? (
                      <div className="mt-2 flex flex-wrap gap-3">
                        {entry.links.map((link) => (
                          <a
                            key={link.url}
                            href={link.url}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex items-center gap-1 text-[10px] text-zinc-500 hover:text-emerald-300"
                          >
                            <ExternalLink className="size-2.5" />
                            {link.label ?? "Project link"}
                          </a>
                        ))}
                      </div>
                    ) : null}
                  </div>
                ))
              )}
            </div>
          </Card>
        </div>
      </div>

      <div className="grid gap-5 lg:grid-cols-2">
        <Card className="border-white/[0.07] bg-card/60 p-5 backdrop-blur-sm">
          <div className="flex items-center gap-2">
            <BadgeCheck className="size-4 text-emerald-300" />
            <h3 className="text-sm font-semibold">Certifications</h3>
          </div>
          <div className="mt-4 space-y-2">
            {parse.certifications.length === 0 ? (
              <p className="text-xs text-zinc-500">No certifications detected.</p>
            ) : (
              parse.certifications.map((entry) => (
                <div
                  key={`${entry.name}-${entry.issued ?? ""}`}
                  className="rounded-lg border border-white/[0.06] bg-black/15 px-3.5 py-3"
                >
                  <p className="text-sm font-medium">{entry.name}</p>
                  <p className="mt-0.5 text-[11px] text-zinc-500">
                    {[entry.issuer, entry.issued].filter(Boolean).join(" · ")}
                  </p>
                </div>
              ))
            )}
          </div>
        </Card>

        <Card className="border-white/[0.07] bg-card/60 p-5 backdrop-blur-sm">
          <div className="flex items-center gap-2">
            <Trophy className="size-4 text-emerald-300" />
            <h3 className="text-sm font-semibold">Achievements</h3>
          </div>
          {parse.achievements.length === 0 ? (
            <p className="mt-4 text-xs text-zinc-500">No achievement bullets detected.</p>
          ) : (
            <ul className="mt-4 space-y-1.5">
              {parse.achievements.map((bullet) => (
                <BulletLine key={bullet.text} bullet={bullet} />
              ))}
            </ul>
          )}
        </Card>
      </div>
    </div>
  );
}
