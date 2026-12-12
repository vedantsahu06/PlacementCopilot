import { useQuery } from "@tanstack/react-query";
import {
  ArrowRight,
  CheckCircle2,
  History,
  Database,
  Download,
  FileText,
  Loader2,
  LockKeyhole,
  ShieldCheck,
  Sparkles,
  Upload,
} from "lucide-react";
import { useRef, useState } from "react";

import { SectionHeading } from "@/components/form-controls";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { listResumes, readableError, type ReadyResponse, type ResumeBundle } from "@/lib/api";
import { cn } from "@/lib/utils";

const MAX_BYTES = 10 * 1024 * 1024;

interface UploadViewProps {
  onUpload: (file: File) => void;
  uploading: boolean;
  error: string | null;
  ready: ReadyResponse | undefined;
  readyLoading: boolean;
  savedBundle: ResumeBundle | null;
  onContinue: () => void;
  onSelectResume: (resumeId: string) => void;
}

export function UploadView({
  onUpload,
  uploading,
  error,
  ready,
  readyLoading,
  savedBundle,
  onContinue,
  onSelectResume,
}: UploadViewProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);
  const [sampleLoading, setSampleLoading] = useState(false);

  function acceptFile(file: File | undefined) {
    if (!file) {
      return;
    }
    const extension = file.name.split(".").pop()?.toLowerCase();
    if (extension !== "pdf" && extension !== "docx") {
      setLocalError("Choose a PDF or DOCX file.");
      return;
    }
    if (file.size > MAX_BYTES) {
      setLocalError("The file is larger than the 10 MB limit.");
      return;
    }
    setLocalError(null);
    onUpload(file);
  }

  async function useSampleResume() {
    setSampleLoading(true);
    setLocalError(null);
    try {
      const response = await fetch("/sample-resume.pdf");
      if (!response.ok) {
        throw new Error("Sample resume could not be loaded.");
      }
      const blob = await response.blob();
      acceptFile(
        new File([blob], "arjun_mehta_resume.pdf", { type: "application/pdf" }),
      );
    } catch (sampleError) {
      setLocalError(
        sampleError instanceof Error ? sampleError.message : "Sample resume could not be loaded.",
      );
    } finally {
      setSampleLoading(false);
    }
  }

  const shownError = localError ?? error;
  const storageLabel =
    ready?.storage === "mongo"
      ? "MongoDB · persistent"
      : ready?.storage === "memory"
        ? "Demo memory store"
        : "Checking storage";

  return (
    <div className="animate-rise space-y-8">
      <SectionHeading
        eyebrow="Step 01 · Resume intake"
        title="Turn a resume into evidence you can act on."
        description="Upload a PDF or DOCX. The deterministic parser extracts contact details, sections, experience, projects, and taxonomy-linked skills — then shows exactly what it found before anything is scored."
        action={
          <Badge variant={ready?.persistent ? "success" : "warning"}>
            <Database className="size-3" />
            {readyLoading ? "Checking storage" : storageLabel}
          </Badge>
        }
      />

      <div className="grid gap-5 lg:grid-cols-[1.35fr_0.65fr]">
        <Card className="relative overflow-hidden border-white/[0.07] bg-card/60 p-6 backdrop-blur-sm sm:p-8">
          <div className="pointer-events-none absolute -right-24 -top-24 size-64 rounded-full bg-emerald-400/[0.07] blur-3xl" />
          <div
            onDragOver={(event) => {
              event.preventDefault();
              setDragging(true);
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={(event) => {
              event.preventDefault();
              setDragging(false);
              acceptFile(event.dataTransfer.files[0]);
            }}
            className={cn(
              "relative flex min-h-80 flex-col items-center justify-center rounded-xl border border-dashed p-8 text-center transition-colors",
              dragging
                ? "border-emerald-400/50 bg-emerald-400/[0.06]"
                : "border-white/12 bg-black/15 hover:border-white/20",
            )}
          >
            <div className="grid size-14 place-items-center rounded-2xl border border-emerald-400/20 bg-emerald-400/10 text-emerald-300">
              {uploading ? (
                <Loader2 className="size-6 animate-spin" />
              ) : (
                <Upload className="size-6" />
              )}
            </div>
            <h3 className="mt-5 text-lg font-semibold tracking-tight">
              {uploading ? "Parsing your resume…" : "Drop your resume here"}
            </h3>
            <p className="mt-2 max-w-sm text-sm leading-6 text-muted-foreground">
              PDF or DOCX, up to 10 MB. Scanned PDFs are detected and flagged instead of
              silently producing a bad parse.
            </p>

            <div className="mt-6 flex flex-wrap items-center justify-center gap-2">
              <Button
                type="button"
                onClick={() => inputRef.current?.click()}
                disabled={uploading}
              >
                <FileText />
                Choose file
              </Button>
              <Button
                type="button"
                variant="outline"
                onClick={useSampleResume}
                disabled={uploading || sampleLoading}
              >
                {sampleLoading ? <Loader2 className="animate-spin" /> : <Sparkles />}
                Try the sample resume
              </Button>
            </div>
            <input
              ref={inputRef}
              type="file"
              accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
              className="hidden"
              onChange={(event) => {
                acceptFile(event.target.files?.[0]);
                event.target.value = "";
              }}
            />

            <div className="mt-6 flex items-center gap-4 font-mono text-[10px] uppercase tracking-wider text-zinc-600">
              <span className="inline-flex items-center gap-1.5">
                <ShieldCheck className="size-3.5" />
                No LLM in the parse
              </span>
              <span className="inline-flex items-center gap-1.5">
                <LockKeyhole className="size-3.5" />
                Raw bytes not stored
              </span>
            </div>
          </div>

          {shownError ? (
            <div className="mt-4 rounded-lg border border-rose-400/20 bg-rose-400/[0.06] px-4 py-3 text-sm text-rose-200">
              {shownError}
            </div>
          ) : null}

          <div className="mt-5 flex flex-wrap items-center justify-between gap-3 text-xs text-zinc-500">
            <a
              href="/sample-resume.pdf"
              download
              className="inline-flex items-center gap-1.5 text-zinc-400 transition-colors hover:text-emerald-300"
            >
              <Download className="size-3.5" />
              Download the sample PDF
            </a>
            <span className="font-mono text-[10px] uppercase tracking-wider">
              PDF · DOCX · 10 MB max
            </span>
          </div>
        </Card>

        <div className="space-y-5">
          {savedBundle ? (
            <Card className="border-emerald-400/20 bg-emerald-400/[0.045] p-5">
              <div className="flex items-center gap-2 text-emerald-300">
                <CheckCircle2 className="size-4" />
                <p className="text-sm font-semibold">Saved workspace found</p>
              </div>
              <p className="mt-2 truncate text-sm text-zinc-200">{savedBundle.resume.filename}</p>
              <p className="mt-1 font-mono text-[10px] uppercase tracking-wider text-zinc-500">
                Parse v{savedBundle.parse_version} ·{" "}
                {Math.round(savedBundle.parse.confidence * 100)}% confidence
              </p>
              <Button type="button" variant="outline" className="mt-4 w-full" onClick={onContinue}>
                Continue review
                <ArrowRight />
              </Button>
            </Card>
          ) : null}

          <ResumeHistory
            activeId={savedBundle?.resume.resume_id ?? null}
            onSelect={onSelectResume}
            refreshKey={savedBundle ? `${savedBundle.resume.resume_id}:${savedBundle.parse_version}` : ""}
          />

          <Card className="border-white/[0.07] bg-card/60 p-5 backdrop-blur-sm">
            <div className="flex items-center gap-2">
              <Database className="size-4 text-emerald-300" />
              <h3 className="text-sm font-semibold">Workspace storage</h3>
            </div>
            <div className="mt-4 space-y-3 text-xs leading-5 text-zinc-500">
              <p>
                {ready?.storage === "mongo"
                  ? "Atlas is connected. Uploads, parse versions, and reports persist across restarts."
                  : "The API is running without a reachable Atlas cluster, so this session uses an ephemeral demo store. Everything works, but data resets when the server restarts."}
              </p>
              <div className="flex flex-wrap gap-1.5">
                <Badge variant={ready?.checks.mongodb === "ok" ? "success" : "outline"}>
                  MongoDB {ready?.checks.mongodb?.replaceAll("_", " ") ?? "…"}
                </Badge>
                <Badge variant="outline">Chroma {ready?.checks.chroma?.replaceAll("_", " ") ?? "…"}</Badge>
                <Badge variant="outline">Gemini {ready?.checks.gemini?.replaceAll("_", " ") ?? "…"}</Badge>
              </div>
            </div>
          </Card>

          <Card className="border-white/[0.07] bg-card/60 p-5 backdrop-blur-sm">
            <h3 className="text-sm font-semibold">What happens next</h3>
            <ol className="mt-4 space-y-3">
              {[
                "Deterministic parse with confidence and warnings.",
                "Manual corrections become a new versioned parse.",
                "ATS and match scores run against the curated corpus.",
              ].map((item, index) => (
                <li key={item} className="flex items-start gap-3 text-xs leading-5 text-zinc-400">
                  <span className="grid size-5 shrink-0 place-items-center rounded-full border border-white/10 bg-white/[0.03] font-mono text-[10px] text-zinc-500">
                    {index + 1}
                  </span>
                  {item}
                </li>
              ))}
            </ol>
          </Card>
        </div>
      </div>

      <div className="grid gap-4 sm:grid-cols-3">
        {[
          {
            icon: ShieldCheck,
            title: "Seven ATS components",
            detail: "Parsing, structure, contact, keywords, relevance, length, and bullets.",
          },
          {
            icon: Sparkles,
            title: "Six match dimensions",
            detail: "Skills, experience, education, project relevance, and seniority.",
          },
          {
            icon: FileText,
            title: "96 curated jobs",
            detail: "Twelve role families with a fixed 2 junior / 4 mid / 2 senior mix.",
          },
        ].map(({ icon: Icon, title, detail }) => (
          <Card key={title} className="border-white/[0.07] bg-card/50 p-5">
            <Icon className="size-4 text-emerald-300" />
            <p className="mt-3 text-sm font-semibold">{title}</p>
            <p className="mt-1.5 text-xs leading-5 text-muted-foreground">{detail}</p>
          </Card>
        ))}
      </div>

      <div className="rounded-lg border border-white/[0.06] bg-black/15 px-4 py-3">
        <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-zinc-500">
          Privacy note
        </p>
        <p className="mt-1.5 text-xs leading-5 text-zinc-600">
          Your uploads are visible only to your account. Uploads store parsed text and
          metadata, not the original file bytes. Do not upload identity documents.
        </p>
      </div>
    </div>
  );
}

function ResumeHistory({
  activeId,
  onSelect,
  refreshKey,
}: {
  activeId: string | null;
  onSelect: (resumeId: string) => void;
  refreshKey: string;
}) {
  const history = useQuery({ queryKey: ["resumes", refreshKey], queryFn: listResumes });
  const items = history.data ?? [];

  return (
    <Card className="border-white/[0.07] bg-card/60 p-5 backdrop-blur-sm" data-testid="resume-history">
      <div className="flex items-center gap-2">
        <History className="size-4 text-emerald-300" />
        <h3 className="text-sm font-semibold">Your resumes</h3>
      </div>
      {history.isPending ? (
        <p className="mt-3 text-xs text-zinc-500">Loading your history…</p>
      ) : history.isError ? (
        <p className="mt-3 text-xs text-rose-300">{readableError(history.error)}</p>
      ) : items.length === 0 ? (
        <p className="mt-3 text-xs text-zinc-500">No uploads yet. Your resumes will appear here.</p>
      ) : (
        <ul className="mt-3 space-y-1.5">
          {items.map((item) => (
            <li key={item.resume_id}>
              <button
                type="button"
                onClick={() => onSelect(item.resume_id)}
                aria-current={item.resume_id === activeId ? "true" : undefined}
                className={cn(
                  "w-full rounded-lg border px-3 py-2 text-left transition-colors",
                  item.resume_id === activeId
                    ? "border-emerald-400/30 bg-emerald-400/[0.06]"
                    : "border-white/[0.06] hover:bg-white/[0.03]",
                )}
              >
                <span className="block truncate text-xs text-zinc-200">{item.filename}</span>
                <span className="mt-0.5 block font-mono text-[10px] uppercase tracking-wider text-zinc-500">
                  v{item.parse_version} · {item.skill_count} skills ·{" "}
                  {new Date(item.created_at).toLocaleDateString()}
                  {item.needs_review ? " · needs review" : ""}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
