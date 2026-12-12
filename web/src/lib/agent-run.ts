import type { AgentRunRequest, AgentRunResult, AgentStep } from "@/lib/api";

export type AgentRunOptions = Omit<AgentRunRequest, "resume_id">;

export interface AgentRunState {
  running: boolean;
  steps: Record<string, AgentStep>;
  result: AgentRunResult | null;
  error: string | null;
  startedAt: number | null;
  finishedAt: number | null;
}

export const emptyRun: AgentRunState = {
  running: false,
  steps: {},
  result: null,
  error: null,
  startedAt: null,
  finishedAt: null,
};
