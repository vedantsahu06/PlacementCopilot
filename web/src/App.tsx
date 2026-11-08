import { useQuery } from "@tanstack/react-query";
import {
  Activity,
  ArrowUpRight,
  Boxes,
  Check,
  CircleAlert,
  CircleDashed,
  Database,
  GitBranch,
  Github,
  Layers3,
  RefreshCw,
  Route,
  Sparkles,
  Terminal,
  Workflow,
} from "lucide-react";
import type { CSSProperties } from "react";

import { StatusCard, type StatusTone } from "@/components/status-card";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { getHealth, getReady } from "@/lib/api";
import { cn } from "@/lib/utils";

const phases = [
  {
    number: "00",
    title: "Foundation",
    description: "Scaffold, provider smoke tests, checkpoint spike.",
    state: "active",
  },
  {
    number: "01",
    title: "Intelligence",
    description: "Schemas, JD corpus, skill taxonomy, core tools.",
    state: "next",
  },
  {
    number: "02",
    title: "Agent graph",
    description: "Supervisor, tools, Mongo checkpoints, HITL.",
    state: "planned",
  },
  {
    number: "03",
    title: "Memory",
    description: "Long-term store and three specialist subgraphs.",
    state: "planned",
  },
  {
    number: "04",
    title: "Product",
    description: "SSE progress, report dashboard, history, insights.",
    state: "planned",
  },
  {
    number: "05",
    title: "Deploy",
    description: "Docker, Render, CI, evaluation, portfolio README.",
    state: "planned",
  },
] as const;

const foundation = [
  {
    title: "FastAPI application",
    detail: "Health, readiness, CORS, and SPA fallback",
    state: "done",
  },
  {
    title: "React dashboard",
    detail: "Vite, TypeScript, Tailwind, TanStack Query",
    state: "done",
  },
  {
    title: "Chroma Cloud",
    detail: "Credentials and heartbeat verified",
    state: "done",
  },
  {
    title: "Gemini 3.5",
    detail: "Live generation smoke test passed",
    state: "done",
  },
  {
    title: "Mongo checkpoints",
    detail: "Waiting for a live Atlas connection string",
    state: "pending",
  },
  {
    title: "Docker + Render",
    detail: "Multi-stage image and deployment blueprint",
    state: "done",
  },
] as const;

interface ProviderView {
  tone: StatusTone;
  label: string;
}

function providerView(
  status: string | undefined,
  pending: boolean,
  failed: boolean,
): ProviderView {
  if (failed) return { tone: "muted", label: "Unknown" };
  if (pending || !status) return { tone: "muted", label: "Checking" };

  switch (status) {
    case "ok":
      return { tone: "ok", label: "Connected" };
    case "configured":
      return { tone: "ok", label: "Configured" };
    case "not_configured":
      return { tone: "warning", label: "Missing env" };
    case "error":
      return { tone: "danger", label: "Unavailable" };
    default:
      return { tone: "muted", label: "Unknown" };
  }
}

function PhaseMark({ state }: { state: (typeof phases)[number]["state"] }) {
  if (state === "active") {
    return (
      <span className="relative flex size-2">
        <span className="absolute inline-flex size-full animate-ping rounded-full bg-emerald-400 opacity-60" />
        <span className="relative inline-flex size-2 rounded-full bg-emerald-400" />
      </span>
    );
  }
  return <span className="size-1.5 rounded-full bg-zinc-600" />;
}

