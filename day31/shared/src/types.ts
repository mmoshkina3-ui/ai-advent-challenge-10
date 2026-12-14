export interface BriefRequest {
  idea: string;
  mood?: string;
  people?: number;
}

export interface Shot {
  title: string;
  framing: string;
  note: string;
}

export interface BriefPlan {
  summary: string;
  lighting: string;
  location: string;
  shots: Shot[];
}

export interface BriefSuccess {
  ok: true;
  model: string;
  plan: BriefPlan;
}

export type BriefErrorCode = "validation" | "no_key" | "upstream" | "bad_model_json" | "network";

export interface BriefErrorBody {
  ok: false;
  code: BriefErrorCode;
  error: string;
}

export interface HealthResponse {
  ok: true;
  service: "day31-brief";
  model: string;
  modelConfigured: boolean;
}

export type HealthResult = HealthResponse | { ok: false; code: "network" | "upstream"; error: string };

export interface BriefFormInput {
  idea: string;
  mood?: string;
  people?: string;
}

export interface BriefClient {
  health(): Promise<HealthResult>;
  createBrief(request: BriefRequest): Promise<BriefSuccess | BriefErrorBody>;
}
