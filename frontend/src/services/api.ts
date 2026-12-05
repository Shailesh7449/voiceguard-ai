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
  ProcessingJob,
  ProcessingJobListResponse,
  ViolationListResponse,
} from "../types/api";

const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/+$/, "");
const SESSION_KEY_STORAGE = "vg_operator_api_key";
const DEMO_MODE_STORAGE = "vg_demo_mode";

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
      sessionStorage.removeItem(DEMO_MODE_STORAGE);
    } else {
      sessionStorage.removeItem(SESSION_KEY_STORAGE);
    }
  } catch {
    // Ignore storage unavailability
  }
}

export function isDemoMode(): boolean {
  try {
    return sessionStorage.getItem(DEMO_MODE_STORAGE) === "true";
  } catch {
    return false;
  }
}

export function setDemoMode(enabled: boolean): void {
  try {
    if (enabled) {
      sessionStorage.setItem(DEMO_MODE_STORAGE, "true");
      sessionStorage.removeItem(SESSION_KEY_STORAGE);
    } else {
      sessionStorage.removeItem(DEMO_MODE_STORAGE);
    }
  } catch {
    // Ignore storage unavailability
  }
}

function prefix(): string {
  return isDemoMode() ? "/api/v1/demo" : "/api/v1";
}

function assertWritable(actionName: string): void {
  if (isDemoMode()) {
    throw new ApiError(
      403,
      `Read-only Recruiter Demo Mode: "${actionName}" requires Operator Login.`
    );
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (!isDemoMode()) {
    const apiKey = getOperatorApiKey();
    if (apiKey) {
      headers.set("X-API-Key", apiKey);
    }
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
    return request<HealthResponse>(`${prefix()}/health`);
  },

  getOverviewMetrics(): Promise<OverviewMetrics> {
    return request<OverviewMetrics>(`${prefix()}/metrics/overview`);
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
    return request<CallListResponse>(`${prefix()}/calls${suffix}`);
  },

  getCall(callId: string): Promise<CallDetail> {
    return request<CallDetail>(`${prefix()}/calls/${encodeURIComponent(callId)}`);
  },

  async fetchCallAudioBlobUrl(callId: string): Promise<string> {
    const headers = new Headers();
    if (!isDemoMode()) {
      const apiKey = getOperatorApiKey();
      if (apiKey) {
        headers.set("X-API-Key", apiKey);
      }
    }
    const resp = await fetch(
      `${API_BASE_URL}${prefix()}/calls/${encodeURIComponent(callId)}/audio`,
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
    auto_process?: boolean;
  }): Promise<CallDetail> {
    assertWritable("Ingest Transcript");
    const suffix = payload.auto_process ? "?auto_process=true" : "";
    const { auto_process: _omit, ...bodyPayload } = payload;
    return request<CallDetail>(`/api/v1/calls${suffix}`, {
      method: "POST",
      body: JSON.stringify(bodyPayload),
    });
  },

  ingestAudio(params: {
    file: File;
    external_call_id?: string;
    idempotency_key?: string;
    agent_id?: string;
    language?: string;
    auto_process?: boolean;
    onUploadProgress?: (loadedBytes: number, totalBytes: number, pct: number | null) => void;
  }): Promise<CallDetail> {
    assertWritable("Ingest Audio");
    const form = new FormData();
    form.append("file", params.file);
    if (params.external_call_id) form.append("external_call_id", params.external_call_id);
    if (params.idempotency_key) form.append("idempotency_key", params.idempotency_key);
    if (params.agent_id) form.append("agent_id", params.agent_id);
    if (params.language) form.append("language", params.language);
    const suffix = params.auto_process ? "?auto_process=true" : "";

    return new Promise<CallDetail>((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open("POST", `${API_BASE_URL}/api/v1/calls${suffix}`);

      if (!isDemoMode()) {
        const apiKey = getOperatorApiKey();
        if (apiKey) {
          xhr.setRequestHeader("X-API-Key", apiKey);
        }
      }

      if (xhr.upload && params.onUploadProgress) {
        xhr.upload.onprogress = (ev) => {
          if (ev.lengthComputable && ev.total > 0) {
            const pct = Math.max(0, Math.min(100, Math.round((ev.loaded / ev.total) * 100)));
            params.onUploadProgress?.(ev.loaded, ev.total, pct);
          } else {
            params.onUploadProgress?.(ev.loaded, ev.total, null);
          }
        };
      }

      xhr.onload = () => {
        const raw = xhr.responseText ?? "";
        let parsed: Record<string, unknown> | null = null;
        if (raw) {
          try {
            parsed = JSON.parse(raw) as Record<string, unknown>;
          } catch {
            parsed = null;
          }
        }
        if (xhr.status >= 200 && xhr.status < 300 && parsed) {
          params.onUploadProgress?.(params.file.size, params.file.size, 100);
          resolve(parsed as unknown as CallDetail);
          return;
        }
        let detail = `HTTP ${xhr.status}`;
        if (parsed?.detail) {
          detail =
            typeof parsed.detail === "string"
              ? parsed.detail
              : JSON.stringify(parsed.detail);
        }
        reject(new ApiError(xhr.status || 0, detail));
      };

      xhr.onerror = () => {
        reject(new ApiError(0, "Network error while uploading audio file."));
      };

      xhr.onabort = () => {
        reject(new ApiError(0, "Audio upload was aborted."));
      };

      xhr.send(form);
    });
  },

  listJobs(limit = 50): Promise<ProcessingJobListResponse> {
    return request<ProcessingJobListResponse>(`${prefix()}/jobs?limit=${limit}`);
  },

  retryJob(jobId: string): Promise<ProcessingJob> {
    assertWritable("Retry Processing Job");
    return request<ProcessingJob>(`/api/v1/jobs/${encodeURIComponent(jobId)}/retry`, {
      method: "POST",
    });
  },

  retryCall(callId: string): Promise<CallDetail> {
    assertWritable("Retry Call Processing");
    return request<CallDetail>(`/api/v1/calls/${encodeURIComponent(callId)}/retry`, {
      method: "POST",
    });
  },

  transcribeCall(callId: string, force = false): Promise<CallDetail> {
    assertWritable("Transcribe Audio");
    return request<CallDetail>(
      `/api/v1/calls/${encodeURIComponent(callId)}/transcribe?force=${force}`,
      { method: "POST" }
    );
  },

  triggerAudit(callId: string, asyncMode = false): Promise<AuditRunDetail> {
    assertWritable("Trigger Audit");
    return request<AuditRunDetail>(`/api/v1/calls/${encodeURIComponent(callId)}/audit`, {
      method: "POST",
      body: JSON.stringify({ async_mode: asyncMode }),
    });
  },

  listAudits(limit = 50): Promise<AuditRunListResponse> {
    return request<AuditRunListResponse>(`${prefix()}/audits?limit=${limit}`);
  },

  getAudit(auditRunId: string): Promise<AuditRunDetail> {
    return request<AuditRunDetail>(`${prefix()}/audits/${encodeURIComponent(auditRunId)}`);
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
    return request<ViolationListResponse>(`${prefix()}/violations?${qs.toString()}`);
  },

  listEscalations(status?: string): Promise<EscalationListResponse> {
    const suffix = status ? `?status=${encodeURIComponent(status)}` : "";
    return request<EscalationListResponse>(`${prefix()}/escalations${suffix}`);
  },

  acknowledgeEscalation(escalationId: string): Promise<EscalationRecord> {
    assertWritable("Acknowledge Escalation");
    return request<EscalationRecord>(
      `/api/v1/escalations/${encodeURIComponent(escalationId)}/acknowledge`,
      { method: "POST" }
    );
  },

  resolveEscalation(escalationId: string): Promise<EscalationRecord> {
    assertWritable("Resolve Escalation");
    return request<EscalationRecord>(
      `/api/v1/escalations/${encodeURIComponent(escalationId)}/resolve`,
      { method: "POST" }
    );
  },

  listPolicies(activeOnly = false): Promise<PolicyListResponse> {
    return request<PolicyListResponse>(`${prefix()}/policies?active_only=${activeOnly}`);
  },

  createPolicy(payload: PolicyCreatePayload): Promise<Policy> {
    assertWritable("Create Policy");
    return request<Policy>("/api/v1/policies", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  togglePolicy(policyId: number, isActive: boolean): Promise<Policy> {
    assertWritable("Toggle Policy");
    return request<Policy>(`/api/v1/policies/${policyId}`, {
      method: "PATCH",
      body: JSON.stringify({ is_active: isActive }),
    });
  },
};
