import type {
  AuditRunDetail,
  AuditRunListResponse,
  CallDetail,
  CallListResponse,
  EscalationListResponse,
  EscalationRecord,
  HealthResponse,
  OverviewMetrics,
  Policy,
  PolicyCreatePayload,
  PolicyListResponse,
  ViolationListResponse,
} from "../types/api";

const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/+$/, "");
const SESSION_KEY_STORAGE = "vg_operator_api_key";

export class ApiError extends Error {
  status: number;
  detail: string;

  constructor(status: number, detail: string) {
    super(detail);
    this.status = status;
    this.detail = detail;
  }
}

export function getOperatorApiKey(): string {
  try {
    return sessionStorage.getItem(SESSION_KEY_STORAGE) ?? "";
  } catch {
    return "";
  }
}

export function setOperatorApiKey(key: string): void {
  try {
    const trimmed = key.trim();
    if (trimmed) {
      sessionStorage.setItem(SESSION_KEY_STORAGE, trimmed);
    } else {
      sessionStorage.removeItem(SESSION_KEY_STORAGE);
    }
  } catch {
    // Ignore storage unavailability
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  const apiKey = getOperatorApiKey();
  if (apiKey) {
    headers.set("X-API-Key", apiKey);
  }
  if (init.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const resp = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    headers,
  });

  if (!resp.ok) {
    let detail = `HTTP ${resp.status}`;
    try {
      const payload = await resp.json();
      if (typeof payload?.detail === "string") {
        detail = payload.detail;
      } else if (payload?.detail) {
        detail = JSON.stringify(payload.detail);
      }
    } catch {
      // Keep status text
    }
    throw new ApiError(resp.status, detail);
  }

  return (await resp.json()) as T;
}

export const apiClient = {
  getHealth(): Promise<HealthResponse> {
    return request<HealthResponse>("/api/v1/health");
  },

  getOverviewMetrics(): Promise<OverviewMetrics> {
    return request<OverviewMetrics>("/api/v1/metrics/overview");
  },

  listCalls(params?: {
    limit?: number;
    offset?: number;
    status?: string;
    source_type?: string;
  }): Promise<CallListResponse> {
    const qs = new URLSearchParams();
    if (params?.limit) qs.set("limit", String(params.limit));
    if (params?.offset) qs.set("offset", String(params.offset));
    if (params?.status) qs.set("status", params.status);
    if (params?.source_type) qs.set("source_type", params.source_type);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return request<CallListResponse>(`/api/v1/calls${suffix}`);
  },

  getCall(callId: string): Promise<CallDetail> {
    return request<CallDetail>(`/api/v1/calls/${encodeURIComponent(callId)}`);
  },

  async fetchCallAudioBlobUrl(callId: string): Promise<string> {
    const headers = new Headers();
    const apiKey = getOperatorApiKey();
    if (apiKey) {
      headers.set("X-API-Key", apiKey);
    }
    const resp = await fetch(
      `${API_BASE_URL}/api/v1/calls/${encodeURIComponent(callId)}/audio`,
      { headers }
    );
    if (!resp.ok) {
      throw new ApiError(resp.status, "Unable to stream audio recording.");
    }
    const blob = await resp.blob();
    return URL.createObjectURL(blob);
  },

  ingestTranscript(payload: {
    external_call_id?: string;
    idempotency_key?: string;
    agent_id?: string;
    transcript_text: string;
  }): Promise<CallDetail> {
    return request<CallDetail>("/api/v1/calls", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  ingestAudio(params: {
    file: File;
    external_call_id?: string;
    idempotency_key?: string;
    agent_id?: string;
    language?: string;
  }): Promise<CallDetail> {
    const form = new FormData();
    form.append("file", params.file);
    if (params.external_call_id) form.append("external_call_id", params.external_call_id);
    if (params.idempotency_key) form.append("idempotency_key", params.idempotency_key);
    if (params.agent_id) form.append("agent_id", params.agent_id);
    if (params.language) form.append("language", params.language);
    return request<CallDetail>("/api/v1/calls", {
      method: "POST",
      body: form,
    });
  },

  transcribeCall(callId: string, force = false): Promise<CallDetail> {
    return request<CallDetail>(
      `/api/v1/calls/${encodeURIComponent(callId)}/transcribe?force=${force}`,
      { method: "POST" }
    );
  },

  triggerAudit(callId: string, asyncMode = false): Promise<AuditRunDetail> {
    return request<AuditRunDetail>(`/api/v1/calls/${encodeURIComponent(callId)}/audit`, {
      method: "POST",
      body: JSON.stringify({ async_mode: asyncMode }),
    });
  },

  listAudits(limit = 50): Promise<AuditRunListResponse> {
    return request<AuditRunListResponse>(`/api/v1/audits?limit=${limit}`);
  },

  getAudit(auditRunId: string): Promise<AuditRunDetail> {
    return request<AuditRunDetail>(`/api/v1/audits/${encodeURIComponent(auditRunId)}`);
  },

  listViolations(params?: {
    severity?: string;
    category?: string;
    search?: string;
    escalated?: string;
    limit?: number;
  }): Promise<ViolationListResponse> {
    const qs = new URLSearchParams();
    if (params?.severity) qs.set("severity", params.severity);
    if (params?.category) qs.set("category", params.category);
    if (params?.search) qs.set("search", params.search);
    if (params?.escalated === "true" || params?.escalated === "false") {
      qs.set("escalated", params.escalated);
    }
    qs.set("limit", String(params?.limit ?? 100));
    return request<ViolationListResponse>(`/api/v1/violations?${qs.toString()}`);
  },

  listEscalations(status?: string): Promise<EscalationListResponse> {
    const suffix = status ? `?status=${encodeURIComponent(status)}` : "";
    return request<EscalationListResponse>(`/api/v1/escalations${suffix}`);
  },

  acknowledgeEscalation(escalationId: string): Promise<EscalationRecord> {
    return request<EscalationRecord>(
      `/api/v1/escalations/${encodeURIComponent(escalationId)}/acknowledge`,
      { method: "POST" }
    );
  },

  resolveEscalation(escalationId: string): Promise<EscalationRecord> {
    return request<EscalationRecord>(
      `/api/v1/escalations/${encodeURIComponent(escalationId)}/resolve`,
      { method: "POST" }
    );
  },

  listPolicies(activeOnly = false): Promise<PolicyListResponse> {
    return request<PolicyListResponse>(`/api/v1/policies?active_only=${activeOnly}`);
  },

  createPolicy(payload: PolicyCreatePayload): Promise<Policy> {
    return request<Policy>("/api/v1/policies", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  togglePolicy(policyId: number, isActive: boolean): Promise<Policy> {
    return request<Policy>(`/api/v1/policies/${policyId}`, {
      method: "PATCH",
      body: JSON.stringify({ is_active: isActive }),
    });
  },
};
