/**
 * Research AI Quest — API Client
 * Automatic bearer token injection, error mapping, and stream URL resolution.
 */

import { API_BASE } from './endpoints';
import { supabase } from '../lib/supabase';
import type { ApiErrorPayload } from './types';

export class ApiError extends Error {
  status: number;
  error_code?: string;
  request_id?: string;
  details?: Record<string, unknown> | null;

  constructor(payload: ApiErrorPayload, status: number) {
    super(payload.detail || `HTTP ${status}`);
    this.name = 'ApiError';
    this.status = status;
    this.error_code = payload.error_code;
    this.request_id = payload.request_id;
    this.details = payload.details;
  }
}

export function getAccessToken(): string | null {
  if (typeof window === 'undefined') return null;

  // 1. Check window.QuestAuth
  const questAuth = (window as unknown as { QuestAuth?: { getAccessToken?: () => string | null } }).QuestAuth;
  if (questAuth?.getAccessToken) {
    const t = questAuth.getAccessToken();
    if (t) return t;
  }

  // 2. Check localStorage quest_active_session
  try {
    const raw = localStorage.getItem('quest_active_session');
    if (raw) {
      const parsed = JSON.parse(raw);
      if (parsed?.access_token) return parsed.access_token;
    }
  } catch (_) {}

  // 3. Check Supabase auth token keys
  for (let i = 0; i < localStorage.length; i++) {
    const key = localStorage.key(i);
    if (key && (key.startsWith('sb-') || key.includes('supabase.auth.token')) && key.endsWith('-auth-token')) {
      try {
        const item = JSON.parse(localStorage.getItem(key) || '{}');
        const token = item?.access_token || item?.currentSession?.access_token;
        if (token) return token;
      } catch (_) {}
    }
  }

  return null;
}

let inflightRefresh: Promise<string | null> | null = null;

function hasStoredRefreshToken(): boolean {
  if (typeof window === 'undefined') return false;
  try {
    const active = localStorage.getItem('quest_active_session');
    if (active) {
      const parsed = JSON.parse(active);
      if (parsed?.refresh_token) return true;
    }
    for (let i = 0; i < localStorage.length; i++) {
      const key = localStorage.key(i);
      if (key && (key.startsWith('sb-') || key.includes('supabase.auth.token')) && key.endsWith('-auth-token')) {
        const item = JSON.parse(localStorage.getItem(key) || '{}');
        if (item?.refresh_token || item?.currentSession?.refresh_token) return true;
      }
    }
  } catch (_) {}
  return false;
}

export async function tryRefreshAccessToken(): Promise<string | null> {
  if (!hasStoredRefreshToken()) return null;
  if (!inflightRefresh) {
    inflightRefresh = supabase.auth
      .refreshSession()
      .then(({ data }) => {
        const nextSession = data?.session;
        if (nextSession?.access_token) {
          try {
            localStorage.setItem('quest_active_session', JSON.stringify(nextSession));
            localStorage.setItem('quest_access_token', nextSession.access_token);
          } catch (_) {}
          return nextSession.access_token;
        }
        return null;
      })
      .catch(() => null)
      .finally(() => {
        inflightRefresh = null;
      });
  }
  return inflightRefresh;
}

