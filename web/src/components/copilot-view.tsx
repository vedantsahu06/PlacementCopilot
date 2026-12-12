import { useMutation } from "@tanstack/react-query";
import { Bot, Check, Loader2, RotateCcw, Send, User, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { ErrorNote } from "@/components/jobs-view";
import { SectionHeading, TextArea } from "@/components/form-controls";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  copilotChat,
  copilotDecide,
  getCopilotHistory,
  readableError,
  type CopilotTurn,
  type PendingApproval,
  type ResumeBundle,
} from "@/lib/api";
import { cn } from "@/lib/utils";

const THREAD_KEY = "placement-copilot.thread-id";

interface Message {
  role: "user" | "assistant";
  text: string;
  trace?: CopilotTurn["trace"];
  notices?: string[];
}

const SUGGESTIONS = [
  "Analyze my resume for backend roles",
  "Find remote Python jobs in India",
  "What should I learn next? I have 6 weeks, 8 hours a week",
  "Give me a mock interview question about my projects",
];

const AGENT_LABELS: Record<string, string> = {
  resume_agent: "Resume agent",
  job_market_agent: "Job-market agent",
  learning_agent: "Learning agent",
  interview_agent: "Interview agent",
};

export function CopilotView({ bundle }: { bundle: ResumeBundle | null }) {
  const [threadId, setThreadId] = useState<string | null>(() => localStorage.getItem(THREAD_KEY));
  const [messages, setMessages] = useState<Message[]>([]);
  const [pending, setPending] = useState<PendingApproval[]>([]);
  const [input, setInput] = useState("");
  const bottom = useRef<HTMLDivElement>(null);

  function handleTurn(turn: CopilotTurn) {
    setThreadId(turn.thread_id);
    localStorage.setItem(THREAD_KEY, turn.thread_id);
    if (turn.message) {
      setMessages((current) => [...current, { role: "assistant", text: turn.message, trace: turn.trace, notices: turn.notices }]);
    }
    setPending(turn.pending_approvals);
  }

  const chat = useMutation({ mutationFn: copilotChat, onSuccess: handleTurn });
  const decide = useMutation({
    mutationFn: ({ decision }: { decision: "approve" | "reject" }) =>
      copilotDecide(
        threadId as string,
        pending.map((item) => ({ interrupt_id: item.interrupt_id, decision })),
      ),
    onSuccess: handleTurn,
  });

  // Restore the saved conversation after a page reload (threads expire after 30 days).
  useEffect(() => {
    const saved = localStorage.getItem(THREAD_KEY);
    if (!saved) return;
    getCopilotHistory(saved)
      .then((history) => {
        setMessages(history.messages.map((m) => ({ role: m.role, text: m.content })));
        setPending(history.pending_approvals);
      })
      .catch(() => {
        localStorage.removeItem(THREAD_KEY);
        setThreadId(null);
      });
  }, []);

  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages, pending, chat.isPending, decide.isPending]);

  function send(text: string) {
    const message = text.trim();
    if (!message || chat.isPending || pending.length) return;
    setMessages((current) => [...current, { role: "user", text: message }]);
    setInput("");
    chat.mutate({
      message,
      thread_id: threadId ?? undefined,
      resume_id: bundle?.resume.resume_id,
    });
  }

  function newConversation() {
    localStorage.removeItem(THREAD_KEY);
    setThreadId(null);
    setMessages([]);
    setPending([]);
    chat.reset();
  }

  const busy = chat.isPending || decide.isPending;

  return (
    <div className="space-y-6">
      <SectionHeading
        eyebrow="Multi-agent copilot"
        title="Ask anything about your placement prep"
        description="A supervisor agent routes each request to the resume, job-market, learning, or interview agent. Anything that changes your saved resume or plan asks for your approval first."
        action={
          <Button variant="outline" size="sm" onClick={newConversation}>
            <RotateCcw /> New conversation
          </Button>
        }
      />

      {!bundle ? (
        <p className="text-xs text-amber-300/80">
          No resume selected: the copilot can search jobs, but resume, roadmap, and interview
          help need an uploaded resume.
        </p>
      ) : null}

      <Card className="border-white/[0.07] bg-card/60">
        <div className="max-h-[60vh] min-h-72 space-y-4 overflow-y-auto p-5">
          {messages.length === 0 ? (
            <div className="space-y-3">
              <p className="text-sm text-zinc-400">Try one of these:</p>
              <div className="flex flex-wrap gap-2">
                {SUGGESTIONS.map((text) => (
                  <button
                    key={text}
                    type="button"
                    onClick={() => send(text)}
                    className="rounded-full border border-white/10 px-3 py-1.5 text-xs text-zinc-300 transition-colors hover:border-emerald-400/30 hover:text-emerald-200"
                  >
                    {text}
                  </button>
                ))}
              </div>
            </div>
          ) : null}

          {messages.map((message, index) => (
            <div key={index} className={cn("flex gap-3", message.role === "user" && "flex-row-reverse")}>
              <span
                className={cn(
                  "grid size-7 shrink-0 place-items-center rounded-full border",
                  message.role === "user"
                    ? "border-white/10 bg-white/[0.04]"
                    : "border-emerald-400/20 bg-emerald-400/10 text-emerald-300",
                )}
              >
                {message.role === "user" ? <User className="size-3.5" /> : <Bot className="size-3.5" />}
              </span>
              <div className={cn("max-w-[85%] space-y-2", message.role === "user" && "text-right")}>
                {message.trace?.length ? (
                  <div className="flex flex-wrap gap-1">
                    {message.trace.map((step, i) => (
                      <Badge key={i} variant="outline" title={step.specialist_steps.join(", ")}>
                        {AGENT_LABELS[step.tool] ?? step.tool}
                        {step.specialist_steps.length ? ` · ${step.specialist_steps.join(", ")}` : ""}
                      </Badge>
                    ))}
                  </div>
                ) : null}
                {message.notices?.map((notice) => (
                  <p
                    key={notice}
                    className="rounded-lg border border-amber-400/20 bg-amber-400/[0.06] px-3 py-1.5 text-left text-xs text-amber-200"
                  >
                    {notice}
                  </p>
                ))}
                <div
                  className={cn(
                    "whitespace-pre-wrap rounded-xl px-4 py-3 text-left text-sm leading-6",
                    message.role === "user" ? "bg-emerald-400/10 text-emerald-50" : "bg-white/[0.03] text-zinc-200",
                  )}
                >
                  {message.text}
                </div>
              </div>
            </div>
          ))}

          {pending.length ? (
            <div className="rounded-xl border border-amber-400/25 bg-amber-400/[0.05] p-4 text-sm">
              <p className="font-medium text-amber-200">Approval needed</p>
              <div className="mt-3 space-y-4">
                {pending.map((item) => (
                  <ApprovalCard key={item.interrupt_id} item={item} />
                ))}
              </div>
              <div className="mt-3 flex gap-2">
                <Button size="sm" onClick={() => decide.mutate({ decision: "approve" })} disabled={busy}>
                  <Check /> Approve
                </Button>
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => decide.mutate({ decision: "reject" })}
                  disabled={busy}
                >
                  <X /> Reject
                </Button>
              </div>
            </div>
          ) : null}

          {busy ? (
            <p className="flex items-center gap-2 text-xs text-zinc-500">
              <Loader2 className="size-3.5 animate-spin" /> Agents are working… this can take up to
              30 seconds.
            </p>
          ) : null}
          <div ref={bottom} />
        </div>

        <form
          className="flex items-end gap-2 border-t border-white/[0.06] p-4"
          onSubmit={(event) => {
            event.preventDefault();
            send(input);
          }}
        >
          <TextArea
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey) {
                event.preventDefault();
                send(input);
              }
            }}
            placeholder={pending.length ? "Approve or reject the pending action first" : "Message the copilot…"}
            className="min-h-11"
            rows={1}
            maxLength={4000}
            disabled={busy || pending.length > 0}
          />
          <Button type="submit" size="icon" disabled={busy || !input.trim() || pending.length > 0}>
            <Send />
          </Button>
        </form>
      </Card>

      <ErrorNote message={readableError(chat.error) ?? readableError(decide.error)} />
    </div>
  );
}

