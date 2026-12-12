import { useMutation } from "@tanstack/react-query";
import { CheckCircle2, Clock, Hammer, Loader2, Map as MapIcon, Upload } from "lucide-react";
import { useState } from "react";

import { EmptyPanel, ErrorNote } from "@/components/jobs-view";
import { Field, SectionHeading, Select, TextInput } from "@/components/form-controls";
import { SkillChip } from "@/components/skill-chip";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  createRoadmap,
  readableError,
  setRoadmapStatus,
  type ResumeBundle,
  type RoleFamily,
  type RoleSummary,
  type Roadmap,
  type Seniority,
} from "@/lib/api";

export function RoadmapView({
  bundle,
  roles,
  onUpload,
  initial,
  onChange,
}: {
  bundle: ResumeBundle | null;
  roles: RoleSummary[];
  onUpload: () => void;
  initial?: Roadmap | null;
  onChange?: (roadmap: Roadmap) => void;
}) {
  const [family, setFamily] = useState<RoleFamily>(initial?.role_family ?? "backend");
  const [seniority, setSeniority] = useState<Seniority | "">(initial?.seniority ?? "junior");
  const [weeks, setWeeks] = useState(initial?.weeks ?? 8);
  const [hours, setHours] = useState(initial?.hours_per_week ?? 10);
  const [roadmap, setRoadmap] = useState<Roadmap | null>(initial ?? null);

  function keep(next: Roadmap) {
    setRoadmap(next);
    onChange?.(next);
  }
  const generate = useMutation({ mutationFn: createRoadmap, onSuccess: keep });
  const accept = useMutation({
    mutationFn: (id: string) => setRoadmapStatus(id, "accepted"),
    onSuccess: keep,
  });

  if (!bundle) {
    return (
      <Card className="border-white/[0.07] bg-card/60 p-6 text-sm">
        <p>Upload a resume first: the roadmap is built from your skill gaps.</p>
        <Button className="mt-4" onClick={onUpload}>
          <Upload /> Upload resume
        </Button>
      </Card>
    );
  }

  return (
    <div className="space-y-6">
      <SectionHeading
        eyebrow="Learning roadmap"
        title="A week-by-week plan to close your gaps"
        description="Your gaps are computed against current postings for the role. The schedule is planned to fit your time budget; Gemini writes the topics, practice tasks, and mini-projects."
      />

      <Card className="border-white/[0.07] bg-card/60 p-5">
        <form
          className="grid gap-4 md:grid-cols-5"
          onSubmit={(event) => {
            event.preventDefault();
            generate.mutate({
              resume_id: bundle.resume.resume_id,
              role_family: family,
              seniority: seniority || undefined,
              weeks,
              hours_per_week: hours,
            });
          }}
        >
          <Field label="Target role">
            <Select value={family} onChange={(e) => setFamily(e.target.value as RoleFamily)}>
              {roles.map((role) => (
                <option key={role.role_family} value={role.role_family}>
                  {role.label}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="Seniority">
            <Select value={seniority} onChange={(e) => setSeniority(e.target.value as Seniority | "")}>
              <option value="">Any</option>
              <option value="junior">Junior</option>
              <option value="mid">Mid</option>
              <option value="senior">Senior</option>
            </Select>
          </Field>
          <Field label="Weeks">
            <TextInput
              type="number"
              min={1}
              max={52}
              value={weeks}
              onChange={(e) => setWeeks(Number(e.target.value))}
            />
          </Field>
          <Field label="Hours / week">
            <TextInput
              type="number"
              min={1}
              max={60}
              value={hours}
              onChange={(e) => setHours(Number(e.target.value))}
            />
          </Field>
          <div className="flex items-end">
            <Button type="submit" className="w-full" disabled={generate.isPending}>
              {generate.isPending ? <Loader2 className="animate-spin" /> : <MapIcon />}
              Generate
            </Button>
          </div>
        </form>
      </Card>

      <ErrorNote message={readableError(generate.error) ?? readableError(accept.error)} />
      {generate.isPending ? <EmptyPanel text="Computing gaps and drafting your plan…" loading /> : null}

      {roadmap && !generate.isPending ? (
        <div className="space-y-4">
          <Card className="border-white/[0.07] bg-card/60 p-5">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2">
                <Badge variant={roadmap.status === "accepted" ? "success" : "outline"}>
                  {roadmap.status}
                </Badge>
                <span className="text-xs text-zinc-500">
                  v{roadmap.version} · {roadmap.weeks} weeks · {roadmap.hours_per_week} h/week
                </span>
              </div>
              {roadmap.status === "draft" && roadmap.roadmap_id ? (
                <Button
                  size="sm"
                  onClick={() => accept.mutate(roadmap.roadmap_id as string)}
                  disabled={accept.isPending}
                >
                  <CheckCircle2 /> Accept this plan
                </Button>
              ) : null}
            </div>
            {roadmap.summary ? <p className="mt-4 text-sm leading-6 text-zinc-300">{roadmap.summary}</p> : null}
            {roadmap.items.length === 0 ? (
              <p className="mt-4 text-sm text-zinc-400">
                No technical gaps to plan for this role. Your resume already covers the common
                requirements.
              </p>
            ) : null}
          </Card>

          {roadmap.items
            .slice()
            .sort((a, b) => a.order - b.order)
            .map((item) => (
              <Card key={item.skill_id} className="border-white/[0.07] bg-card/60 p-5">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-emerald-300/80">
                      Week {item.start_week}
                      {item.end_week !== item.start_week ? `–${item.end_week}` : ""}
                    </p>
                    <p className="mt-1 text-base font-semibold">{item.name}</p>
                    <p className="mt-1 text-xs text-zinc-500">{item.reason}</p>
                  </div>
                  <Badge variant="outline">
                    <Clock className="size-3" /> {item.hours} h
                  </Badge>
                </div>
                <div className="mt-4 grid gap-4 md:grid-cols-2">
                  <List title="Topics" items={item.topics} />
                  <List title="Practice" items={item.practice_tasks} />
                </div>
                {item.mini_project ? (
                  <div className="mt-4 rounded-lg border border-white/[0.07] bg-black/20 p-3 text-sm">
                    <p className="flex items-center gap-2 font-medium">
                      <Hammer className="size-3.5 text-emerald-300" /> {item.mini_project.title}
                    </p>
                    <p className="mt-1 text-xs leading-5 text-zinc-400">{item.mini_project.description}</p>
                  </div>
                ) : null}
                {item.completion_criteria.length ? (
                  <List title="Done when" items={item.completion_criteria} className="mt-4" />
                ) : null}
              </Card>
            ))}

          {roadmap.deferred_skill_ids.length || roadmap.soft_skill_ids.length ? (
            <Card className="border-white/[0.07] bg-card/60 p-5 text-sm">
              {roadmap.deferred_skill_ids.length ? (
                <div>
                  <p className="text-xs text-zinc-400">Did not fit in your time budget (next plan):</p>
                  <div className="mt-2 flex flex-wrap gap-1">
                    {roadmap.deferred_skill_ids.map((id) => (
                      <SkillChip key={id} id={id} />
                    ))}
                  </div>
                </div>
              ) : null}
              {roadmap.soft_skill_ids.length ? (
                <div className="mt-4">
                  <p className="text-xs text-zinc-400">Soft skills postings ask for (practice alongside):</p>
                  <div className="mt-2 flex flex-wrap gap-1">
                    {roadmap.soft_skill_ids.map((id) => (
                      <SkillChip key={id} id={id} />
                    ))}
                  </div>
                </div>
              ) : null}
            </Card>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

function List({ title, items, className }: { title: string; items: string[]; className?: string }) {
  if (!items.length) return null;
  return (
    <div className={className}>
      <p className="mb-1.5 font-mono text-[10px] uppercase tracking-[0.16em] text-zinc-500">{title}</p>
      <ul className="list-disc space-y-1 pl-4 text-sm text-zinc-300">
        {items.map((entry) => (
          <li key={entry}>{entry}</li>
        ))}
      </ul>
    </div>
  );
}