export default function App() {
  const health = useQuery({
    queryKey: ["health"],
    queryFn: getHealth,
    refetchInterval: 30_000,
  });
  const ready = useQuery({
    queryKey: ["ready"],
    queryFn: getReady,
    refetchInterval: 30_000,
  });

  const checking = health.isFetching || ready.isFetching;
  const apiTone: StatusTone = health.isError
    ? "danger"
    : health.isPending
      ? "muted"
      : "ok";

  const mongo = providerView(ready.data?.checks.mongodb, ready.isPending, ready.isError);
  const chroma = providerView(ready.data?.checks.chroma, ready.isPending, ready.isError);
  const gemini = providerView(ready.data?.checks.gemini, ready.isPending, ready.isError);
  const mongoVerified = ready.data?.checks.mongodb === "ok";

  const lastChecked = ready.dataUpdatedAt
    ? new Date(ready.dataUpdatedAt).toLocaleTimeString([], {
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
      })
    : "not yet";

  const refresh = () => {
    void health.refetch();
    void ready.refetch();
  };

  const foundationItems = foundation.map((item) =>
    item.title === "Mongo checkpoints"
      ? {
          ...item,
          state: mongoVerified ? ("done" as const) : ("pending" as const),
          detail: mongoVerified
            ? "Interrupt/resume verified on Atlas"
            : "Waiting for a live Atlas connection string",
        }
      : item,
  );

  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-50 border-b border-white/[0.06] bg-background/70 backdrop-blur-xl">
        <div className="mx-auto flex h-16 max-w-6xl items-center justify-between px-6">
          <a href="/" className="group flex items-center gap-3">
            <span className="grid size-8 place-items-center rounded-lg border border-emerald-400/20 bg-emerald-400/10 text-emerald-300 transition-colors group-hover:bg-emerald-400/15">
              <Route className="size-4" />
            </span>
            <span className="text-sm font-semibold tracking-tight">Placement Copilot</span>
            <Badge variant="outline" className="hidden sm:inline-flex">
              Phase 0
            </Badge>
          </a>

          <nav className="flex items-center gap-2">
            <a
              href="https://github.com/vedantsahu06/PlacementCopilot"
              target="_blank"
              rel="noreferrer"
              className={buttonVariants({ variant: "ghost", size: "sm" })}
            >
              <Github />
              <span className="hidden sm:inline">GitHub</span>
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
          </nav>
        </div>
      </header>

      <main>
        <section className="relative mx-auto max-w-6xl px-6 pb-14 pt-20 sm:pt-28">
          <div className="max-w-3xl">
            <div className="animate-rise inline-flex items-center gap-2 rounded-full border border-emerald-400/20 bg-emerald-400/[0.06] px-3 py-1.5 text-[11px] font-medium text-emerald-300">
              <span className="relative flex size-1.5">
                <span className="absolute inline-flex size-full animate-ping rounded-full bg-emerald-400 opacity-70" />
                <span className="relative inline-flex size-1.5 rounded-full bg-emerald-400" />
              </span>
              v3 · Python agent
            </div>

            <h1
              className="animate-rise mt-7 text-balance text-5xl font-extrabold leading-[0.98] tracking-[-0.04em] sm:text-7xl"
              style={{ "--delay": "80ms" } as CSSProperties}
            >
              Career intelligence,
              <br />
              <span className="bg-gradient-to-r from-emerald-300 via-teal-200 to-cyan-300 bg-clip-text text-transparent">
                built like a product.
              </span>
            </h1>

            <p
              className="animate-rise mt-6 max-w-2xl text-pretty text-base leading-7 text-muted-foreground sm:text-lg sm:leading-8"
              style={{ "--delay": "160ms" } as CSSProperties}
            >
              An AI placement copilot for resume analysis, skill-gap planning, and
              interview prep. One FastAPI service, a supervised LangGraph agent, and a
              React interface — designed for a real deployment, not a notebook demo.
            </p>

            <div
              className="animate-rise mt-9 flex flex-wrap items-center gap-3"
              style={{ "--delay": "240ms" } as CSSProperties}
            >
              <a
                href="/docs"
                target="_blank"
                rel="noreferrer"
                className={buttonVariants({ size: "lg" })}
              >
                Open API docs
                <ArrowUpRight />
              </a>
              <Button variant="outline" size="lg" onClick={refresh} disabled={checking}>
                <RefreshCw className={cn(checking && "animate-spin")} />
                Run readiness check
              </Button>
            </div>

            <div
              className="animate-rise mt-9 flex flex-wrap items-center gap-x-6 gap-y-2 font-mono text-[11px] text-zinc-500"
              style={{ "--delay": "320ms" } as CSSProperties}
            >
              <span className="inline-flex items-center gap-1.5">
                <GitBranch className="size-3.5" />
                v3-python-agent
              </span>
              <span>FastAPI</span>
              <span>LangGraph</span>
              <span>MongoDB</span>
              <span>Chroma</span>
              <span>Gemini</span>
            </div>
          </div>
        </section>

        <section className="mx-auto max-w-6xl px-6 pb-16">
          <div className="flex flex-wrap items-end justify-between gap-4">
            <div>
              <p className="font-mono text-[10px] uppercase tracking-[0.24em] text-emerald-300/80">
                Live foundation
              </p>
              <h2 className="mt-2 text-2xl font-semibold tracking-tight">
                Phase 0 system checks
              </h2>
            </div>
            <p className="font-mono text-[10px] uppercase tracking-wider text-zinc-500">
              last checked · {lastChecked}
            </p>
          </div>

          <div className="mt-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <StatusCard
              icon={Activity}
              title="FastAPI"
              description="REST API, readiness probe, and production SPA host."
              status={health.isPending ? "Checking" : health.isError ? "Offline" : "Online"}
              tone={apiTone}
              detail={
                health.data
                  ? `v${health.data.version} · ${health.data.environment}`
                  : "Expected at localhost:8000"
              }
              checking={checking}
            />
            <StatusCard
              icon={Database}
              title="MongoDB Atlas"
              description="App data, LangGraph checkpoints, and long-term memory."
              status={mongo.label}
              tone={mongo.tone}
              detail={
                ready.data?.checks.mongodb === "error"
                  ? "deep ping failed · check Atlas URI"
                  : "deep ping · Atlas"
              }
              checking={ready.isPending || checking}
            />
            <StatusCard
              icon={Boxes}
              title="Chroma Cloud"
              description="Job-description vectors and semantic retrieval."
              status={chroma.label}
              tone={chroma.tone}
              detail="cloud · JD corpus"
              checking={ready.isPending || checking}
            />
            <StatusCard
              icon={Sparkles}
              title="Gemini"
              description="Extraction, matching, roadmaps, and interview kits."
              status={gemini.label}
              tone={gemini.tone}
              detail="gemini-3.5-flash"
              checking={ready.isPending || checking}
            />
          </div>

          {health.isError && (
            <Card className="mt-4 flex flex-col gap-3 border-amber-400/20 bg-amber-400/[0.04] p-4 sm:flex-row sm:items-center sm:justify-between">
              <div className="flex items-start gap-3">
                <Terminal className="mt-0.5 size-4 shrink-0 text-amber-300" />
                <div>
                  <p className="text-sm font-medium text-amber-100">Backend not reachable</p>
                  <p className="mt-1 text-xs leading-5 text-amber-200/60">
                    Start the API with{" "}
                    <code className="rounded bg-black/30 px-1.5 py-0.5 font-mono text-[11px] text-amber-200">
                      uv run uvicorn app.main:app --reload
                    </code>{" "}
                    and run the check again.
                  </p>
                </div>
              </div>
            </Card>
          )}
        </section>

        <section className="mx-auto max-w-6xl px-6 pb-16">
          <div className="grid gap-4 lg:grid-cols-[1.15fr_0.85fr]">
            <Card className="border-white/[0.07] bg-card/50 p-6 backdrop-blur-sm">
              <div className="flex items-center gap-2">
                <Layers3 className="size-4 text-emerald-300" />
                <h2 className="text-sm font-semibold tracking-tight">Foundation checks</h2>
              </div>
              <div className="mt-5 space-y-1">
                {foundationItems.map((item) => (
                  <div
                    key={item.title}
                    className="flex items-start gap-3 rounded-lg px-2 py-3 transition-colors hover:bg-white/[0.025]"
                  >
                    <span
                      className={cn(
                        "mt-0.5 grid size-5 shrink-0 place-items-center rounded-full border",
                        item.state === "done"
                          ? "border-emerald-400/20 bg-emerald-400/10 text-emerald-300"
                          : "border-amber-400/20 bg-amber-400/10 text-amber-300",
                      )}
                    >
                      {item.state === "done" ? (
                        <Check className="size-3" />
                      ) : (
                        <CircleDashed className="size-3" />
                      )}
                    </span>
                    <div className="min-w-0">
                      <p className="text-sm font-medium">{item.title}</p>
                      <p className="mt-0.5 text-xs leading-5 text-muted-foreground">
                        {item.detail}
                      </p>
                    </div>
                  </div>
                ))}
              </div>
            </Card>

            <Card className="relative overflow-hidden border-white/[0.07] bg-card/50 p-6 backdrop-blur-sm">
              <div className="pointer-events-none absolute -right-20 -top-20 size-56 rounded-full bg-emerald-400/[0.07] blur-3xl" />
              <div className="flex items-center gap-2">
                <Workflow className="size-4 text-emerald-300" />
                <h2 className="text-sm font-semibold tracking-tight">System shape</h2>
              </div>

              <div className="mt-6 space-y-2.5">
                <div className="rounded-lg border border-white/[0.08] bg-white/[0.025] px-4 py-3">
                  <div className="flex items-center justify-between gap-3">
                    <span className="text-sm font-medium">React SPA</span>
                    <span className="font-mono text-[10px] uppercase tracking-wider text-zinc-500">
                      Vite · TS
                    </span>
                  </div>
                </div>
                <div className="flex justify-center">
                  <span className="font-mono text-[10px] text-zinc-600">HTTPS / SSE</span>
                </div>
                <div className="rounded-lg border border-emerald-400/20 bg-emerald-400/[0.055] px-4 py-3">
                  <div className="flex items-center justify-between gap-3">
                    <span className="text-sm font-medium">FastAPI + LangGraph</span>
                    <span className="font-mono text-[10px] uppercase tracking-wider text-emerald-300/70">
                      supervisor
                    </span>
                  </div>
                </div>
                <div className="flex justify-center">
                  <span className="font-mono text-[10px] text-zinc-600">providers</span>
                </div>
                <div className="grid grid-cols-3 gap-2">
                  {["Gemini", "Chroma", "MongoDB"].map((provider) => (
                    <div
                      key={provider}
                      className="rounded-lg border border-white/[0.07] bg-white/[0.02] px-2 py-2.5 text-center font-mono text-[10px] text-zinc-400"
                    >
                      {provider}
                    </div>
                  ))}
                </div>
              </div>

              <div className="mt-6 flex items-start gap-2.5 rounded-lg border border-white/[0.06] bg-black/20 px-3 py-3">
                <CircleAlert className="mt-0.5 size-3.5 shrink-0 text-zinc-500" />
                <p className="text-[11px] leading-5 text-zinc-500">
                  One deployable container serves the API and the built SPA. Checkpoints
                  and memory live in the same Atlas database.
                </p>
              </div>
            </Card>
          </div>
        </section>

        <section className="mx-auto max-w-6xl px-6 pb-20">
          <div className="flex flex-wrap items-end justify-between gap-4">
            <div>
              <p className="font-mono text-[10px] uppercase tracking-[0.24em] text-emerald-300/80">
                Build sequence
              </p>
              <h2 className="mt-2 text-2xl font-semibold tracking-tight">
                What comes after the foundation
              </h2>
            </div>
            <Badge variant="success">Phase 0 in progress</Badge>
          </div>

          <div className="mt-6 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {phases.map((phase) => (
              <div
                key={phase.number}
                className={cn(
                  "rounded-xl border p-4 transition-colors",
                  phase.state === "active"
                    ? "border-emerald-400/25 bg-emerald-400/[0.045]"
                    : "border-white/[0.07] bg-white/[0.015] hover:border-white/[0.12]",
                )}
              >
                <div className="flex items-center justify-between">
                  <span className="font-mono text-[10px] uppercase tracking-wider text-zinc-500">
                    Phase {phase.number}
                  </span>
                  <PhaseMark state={phase.state} />
                </div>
                <h3 className="mt-3 text-sm font-semibold">{phase.title}</h3>
                <p className="mt-1.5 text-xs leading-5 text-muted-foreground">
                  {phase.description}
                </p>
                <p
                  className={cn(
                    "mt-3 font-mono text-[10px] uppercase tracking-wider",
                    phase.state === "active" ? "text-emerald-300" : "text-zinc-600",
                  )}
                >
                  {phase.state === "active"
                    ? "Now"
                    : phase.state === "next"
                      ? "Next"
                      : "Planned"}
                </p>
              </div>
            ))}
          </div>
        </section>
      </main>

      <footer className="border-t border-white/[0.06]">
        <div className="mx-auto flex max-w-6xl flex-col gap-3 px-6 py-7 text-[11px] text-zinc-500 sm:flex-row sm:items-center sm:justify-between">
          <p>Placement Copilot · portfolio build</p>
          <div className="flex flex-wrap items-center gap-x-5 gap-y-2 font-mono uppercase tracking-wider">
            <span className="inline-flex items-center gap-1.5">
              <GitBranch className="size-3" />
              v3-python-agent
            </span>
            <span>Python 3.13</span>
            <span>Phase 0</span>
          </div>
        </div>
      </footer>
    </div>
  );
}