function ApprovalCard({ item }: { item: PendingApproval }) {
  const preview = item.preview;
  const fallback =
    item.tool === "apply_resume_improvements"
      ? "Apply the proposed rewrites to your saved resume"
      : item.tool === "accept_roadmap"
        ? "Accept this roadmap as your active plan"
        : item.tool;
  return (
    <div className="text-xs text-zinc-300">
      <p className="text-sm text-zinc-100">{preview?.title ?? fallback}</p>
      {preview?.changes.length ? (
        <ol className="mt-2 space-y-2">
          {preview.changes.map((change, index) => (
            <li key={index} className="rounded-lg border border-white/[0.07] bg-black/20 p-3">
              <p className="mb-1.5 font-mono text-[10px] uppercase tracking-wider text-zinc-500">
                {change.label}
              </p>
              {change.before !== null ? (
                <p className="rounded bg-rose-400/[0.07] px-2 py-1 leading-5 text-rose-200/90">
                  <span className="sr-only">Before: </span>
                  <span aria-hidden className="mr-1.5 font-mono text-rose-300/70">−</span>
                  {change.before}
                </p>
              ) : null}
              {change.after !== null ? (
                <p className="mt-1 rounded bg-emerald-400/[0.07] px-2 py-1 leading-5 text-emerald-100">
                  <span className="sr-only">After: </span>
                  <span aria-hidden className="mr-1.5 font-mono text-emerald-300/70">+</span>
                  {change.after}
                </p>
              ) : null}
            </li>
          ))}
        </ol>
      ) : null}
      {preview?.notes.map((note) => (
        <p key={note} className="mt-2 text-zinc-400">
          {note}
        </p>
      ))}
    </div>
  );
}