export async function request<T = unknown>(
  path: string,
  init: RequestInit = {},
  _retried = false
): Promise<{ data: T; status: number; headers: Headers }> {
  const url = path.startsWith('http') ? path : `${API_BASE}${path}`;
  const headers = new Headers(init.headers || {});

  const token = getAccessToken();
  if (token && !headers.has('Authorization')) {
    headers.set('Authorization', `Bearer ${token}`);
  }

  // Auto set Content-Type unless multipart FormData
  if (init.body && !(init.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }

  let res = await fetch(url, { ...init, headers });

  if (res.status === 401 && !_retried && token) {
    const refreshedToken = await tryRefreshAccessToken();
    if (refreshedToken) {
      const retryHeaders = new Headers(headers);
      retryHeaders.set('Authorization', `Bearer ${refreshedToken}`);
      res = await fetch(url, { ...init, headers: retryHeaders });
    }
  }

  if (!res.ok) {
    let errPayload: ApiErrorPayload;
    try {
      errPayload = await res.json();
    } catch (_) {
      errPayload = { detail: res.statusText || `Request failed with status ${res.status}` };
    }
    throw new ApiError(errPayload, res.status);
  }

  // Handle empty bodies (204 No Content, DELETE, etc.)
  if (res.status === 204) {
    return { data: null as unknown as T, status: res.status, headers: res.headers };
  }

  const contentType = res.headers.get('content-type') || '';
  if (contentType.includes('application/json')) {
    const json = await res.json();
    return { data: json, status: res.status, headers: res.headers };
  }

  const text = await res.text();
  return { data: text as unknown as T, status: res.status, headers: res.headers };
}

export const api = {
  get: <T = unknown>(path: string, init?: RequestInit) => request<T>(path, { ...init, method: 'GET' }),
  post: <T = unknown>(path: string, body?: unknown, init?: RequestInit) =>
    request<T>(path, {
      ...init,
      method: 'POST',
      body: body instanceof FormData ? body : body ? JSON.stringify(body) : undefined,
    }),
  put: <T = unknown>(path: string, body?: unknown, init?: RequestInit) =>
    request<T>(path, {
      ...init,
      method: 'PUT',
      body: body instanceof FormData ? body : body ? JSON.stringify(body) : undefined,
    }),
  patch: <T = unknown>(path: string, body?: unknown, init?: RequestInit) =>
    request<T>(path, {
      ...init,
      method: 'PATCH',
      body: body instanceof FormData ? body : body ? JSON.stringify(body) : undefined,
    }),
  delete: <T = unknown>(path: string, init?: RequestInit) => request<T>(path, { ...init, method: 'DELETE' }),
};

export function apiError(e: unknown): string {
  if (e instanceof ApiError) return e.message;
  if (e instanceof Error) return e.message;
  if (typeof e === 'string') return e;
  return 'An unexpected error occurred.';
}

export function streamUrl(sessionId: string): string {
  return `${API_BASE}/research/${sessionId}/events`;
}

function triggerBlobDownload(blob: Blob, filename: string): void {
  const downloadUrl = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = downloadUrl;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  window.setTimeout(() => URL.revokeObjectURL(downloadUrl), 1000);
}

async function fetchWithAuthRetry(url: string, init: RequestInit): Promise<Response> {
  const send = (token: string | null) => {
    const headers = new Headers(init.headers);
    if (token) headers.set('Authorization', `Bearer ${token}`);
    return fetch(url, { ...init, headers });
  };

  let res = await send(getAccessToken());
  if (res.status === 401) {
    const refreshed = await tryRefreshAccessToken();
    if (refreshed) {
      res = await send(refreshed);
    }
  }
  return res;
}

async function extractFetchError(res: Response, fallbackPrefix: string): Promise<string> {
  try {
    const text = await res.text();
    if (text) {
      try {
        const parsed = JSON.parse(text) as { detail?: unknown; message?: unknown };
        if (typeof parsed.detail === 'string' && parsed.detail.trim()) {
          return parsed.detail.trim();
        }
        if (typeof parsed.message === 'string' && parsed.message.trim()) {
          return parsed.message.trim();
        }
      } catch (_) {
        if (text.trim()) return text.trim().slice(0, 240);
      }
    }
  } catch (_) {}
  return `${fallbackPrefix} (${res.status}): ${res.statusText || 'Request failed'}`;
}

export interface DownloadExportOptions {
  content?: string;
  topic?: string;
  citationStyle?: 'apa' | 'mla' | 'harvard';
}

export async function downloadExport(
  sessionId: string,
  format: 'markdown' | 'pdf' | 'docx',
  options?: DownloadExportOptions
): Promise<void> {
  const fmt = format === 'markdown' ? 'md' : format;
  const payload = {
    format: fmt,
    citation_style: options?.citationStyle ?? 'apa',
    ...(options?.content ? { content: options.content } : {}),
    ...(options?.topic ? { topic: options.topic } : {}),
  };

  // Prefer the PostgreSQL-backed session export route (works across container restarts
  // and accepts both 32-hex IDs and hyphenated UUIDs).
  let res = await fetchWithAuthRetry(
    `${API_BASE}/sessions/${encodeURIComponent(sessionId)}/export`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }
  );

  // Legacy fallback: resolve report_id if session export is unavailable
  if (!res.ok && res.status === 404 && !options?.content) {
    let reportId: string | null = null;
    try {
      const repRes = await fetchWithAuthRetry(`${API_BASE}/research/${encodeURIComponent(sessionId)}/reports`, {
        method: 'GET',
        headers: { 'Content-Type': 'application/json' },
      });
      if (repRes.ok) {
        const repJson = await repRes.json();
        const reports = repJson?.reports ?? repJson ?? [];
        const first = Array.isArray(reports) ? reports[0] : reports;
        reportId = first?.id ?? first?.report_id ?? null;
      }
    } catch (_) {}

    if (reportId) {
      res = await fetchWithAuthRetry(
        `${API_BASE}/reports/${encodeURIComponent(reportId)}/export`,
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ format: fmt, citation_style: options?.citationStyle ?? 'apa' }),
        }
      );
    }
  }

  if (!res.ok) {
    throw new Error(await extractFetchError(res, 'Export download failed'));
  }

  const blob = await res.blob();
  if (!blob || blob.size === 0) {
    throw new Error('Export returned an empty file.');
  }
  const disposition = res.headers.get('Content-Disposition') || '';
  const match = disposition.match(/filename="?([^"]+)"?/);
  const filename = match ? match[1] : `research-${sessionId.slice(0, 12)}.${fmt}`;
  triggerBlobDownload(blob, filename);
}

export async function downloadComparisonExport(
  comparisonId: string,
  format: 'markdown' | 'pdf' | 'docx'
): Promise<void> {
  const fmt = format === 'markdown' ? 'md' : format;
  const res = await fetchWithAuthRetry(
    `${API_BASE}/report-comparisons/${encodeURIComponent(comparisonId)}/export?format=${encodeURIComponent(fmt)}`,
    { method: 'GET' }
  );

  if (!res.ok) {
    throw new Error(await extractFetchError(res, 'Comparison export failed'));
  }

  const blob = await res.blob();
  if (!blob || blob.size === 0) {
    throw new Error('Comparison export returned an empty file.');
  }
  const disposition = res.headers.get('Content-Disposition') || '';
  const match = disposition.match(/filename="?([^"]+)"?/);
  const filename = match ? match[1] : `comparison_${comparisonId.slice(0, 8)}.${fmt}`;
  triggerBlobDownload(blob, filename);
}

