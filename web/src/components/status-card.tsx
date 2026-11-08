import type { LucideIcon } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { cn } from "@/lib/utils";

export type StatusTone = "ok" | "warning" | "danger" | "muted";

const toneStyles: Record<
  StatusTone,
  { badge: "success" | "warning" | "danger" | "outline"; dot: string; icon: string }
> = {
  ok: {
    badge: "success",
    dot: "bg-emerald-400",
    icon: "border-emerald-400/20 bg-emerald-400/10 text-emerald-300",
  },
  warning: {
    badge: "warning",
    dot: "bg-amber-400",
    icon: "border-amber-400/20 bg-amber-400/10 text-amber-300",
  },
  danger: {
    badge: "danger",
    dot: "bg-rose-400",
    icon: "border-rose-400/20 bg-rose-400/10 text-rose-300",
  },
  muted: {
    badge: "outline",
    dot: "bg-zinc-500",
    icon: "border-white/10 bg-white/[0.03] text-zinc-400",
  },
};

interface StatusCardProps {
  title: string;
  description: string;
  status: string;
  detail: string;
  tone: StatusTone;
  icon: LucideIcon;
  checking?: boolean;
}

export function StatusCard({
  title,
  description,
  status,
  detail,
  tone,
  icon: Icon,
  checking = false,
}: StatusCardProps) {
  const styles = toneStyles[tone];

  return (
    <Card className="group relative overflow-hidden border-white/[0.07] bg-card/60 p-5 backdrop-blur-sm transition-colors hover:border-white/[0.14] hover:bg-card/80">
      <div className="pointer-events-none absolute inset-x-0 top-0 h-px bg-gradient-to-r from-transparent via-white/20 to-transparent opacity-0 transition-opacity group-hover:opacity-100" />
      <div className="flex items-start justify-between gap-3">
        <div className={cn("rounded-lg border p-2", styles.icon)}>
          <Icon className={cn("size-4", checking && "animate-pulse")} />
        </div>
        <Badge variant={styles.badge}>
          <span
            className={cn(
              "size-1.5 rounded-full",
              styles.dot,
              (checking || tone === "ok") && "animate-pulse",
            )}
          />
          {status}
        </Badge>
      </div>
      <h3 className="mt-5 text-sm font-semibold tracking-tight">{title}</h3>
      <p className="mt-1.5 text-xs leading-5 text-muted-foreground">{description}</p>
      <p className="mt-4 truncate font-mono text-[10px] uppercase tracking-wider text-zinc-500">
        {detail}
      </p>
    </Card>
  );
}
