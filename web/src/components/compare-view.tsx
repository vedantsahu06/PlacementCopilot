import { useMutation } from "@tanstack/react-query";
import { FileUp, Loader2, ScanSearch, Upload, X } from "lucide-react";
import { useRef, useState } from "react";

import { Field, SectionHeading, TextArea, TextInput } from "@/components/form-controls";
import { ErrorNote, FitReport, type InterviewTarget } from "@/components/jobs-view";
import { SkillChip } from "@/components/skill-chip";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { jobFit, readableError, uploadJd, type JobFitReport, type ResumeBundle, type UploadedJD } from "@/lib/api";

const ACCEPT = ".pdf,.docx,.png,.jpg,.jpeg,.webp,.txt";
const READ_AS: Record<UploadedJD["read_as"], string> = {
  text: "Read from text",
  pdf: "Read from PDF",
  docx: "Read from DOCX",
  image: "Read from image by AI",
};

export function CompareView({
  bundle,
  onUpload,
  onPrepare,
}: {
  bundle: ResumeBundle | null;
  onUpload: () => void;
  onPrepare?: (target: InterviewTarget) => void;
}) {
  const [file, setFile] = useState<File | null>(null);
  const [text, setText] = useState("");
  const [company, setCompany] = useState("");
  const [title, setTitle] = useState("");
  const [location, setLocation] = useState("");
  const [uploaded, setUploaded] = useState<UploadedJD | null>(null);
  const [report, setReport] = useState<JobFitReport | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  const compare = useMutation({
    mutationFn: async () => {
      if (!bundle) throw new Error("Upload a resume first.");
      setUploaded(null);
      setReport(null);
      const jd = await uploadJd({ file, text: file ? undefined : text, company, title, location });
      setUploaded(jd);
      return jobFit({ resume_id: bundle.resume.resume_id, jd_id: jd.jd_id });
    },
    onSuccess: setReport,
  });

  if (!bundle) {
    return (
      <Card className="border-white/[0.07] bg-card/60 p-6 text-sm">
        <p>Upload your resume first, then compare it with any job description.</p>
        <Button className="mt-4" onClick={onUpload}>
          <Upload /> Upload resume
        </Button>
      </Card>
    );
  }

  const canSubmit = Boolean(file || text.trim().length >= 150) && !compare.isPending;

  return (
    <div className="space-y-6">
      <SectionHeading
        eyebrow="Compare a job description"
        title="Got a JD? Check your resume against it"
        description="Upload the job description as a PDF, DOCX, screenshot or text. You get the rule-based ATS and match scores, an AI review of the posting, and what the company asks for across its other open roles."
      />

      <Card className="border-white/[0.07] bg-card/60 p-5">
        <form
          className="grid gap-4 md:grid-cols-12"
          onSubmit={(event) => {
            event.preventDefault();
            if (canSubmit) compare.mutate();
          }}
        >
          <div className="md:col-span-12">
            <input
              ref={fileInput}
              type="file"
              accept={ACCEPT}
              className="hidden"
              onChange={(event) => setFile(event.target.files?.[0] ?? null)}
            />
            {file ? (
              <div className="flex items-center justify-between rounded-xl border border-emerald-400/20 bg-emerald-400/[0.05] px-4 py-3 text-sm">
                <span className="flex items-center gap-2">
                  <FileUp className="size-4 text-emerald-300" /> {file.name}
                  <span className="text-xs text-zinc-500">{(file.size / 1024).toFixed(0)} KB</span>
                </span>
                <button
                  type="button"
                  aria-label="Remove file"
                  className="text-zinc-400 hover:text-zinc-100"
                  onClick={() => {
                    setFile(null);
                    if (fileInput.current) fileInput.current.value = "";
                  }}
                >
                  <X className="size-4" />
                </button>
              </div>
            ) : (
              <button
                type="button"
                onClick={() => fileInput.current?.click()}
                onDragOver={(event) => event.preventDefault()}
                onDrop={(event) => {
                  event.preventDefault();
                  setFile(event.dataTransfer.files?.[0] ?? null);
                }}
                className="flex w-full flex-col items-center gap-1 rounded-xl border border-dashed border-white/15 px-4 py-6 text-sm text-zinc-400 hover:border-emerald-400/40 hover:text-zinc-200"
              >
                <FileUp className="size-5" />
                Drop a JD file here or click to choose
                <span className="text-xs text-zinc-600">PDF, DOCX, PNG, JPG, WEBP or TXT · up to 5 MB</span>
              </button>
            )}
          </div>

          {!file ? (
            <Field label="…or paste the job description" className="md:col-span-12">
              <TextArea
                rows={7}
                value={text}
                onChange={(event) => setText(event.target.value)}
                placeholder="Paste the full posting: responsibilities, requirements, nice-to-haves…"
                maxLength={40000}
              />
            </Field>
          ) : null}

          <Field label="Company (recommended)" className="md:col-span-4">
            <TextInput
              value={company}
              onChange={(e) => setCompany(e.target.value)}
              placeholder="e.g. Razorpay"
              maxLength={120}
            />
          </Field>
          <Field label="Role title (optional)" className="md:col-span-4">
            <TextInput value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Auto-detected" maxLength={120} />
          </Field>
          <Field label="Location (optional)" className="md:col-span-2">
            <TextInput value={location} onChange={(e) => setLocation(e.target.value)} maxLength={80} />
          </Field>
          <div className="flex items-end md:col-span-2">
            <Button type="submit" className="w-full" disabled={!canSubmit}>
              {compare.isPending ? <Loader2 className="animate-spin" /> : <ScanSearch />}
              Compare
            </Button>
          </div>
        </form>
      </Card>

      {compare.isPending ? (
        <Card className="border-white/[0.07] bg-card/60 p-5 text-sm text-zinc-400">
          <p className="flex items-center gap-2">
            <Loader2 className="size-4 animate-spin" />
            {uploaded
              ? "Scoring your resume, checking the company's other roles and reviewing the posting…"
              : file && file.type.startsWith("image/")
                ? "Reading the text from your image…"
                : "Reading the job description…"}
          </p>
        </Card>
      ) : null}

      <ErrorNote message={compare.error ? readableError(compare.error) : null} />

      {uploaded ? (
        <Card className="border-white/[0.07] bg-card/60 p-5">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <Badge variant="outline">{READ_AS[uploaded.read_as]}</Badge>
            <span className="text-zinc-500">{uploaded.characters.toLocaleString()} characters</span>
            <span className="text-zinc-500">
              · detected {uploaded.job.seniority} {uploaded.job.role_family.replace("_", " ")}
            </span>
          </div>
          <p className="mt-3 text-sm font-semibold">
            {uploaded.job.role} <span className="font-normal text-zinc-400">at {uploaded.job.company}</span>
          </p>
          <div className="mt-3 flex flex-wrap gap-1">
            {uploaded.job.required_skills.slice(0, 14).map((skill) => (
              <SkillChip key={skill} id={skill} />
            ))}
          </div>
          {uploaded.warnings.map((warning) => (
            <p key={warning} className="mt-3 text-xs text-amber-200">
              {warning}
            </p>
          ))}
        </Card>
      ) : null}

      {report ? <FitReport report={report} onPrepare={onPrepare} /> : null}
    </div>
  );
}
