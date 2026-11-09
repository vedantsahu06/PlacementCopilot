import { X } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { skillLabel } from "@/lib/skills";
import { cn } from "@/lib/utils";

type SkillTone = "matched" | "missing" | "neutral";

const tones: Record<SkillTone, string> = {
  matched: "border-emerald-400/20 bg-emerald-400/10 text-emerald-200",
  missing: "border-rose-400/20 bg-rose-400/10 text-rose-200",
  neutral: "border-white/10 bg-white/[0.035] text-zinc-300",
};

export function SkillChip({
  id,
  label,
  tone = "neutral",
  onRemove,
}: {
  id: string;
  label?: string;
  tone?: SkillTone;
  onRemove?: () => void;
}) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-md border px-2 py-1 font-mono text-[11px]",
        tones[tone],
      )}
    >
      {label ?? skillLabel(id)}
      {onRemove ? (
        <button
          type="button"
          onClick={onRemove}
          className="-mr-0.5 rounded-sm p-0.5 text-current/60 transition-colors hover:bg-white/10 hover:text-current"
          aria-label={`Remove ${label ?? id}`}
        >
          <X className="size-3" />
        </button>
      ) : null}
    </span>
  );
}

export function SkillList({
  ids,
  tone = "neutral",
  empty = "None detected.",
}: {
  ids: string[];
  tone?: SkillTone;
  empty?: string;
}) {
  if (ids.length === 0) {
    return <p className="text-xs text-zinc-500">{empty}</p>;
  }
  return (
    <div className="flex flex-wrap gap-1.5">
      {ids.map((id) => (
        <SkillChip key={id} id={id} tone={tone} />
      ))}
    </div>
  );
}

export function CountBadge({ value, label }: { value: number; label: string }) {
  return (
    <Badge variant="outline" className="gap-1.5">
      <span className="font-mono text-[10px] text-zinc-500">{value}</span>
      {label}
    </Badge>
  );
}
