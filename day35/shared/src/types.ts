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

export type LightRole = "key" | "fill" | "rim" | "window" | "practical";

export type FramingKind = "closeup" | "medium" | "wide" | "detail";

export type LightPreset = "original" | "golden_hour" | "cool_daylight" | "dramatic_studio";

export type TimelineKind = "prep" | "shot" | "relight";

export interface CameraSetup {
  focalLengthMm: number;
  aperture: string;
  shutter: string;
  iso: number;
  whiteBalanceK: number;
  note: string;
}

export interface LightSource {
  id: string;
  role: LightRole;
  label: string;
  x: number;
  y: number;
  angleDeg: number;
  kelvin: number;
  modifier: string;
  power: string;
  distanceM: number;
  tip: string;
}

export interface LightingSetup {
  sources: LightSource[];
  subject: { x: number; y: number; facingDeg: number };
  cameraPos: { x: number; y: number };
}

export interface StoryboardShot {
  id: string;
  order: number;
  title: string;
  framing: FramingKind;
  lensMm: number;
  angle: string;
  poseCue: string;
  lightingNote: string;
  durationMin: number;
  done: boolean;
}

export interface TimelineBlock {
  id: string;
  startMin: number;
  endMin: number;
  label: string;
  kind: TimelineKind;
  shotId?: string;
}

export interface CallSheet {
  checklist: string[];
  backupPlan: string;
  vkPromoCaption: string;
}

export interface ShootPlan {
  briefId: string;
  preset: LightPreset;
  degraded: boolean;
  degradedReason?: string;
  generatedAt: string;
  camera: CameraSetup;
  lightingSetup: LightingSetup;
  storyboard: StoryboardShot[];
  timeline: TimelineBlock[];
  callSheet: CallSheet;
}

export interface ShootPlanSuccess {
  ok: true;
  plan: ShootPlan | null;
  cached?: boolean;
}

export interface HealthResponse {
  ok: true;
  service: "day35-shoot-plan";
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
  getShootPlan(id: string): Promise<ShootPlanSuccess | ErrorBody>;
  createShootPlan(id: string, preset?: LightPreset): Promise<ShootPlanSuccess | ErrorBody>;
  markShot(id: string, shotId: string, done: boolean): Promise<ShootPlanSuccess | ErrorBody>;
}
