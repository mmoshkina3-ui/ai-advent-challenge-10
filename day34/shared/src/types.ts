export type Channel = "web" | "mobile";

export type BriefStatus = "draft" | "ready";

export interface Shot {
  title: string;
  framing: string;
}

export interface Brief {
  id: string;
  title: string;
  idea: string;
  mood: string;
  people: number;
  lighting: string;
  location: string;
  status: BriefStatus;
  shots: Shot[];
}

export interface ChatTurn {
  role: "user" | "assistant";
  content: string;
}

export interface AskRequest {
  message: string;
  history?: ChatTurn[];
  channel: Channel;
  userId?: string;
  profile?: "baseline" | "optimized";
}

export interface ToolTraceItem {
  name: string;
  ok: boolean;
  summary: string;
}

export interface Citation {
  id: string;
  title: string;
}

export interface BriefPreview {
  id?: string;
  title?: string;
  idea?: string;
  mood?: string;
  people?: number;
  lighting?: string;
  location?: string;
  status?: BriefStatus;
  shots?: Shot[];
}

export interface PendingChange {
  actionId: string;
  kind: "create_brief" | "update_brief";
  summary: string;
  preview: BriefPreview;
}

export interface AskSuccess {
  ok: true;
  model: string;
  reply: string;
  channel: Channel;
  pending: PendingChange | null;
  tools: ToolTraceItem[];
  citations: Citation[];
  cached?: boolean;
  modelTier?: "cheap" | "primary";
  degraded?: boolean;
  degradedReason?: string;
  profile?: "baseline" | "optimized";
}

export type ErrorCode = "validation" | "no_key" | "upstream" | "network" | "not_found" | "conflict" | "rate_limited" | "budget_exceeded" | "queue_full";

export interface ErrorBody {
  ok: false;
  code: ErrorCode;
  error: string;
}

export type Decision = "confirm" | "reject";

export interface ConfirmRequest {
  actionId: string;
  decision: Decision;
}

export interface ConfirmSuccess {
  ok: true;
  decision: Decision;
  applied: boolean;
  brief: Brief | null;
  message: string;
}

export interface HealthResponse {
  ok: true;
  service: "day34-resilient";
  model: string;
  modelConfigured: boolean;
}

export type HealthResult = HealthResponse | { ok: false; code: "network" | "upstream"; error: string };

export interface BriefListSuccess {
  ok: true;
  briefs: Brief[];
}

export interface AssistantClient {
  health(): Promise<HealthResult>;
  listBriefs(): Promise<BriefListSuccess | ErrorBody>;
  ask(request: AskRequest): Promise<AskSuccess | ErrorBody>;
  confirm(request: ConfirmRequest): Promise<ConfirmSuccess | ErrorBody>;
}
