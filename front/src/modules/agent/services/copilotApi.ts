import { apiFetch } from "@/modules/shared/services/api";

const RAW_API_URL = import.meta.env.VITE_API_URL || "";
const API_URL = typeof window !== "undefined" && RAW_API_URL.includes("backend") ? "" : RAW_API_URL;

export interface CopilotSuggestion {
  call_id: string;
  campaign_id: string;
  trigger_type: string;
  primary_signal: string;
  protocol_applied: string;
  recommended_action: string;
  suggested_phrase: string;
  confidence: number;
  model_used: string;
  latency_ms: number;
  evidence: string;
}

export interface CopilotTurnResponse {
  has_suggestion: boolean;
  suggestion?: CopilotSuggestion | null;
  accumulated_risk: number;
  accumulated_interest: number;
  status: string;
}

export interface CopilotHealthResponse {
  status: string;
  module: string;
  deterministic_engine: boolean;
  llm_enrichment_enabled: boolean;
}

export const copilotApi = {
  async getSuggestion(params: {
    text: string;
    call_id: string;
    campaign_id?: string;
    text_window?: string[];
    speaker?: string;
    accumulated_risk?: number;
    accumulated_interest?: number;
  }): Promise<CopilotTurnResponse> {
    return apiFetch<CopilotTurnResponse>(`${API_URL}/v1/copilot/suggest`, {
      method: "POST",
      body: JSON.stringify(params),
    });
  },
  async checkHealth(): Promise<CopilotHealthResponse> {
    return apiFetch<CopilotHealthResponse>(`${API_URL}/v1/copilot/health`);
  },
  async endCall(callId: string): Promise<{
    status: string;
    call_id: string;
    pushed_to_speech_analytics: boolean;
    turns_count: number;
  }> {
    return apiFetch(`${API_URL}/v1/copilot/calls/${encodeURIComponent(callId)}/end`, {
      method: "POST",
    });
  },
};
