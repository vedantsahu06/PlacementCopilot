import { cn } from "@/lib/utils";

const RADIUS = 42;
const CIRCUMFERENCE = 2 * Math.PI * RADIUS;

function toneFor(score: number): { text: string; stroke: string; label: string } {
  if (score >= 80) {
    return { text: "text-emerald-300", stroke: "#34d399", label: "Strong" };
  }
  if (score >= 65) {
    return { text: "text-teal-300", stroke: "#2dd4bf", label: "Good" };
  }
  if (score >= 50) {
    return { text: "text-amber-300", stroke: "#fbbf24", label: "Needs work" };
  }
  return { text: "text-rose-300", stroke: "#fb7185", label: "At risk" };
}

export function ScoreRing({
  score,
  label,
  caption,
  size = 148,
}: {
  score: number;
  label: string;
  caption?: string;
  size?: number;
}) {
  const tone = toneFor(score);
  const offset = CIRCUMFERENCE * (1 - Math.max(0, Math.min(100, score)) / 100);

  return (
    <div className="relative shrink-0" style={{ width: size, height: size }}>
      <svg viewBox="0 0 100 100" className="size-full -rotate-90">
        <circle
          cx="50"
          cy="50"
          r={RADIUS}
          fill="none"
          stroke="rgba(255,255,255,0.07)"
          strokeWidth="6"
        />
        <circle
          cx="50"
          cy="50"
          r={RADIUS}
          fill="none"
          stroke={tone.stroke}
          strokeWidth="6"
          strokeLinecap="round"
          strokeDasharray={CIRCUMFERENCE}
          strokeDashoffset={offset}
          className="transition-[stroke-dashoffset] duration-700 ease-out"
        />
      </svg>
      <div className="absolute inset-0 flex flex-col items-center justify-center">
        <span className={cn("text-3xl font-bold tracking-tight tabular-nums", tone.text)}>
          {score.toFixed(1)}
        </span>
        <span className="mt-0.5 text-[10px] uppercase tracking-[0.18em] text-zinc-500">
          {label}
        </span>
        <span className={cn("mt-1 text-[10px] font-medium", tone.text)}>{tone.label}</span>
      </div>
      {caption ? (
        <p className="absolute inset-x-0 -bottom-5 text-center text-[10px] text-zinc-500">
          {caption}
        </p>
      ) : null}
    </div>
  );
}

