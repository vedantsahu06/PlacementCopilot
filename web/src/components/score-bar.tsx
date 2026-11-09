import { cn } from "@/lib/utils";

function barTone(score: number): string {
  if (score >= 75) {
    return "bg-emerald-400";
  }
  if (score >= 50) {
    return "bg-amber-400";
  }
  return "bg-rose-400";
}

export function ScoreBar({
  label,
  score,
  weight,
  evidence,
}: {
  label: string;
  score: number;
  weight?: number;
  evidence?: string[];
}) {
  return (
    <div>
      <div className="flex items-baseline justify-between gap-3">
        <span className="text-sm font-medium">{label}</span>
        <span className="font-mono text-[11px] text-zinc-500">
          {weight !== undefined ? `${weight}% weight · ` : null}
          <span className="text-zinc-200">{score.toFixed(1)}</span>
        </span>
      </div>
      <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-white/[0.06]">
        <div
          className={cn("h-full rounded-full transition-all duration-700", barTone(score))}
          style={{ width: `${Math.max(2, Math.min(100, score))}%` }}
        />
      </div>
      {evidence && evidence.length > 0 ? (
        <ul className="mt-2 space-y-1">
          {evidence.map((item) => (
            <li key={item} className="text-[11px] leading-5 text-zinc-500">
              {item}
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

export function DistributionBar({
  segments,
}: {
  segments: { label: string; value: number; className: string }[];
}) {
  const total = segments.reduce((sum, segment) => sum + segment.value, 0);
  if (total === 0) {
    return <div className="h-2 rounded-full bg-white/[0.06]" />;
  }
  return (
    <div className="flex h-2 overflow-hidden rounded-full bg-white/[0.06]">
      {segments.map((segment) => (
        <div
          key={segment.label}
          className={segment.className}
          style={{ width: `${(segment.value / total) * 100}%` }}
          title={`${segment.label}: ${segment.value}`}
        />
      ))}
    </div>
  );
}
