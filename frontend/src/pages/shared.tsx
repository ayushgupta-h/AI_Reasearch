import React, {
  forwardRef, useCallback, useEffect, useMemo, useRef, useState,
  type ButtonHTMLAttributes, type FormEvent, type InputHTMLAttributes,
  type ReactNode, type TextareaHTMLAttributes
} from 'react';
import { createPortal } from 'react-dom';
import {
  Link, Navigate, NavLink, Outlet, useLocation,
  useNavigate, useParams, useSearchParams
} from 'react-router-dom';
import { QueryClient, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { AnimatePresence, motion } from 'framer-motion';
import {
  MessageContent,
  ChatGptResearchTurn,
  formatChatMarkdown,
  extractCitedNumbers,
} from '../components/ResearchChatMessage';
import {
  Activity, AlertTriangle, ArrowUp, Brain, Check, ChevronRight, ExternalLink,
  FileDown, FileText, Files, FolderKanban, GitCompare, History, Loader2, LogOut,
  Menu, Monitor, Moon, PanelLeftClose, PanelLeftOpen, Paperclip, Pencil, Plus,
  RefreshCw, Search, Send, Settings, ShieldCheck, Sun, Trash2, X, UploadCloud,
  CheckCircle2, XCircle, ArrowUpRight, DollarSign, Cpu, Eye, Download, Filter, Clock, Sparkles,
  ArrowLeft, MessageSquare, Copy, ChevronLeft, BookOpen, Layers, Bot,
  ChevronDown, ChevronUp, Scale, ArrowRight, Database, Server, HardDrive, Gauge, Terminal, Radio, Zap, Globe
} from 'lucide-react';

import { ReportViewer } from '../components/ReportViewer';
import { api, apiError, downloadComparisonExport, downloadExport, getAccessToken, streamUrl } from '../api/client';
import { API, API_BASE } from '../api/endpoints';
import type {
  ClaimRecord, Project, ResearchReport, ResearchSession, SourceRef,
  DocumentRecord, ContradictionRecord, MemoryRecord, KnowledgeStats, HealthStatus,
  ProvidersResponse, UsageSummaryResponse, NotificationRecord,
  DocumentCitation, DocumentChatMessage, DocumentConversation, DocumentPreview,
  ReportComparisonRecord, ComparisonDimension, ComparisonDifference, ComparisonOverviewStats,
  ComparisonCitation, ComparisonChatMessage, DashboardOverviewData
} from '../api/types';
import { streamSSE, type SSEMessage } from '../lib/sse';
import { supabaseConfigured } from '../lib/supabase';
import { cn, fmtDate, fmtDuration, titleFromQuery } from '../lib/utils';
import { useAuth } from '../providers/Auth';
import { useTheme, useToast, type Theme as ThemeMode } from '../providers/ui';

/* ============================================================
 * SECTION 1 — QUERY HOOKS + SSE
 * ============================================================ */

export const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false, staleTime: 15_000 } },
});

export const asList = <T,>(d: unknown): T[] => {
  if (Array.isArray(d)) return d as T[];
  const o = d as Record<string, unknown>;
  return ((o?.items ?? o?.sessions ?? o?.projects ?? o?.documents ?? o?.results ?? o?.contradictions ?? []) as T[]) ?? [];
};

export const normalizeSession = (raw: any): ResearchSession => {
  const id = raw?.id || raw?.session_id || raw?.research_id || '';
  const title = (raw?.title || raw?.topic || raw?.query || '').trim();
  const sourcesCount = typeof raw?.sources_count === 'number'
    ? raw.sources_count
    : (Array.isArray(raw?.sources) ? raw.sources.length : (Array.isArray(raw?.search_results_raw) ? raw.search_results_raw.length : 0));
  const claimsCount = typeof raw?.claims_count === 'number'
    ? raw.claims_count
    : (Array.isArray(raw?.claims) ? raw.claims.length : (Array.isArray(raw?.claim_verification_results) ? raw.claim_verification_results.length : 0));
  return {
    ...raw,
    id,
    session_id: raw?.session_id || id,
    title,
    topic: raw?.topic || title,
    query: raw?.query || title,
    timestamp: raw?.timestamp || raw?.created_at,
    sources_count: sourcesCount,
    claims_count: claimsCount,
    project_id: raw?.project_id || null,
  };
};

export function useSessions() {
  return useQuery<ResearchSession[]>({
    queryKey: ['sessions'],
    queryFn: async () => {
      const list = asList<any>((await api.get(API.research.sessions)).data);
      return list.map(normalizeSession);
    },
  });
}

export async function fetchSessionRecord(sessionId: string): Promise<ResearchSession> {
  try {
    const res = await api.get(API.research.session(sessionId));
    return normalizeSession(res.data);
  } catch (e) {
    const listRes = await api.get(API.research.sessions).catch(() => ({ data: [] }));
    const list = asList<any>(listRes.data);
    const match = list.find((s) => s.id === sessionId || s.session_id === sessionId || s.research_id === sessionId);
    if (match) return normalizeSession(match);
    throw e;
  }
}

export function useSession(sessionId?: string) {
  return useQuery<ResearchSession>({
    queryKey: ['session', sessionId],
    enabled: !!sessionId,
    queryFn: () => fetchSessionRecord(sessionId!),
  });
}

export function useSessionMutations() {
  const qc = useQueryClient();
  const invalidate = () => qc.invalidateQueries({ queryKey: ['sessions'] });
  const rename = useMutation({
    mutationFn: ({ id, title }: { id: string; title: string }) =>
      api.patch(API.research.updateSession(id), { title }),
    onSuccess: invalidate,
  });
  const remove = useMutation({
    mutationFn: (id: string) => api.delete(API.research.deleteSession(id)),
    onSuccess: invalidate,
  });
  return { rename, remove };
}

export function useSources(sessionId?: string) {
  return useQuery<SourceRef[]>({
    queryKey: ['sources', sessionId],
    enabled: !!sessionId,
    queryFn: async () => {
      // 1. Try the sources endpoint (PostgreSQL-backed)
      try {
        const res = await api.get(API.sources.bySession(sessionId!));
        const rows = asList<SourceRef>(res.data);
        if (rows.length > 0) return rows;
      } catch (_) {}
      // 2. Fallback: read the session and extract sources from search_results_raw or sources
      try {
        const sessRes = await api.get(API.research.session(sessionId!));
        const sess = sessRes.data as any;
        const raw = sess?.search_results_raw ?? sess?.sources ?? sess?.search_results ?? [];
        if (Array.isArray(raw)) {
          return raw.map((s: any, i: number) => {
            const rawStatus = (s.citation_status || s.status_http || s.status || '').toString().toLowerCase();
            const isVerified = rawStatus === 'verified' || rawStatus === 'live' || rawStatus === '200';
            const isBroken = rawStatus === 'broken' || rawStatus === 'failed' || rawStatus === '404' || rawStatus === '403';
            return {
              id: s.id || s.source_id || `src-${i}`,
              source_id: s.source_id || `src-${i + 1}`,
              title: s.title || s.url || `Source ${i + 1}`,
              url: s.url,
              publisher: s.source_name || s.publisher || s.domain,
              source_type: s.source_type || 'web',
              citation_status: isVerified ? 'verified' : isBroken ? 'broken' : (s.citation_status || 'verified'),
              credibility_score: typeof s.credibility_score === 'number' ? s.credibility_score : null,
              credibility_label: s.credibility_label || null,
              published_at: s.published_at || s.date || null,
            };
          });
        }
      } catch (_) {}
      return [];
    },
  });
}

export function useClaims(sessionId?: string) {
  return useQuery<ClaimRecord[]>({
    queryKey: ['claims', sessionId],
    enabled: !!sessionId,
    queryFn: async () => {
      // 1. Try the claims endpoint (PostgreSQL-backed)
      try {
        const res = await api.get(API.evidence.bySession(sessionId!));
        const rows = asList<ClaimRecord>(res.data);
        if (rows.length > 0) return rows;
      } catch (_) {}
      // 2. Fallback: read the session and extract claims from claims/claim_verification_results
      try {
        const sessRes = await api.get(API.research.session(sessionId!));
        const sess = sessRes.data as any;
        const claims = sess?.claims ?? sess?.claim_verification_results ?? [];
        if (Array.isArray(claims)) {
          return claims.map((c: any, i: number) => ({
            id: c.claim_id || `claim-${i}`,
            claim_id: c.claim_id,
            text: c.text || c.conclusion || c.claim_text,
            verification_status: c.status || c.verification_status || 'unverified',
            status: c.status || c.verification_status,
            confidence: c.confidence,
            claim_type: c.claim_type,
            supporting_evidence: c.supporting_evidence,
            contradicting_evidence: c.contradicting_evidence,
          }));
        }
      } catch (_) {}
      return [];
    },
  });
}

export function useReport(sessionId?: string, directReportPath?: string) {
  return useQuery<{ id: string; title: string; version: number; verification_status: string; content: string } | null>({
    queryKey: ['report', sessionId, directReportPath],
    enabled: !!sessionId,
    queryFn: async () => {
      if (!sessionId) return null;

      let managedMeta: any = null;
      // Check managed reports/versions first so saved edits & version numbers take priority
      try {
        const repRes = (await api.get(API.reports.bySession(sessionId))).data as any;
        const item = Array.isArray(repRes?.reports) && repRes.reports.length > 0 ? repRes.reports[0] : repRes;
        if (item?.report_id || item?.id) {
          managedMeta = item;
          const repId = String(item.report_id || item.id);
          const directBody = item.content_markdown || item.content || item.markdown;
          if (directBody && typeof directBody === 'string' && directBody.trim().length > 0) {
            return {
              id: repId,
              title: item.title || 'Research Report',
              version: item.version ?? 1,
              verification_status: item.verification_status || item.status || 'verified',
              content: directBody,
            };
          }
          try {
            const verListRes = (await api.get(API.reports.versions(repId))).data as any;
            const versions = Array.isArray(verListRes?.versions) ? verListRes.versions : [];
            if (versions.length > 0) {
              const latest = versions.reduce(
                (best: any, cur: any) => ((cur?.version ?? 0) >= (best?.version ?? 0) ? cur : best),
                versions[versions.length - 1]
              );
              if (latest?.version_id) {
                const detailRes = (await api.get(API.reports.version(repId, String(latest.version_id)))).data as any;
                if (detailRes?.content_markdown && String(detailRes.content_markdown).trim().length > 0) {
                  return {
                    id: repId,
                    title: item.title || 'Research Report',
                    version: detailRes.version ?? item.version ?? 1,
                    verification_status: detailRes.verification_status || item.verification_status || 'verified',
                    content: String(detailRes.content_markdown),
                  };
                }
              }
            }
          } catch (_) {}
        }
      } catch (_) {}

      // Primary session fallback: check the session endpoint which directly provides report_content
      try {
        const sessRes = (await api.get(API.research.session(sessionId))).data as any;
        const content = sessRes?.report_content || sessRes?.content || sessRes?.report || sessRes?.final_report;
        if (content && typeof content === 'string' && content.trim().length > 0) {
          return {
            id: String(managedMeta?.report_id || managedMeta?.id || sessionId),
            title: managedMeta?.title || sessRes?.topic || sessRes?.title || 'Research Report',
            version: managedMeta?.version ?? 1,
            verification_status: managedMeta?.verification_status || 'verified',
            content,
          };
        }
        const reportPath = sessRes?.saved_report_path || sessRes?.report_path;
        if (reportPath) {
          const filename = String(reportPath).replace(/^.*[\\\/]/, '');
          const fileRes = await api.get(API.reports.download(filename));
          if (fileRes.data && typeof fileRes.data === 'string' && fileRes.data.trim().length > 0) {
            return {
              id: String(managedMeta?.report_id || managedMeta?.id || sessionId),
              title: managedMeta?.title || sessRes?.topic || sessRes?.title || 'Research Report',
              version: managedMeta?.version ?? 1,
              verification_status: managedMeta?.verification_status || 'verified',
              content: fileRes.data,
            };
          }
        }
      } catch (_) {}

      // If directReportPath is provided, try downloading immediately
      if (directReportPath) {
        try {
          const filename = String(directReportPath).replace(/^.*[\\\/]/, '');
          const fileRes = await api.get(API.reports.download(filename));
          if (fileRes.data && typeof fileRes.data === 'string' && fileRes.data.trim().length > 0) {
            return {
              id: String(managedMeta?.report_id || managedMeta?.id || sessionId),
              title: managedMeta?.title || 'Research Report',
              version: managedMeta?.version ?? 1,
              verification_status: managedMeta?.verification_status || 'verified',
              content: fileRes.data,
            };
          }
        } catch (_) {}
      }

      // Final fallback: check sessions list
      try {
        const listRes = (await api.get(API.research.sessions)).data as any;
        const list = Array.isArray(listRes) ? listRes : listRes?.sessions || [];
        const match = list.find((s: any) => (s.session_id || s.id) === sessionId);
        const content = match?.report_content || match?.content || match?.report || match?.final_report;
        if (content && typeof content === 'string' && content.trim().length > 0) {
          return {
            id: String(managedMeta?.report_id || managedMeta?.id || sessionId),
            title: managedMeta?.title || match?.topic || match?.title || 'Research Report',
            version: managedMeta?.version ?? 1,
            verification_status: managedMeta?.verification_status || 'verified',
            content,
          };
        }
        const reportPath = match?.saved_report_path || match?.report_path;
        if (reportPath) {
          const filename = String(reportPath).replace(/^.*[\\\/]/, '');
          const fileRes = await api.get(API.reports.download(filename));
          if (fileRes.data) {
            return {
              id: String(managedMeta?.report_id || managedMeta?.id || sessionId),
              title: managedMeta?.title || match?.topic || match?.title || 'Research Report',
              version: managedMeta?.version ?? 1,
              verification_status: managedMeta?.verification_status || 'verified',
              content: typeof fileRes.data === 'string' ? fileRes.data : JSON.stringify(fileRes.data, null, 2),
            };
          }
        }
      } catch (_) {}

      return null;
    },
    retry: 2,
  });
}

export const COMPLETED_DEFAULT_STAGES: StageItem[] = [
  { key: 'planner', label: 'Research Strategy & Plan', status: 'done', detail: 'Objectives defined' },
  { key: 'search', label: 'Search & Source Gathering', status: 'done', detail: 'Evidence retrieved' },
  { key: 'reader', label: 'Deep Web Scraping & Reading', status: 'done', detail: 'Key sources extracted' },
  { key: 'analyst', label: 'Synthesis & Fact-Checking', status: 'done', detail: 'Claims cross-verified' },
  { key: 'writer', label: 'Structured Report Generation', status: 'done', detail: 'Report drafted' },
  { key: 'critic', label: 'Academic Review & Scoring', status: 'done', detail: 'Verified & approved' },
];

export function useProjects() {
  return useQuery<Project[]>({
    queryKey: ['projects'],
    queryFn: async () => asList<Project>((await api.get(API.projects.list)).data),
    retry: false,
  });
}

export type StreamStatus = 'idle' | 'connecting' | 'streaming' | 'reconnecting' | 'done' | 'error';
const TERMINAL = new Set(['completed', 'complete', 'done']);
const ERROR_TERMINAL = new Set(['failed', 'error', 'cancelled', 'canceled', 'aborted']);
const MAX_RETRIES = 5;

export type ResearchDepthMode = 'simple' | 'medium' | 'deep';

export const RESEARCH_MODES: ReadonlyArray<{
  id: ResearchDepthMode;
  label: string;
  range: string;
  icon: typeof Zap;
}> = [
  { id: 'simple', label: 'Simple', range: '15–20 sources', icon: Zap },
  { id: 'medium', label: 'Medium', range: '50–60 sources', icon: Layers },
  { id: 'deep', label: 'Deep', range: '100–200 sources', icon: Globe },
];

export function useResearchStream(
  sessionId: string | undefined,
  enabled: boolean,
  initialQuery?: string | null,
  initialMeta?: { query?: string; document_id?: string; project_id?: string; research_mode?: ResearchDepthMode } | null
) {
  const [events, setEvents] = useState<SSEMessage[]>([]);
  const [status, setStatus] = useState<StreamStatus>('idle');
  const [error, setError] = useState<string | null>(null);
  const [runId, setRunId] = useState(0);
  const abortRef = useRef<AbortController | null>(null);
  const lastIdRef = useRef<string | null>(null);
  const attemptRef = useRef(0);
  const terminalRef = useRef(false);
  const timerRef = useRef<number | undefined>(undefined);

  const stop = useCallback(() => {
    abortRef.current?.abort();
    abortRef.current = null;
    if (timerRef.current) window.clearTimeout(timerRef.current);
  }, []);

  useEffect(() => {
    if (!sessionId || !enabled) { setStatus('idle'); return; }
    let cancelled = false;
    terminalRef.current = false;
    attemptRef.current = 0;
    setStatus('connecting');
    setError(null);

    const checkPersistedCompletion = async (): Promise<'done' | 'error' | 'pending'> => {
      try {
        const sess = await fetchSessionRecord(sessionId);
        const st = String(sess?.status || '').toLowerCase();
        if (st === 'completed' || Boolean(sess?.report_content)) {
          return 'done';
        }
        if (ERROR_TERMINAL.has(st)) {
          return 'error';
        }
      } catch (_) {
        // Ignore transient fetch errors while probing DB completion
      }
      return 'pending';
    };

    const recoverOnStreamEnd = async () => {
      for (let probe = 0; probe < 4; probe++) {
        if (cancelled || terminalRef.current) return;
        const outcome = await checkPersistedCompletion();
        if (cancelled || terminalRef.current) return;
        if (outcome === 'done') {
          terminalRef.current = true;
          setStatus('done');
          return;
        }
        if (outcome === 'error') {
          terminalRef.current = true;
          setStatus('error');
          setError('The research pipeline did not complete.');
          return;
        }
        if (probe < 3) {
          await new Promise<void>((resolve) => {
            timerRef.current = window.setTimeout(resolve, 2500);
          });
        }
      }
      if (!cancelled && !terminalRef.current) {
        setStatus('error');
        setError('Live connection ended before the report arrived. Click Reconnect or refresh to check saved results.');
      }
    };

    const scheduleRetry = async () => {
      if (cancelled || terminalRef.current) return;
      if (initialQuery) {
        await recoverOnStreamEnd();
        return;
      }
      const outcome = await checkPersistedCompletion();
      if (cancelled || terminalRef.current) return;
      if (outcome === 'done') {
        terminalRef.current = true;
        setStatus('done');
        return;
      }
      if (outcome === 'error') {
        terminalRef.current = true;
        setStatus('error');
        setError('The research pipeline did not complete.');
        return;
      }
      const attempt = ++attemptRef.current;
      if (attempt > MAX_RETRIES) {
        setStatus('error');
        setError('Connection lost after multiple retries.');
        return;
      }
      setStatus('reconnecting');
      timerRef.current = window.setTimeout(connect, Math.min(1000 * 2 ** attempt, 15_000));
    };

    const connect = async () => {
      if (cancelled || terminalRef.current) return;
      const ac = new AbortController();
      abortRef.current = ac;
      try {
        const url = initialQuery ? `${API_BASE}/research` : streamUrl(sessionId);
        const method = initialQuery ? 'POST' : 'GET';
        const body = initialQuery
          ? {
              topic: initialQuery,
              research_id: sessionId,
              provider: 'gemini',
              research_mode: initialMeta?.research_mode || 'simple',
              project_id: initialMeta?.project_id || undefined,
              document_id: initialMeta?.document_id || undefined,
            }
          : undefined;

        await streamSSE(url, {
          method,
          body,
          token: getAccessToken(),
          lastEventId: lastIdRef.current,
          signal: ac.signal,
          onMessage: (m) => {
            if (cancelled) return;
            if (m.id) lastIdRef.current = m.id;
            attemptRef.current = 0;
            setEvents((prev) => [...prev, m]);
            const nested =
              m.data?.data && typeof m.data.data === 'object'
                ? (m.data.data as Record<string, unknown>)
                : undefined;
            const type = String(
              m.data?.stage ?? m.data?.type ?? nested?.stage ?? nested?.type ?? m.event ?? ''
            ).toLowerCase();
            const eventName = String(m.event || '').toLowerCase();
            if (ERROR_TERMINAL.has(type) || ERROR_TERMINAL.has(eventName) || m.event === 'error') {
              terminalRef.current = true;
              setStatus('error');
              setError(
                String(
                  m.data?.message ||
                    nested?.message ||
                    m.message ||
                    'The research pipeline encountered an error.'
                )
              );
              stop();
            } else if (TERMINAL.has(type) || TERMINAL.has(eventName) || m.event === 'complete') {
              terminalRef.current = true;
              setStatus('done');
              stop();
            } else if (type !== 'heartbeat' && type !== 'ping') {
              setStatus('streaming');
            }
          },
        });
        await scheduleRetry();
      } catch (err: any) {
        if (cancelled || ac.signal.aborted) return;
        if (initialQuery) {
          const outcome = await checkPersistedCompletion();
          if (cancelled || terminalRef.current) return;
          if (outcome === 'done') {
            terminalRef.current = true;
            setStatus('done');
            return;
          }
          setStatus('error');
          setError(err?.message || 'Research pipeline encountered an error.');
          return;
        }
        await scheduleRetry();
      }
    };

    connect();
    return () => { cancelled = true; stop(); };
  }, [sessionId, enabled, runId, initialQuery, stop]);

  const restart = useCallback(() => {
    lastIdRef.current = null;
    terminalRef.current = false;
    setEvents([]);
    setError(null);
    setRunId((n) => n + 1);
  }, []);

  return { events, status, error, restart };
}

export interface StageItem { key: string; label: string; status: 'active' | 'done' | 'failed'; detail?: string }

const CANONICAL: Record<string, string> = {
  strategist: 'Research Strategist',
  planner: 'Research Planning',
  plan: 'Research Planning',
  search_engine: 'Search Engine',
  search: 'Search Execution',
  searching: 'Search Execution',
  deep_reader: 'Deep Reader',
  reader: 'Deep Web Scraping',
  extraction: 'Source Extraction',
  retrieval: 'Knowledge Retrieval',
  analyst: 'Synthesis & Analysis',
  analysis: 'Synthesis & Analysis',
  claims: 'Claim Verification',
  report_writer: 'Report Writer',
  writer: 'Report Drafting',
  writing: 'Report Drafting',
  critic: 'Academic Review & Scoring',
  review: 'Academic Review & Scoring',
  refiner: 'Self-Correction & Refinement',
  refinement: 'Self-Correction & Refinement',
  citation_validator: 'Citation Validator',
  exporter: 'Report Compilation & Export',
  multi_format_export: 'Multi Format Export',
};
const ORDER = Object.keys(CANONICAL);
const DONE_WORDS = ['completed', 'complete', 'done', 'success', 'finished'];
const FAIL_WORDS = ['failed', 'error'];
const BOX_DRAWING_RE = /[╭╮╰╯│┃─━═┌┐└┘├┤┬┴┼]+/g;

function cleanStageDetail(raw: unknown): string | undefined {
  if (typeof raw !== 'string') return undefined;
  const cleaned = raw.replace(BOX_DRAWING_RE, ' ').replace(/\s+/g, ' ').trim();
  return cleaned || undefined;
}

export function deriveStages(events: SSEMessage[], isDone = false): StageItem[] {
  const map = new Map<string, StageItem>();
  let streamCompleted = isDone;
  for (const m of events) {
    const nested =
      m.data?.data && typeof m.data.data === 'object'
        ? (m.data.data as Record<string, unknown>)
        : undefined;
    const rawAgent = String(m.data?.agent || nested?.agent || '').toLowerCase();
    const rawStage = String(
      m.data?.stage ?? m.data?.type ?? nested?.stage ?? nested?.type ?? (rawAgent ? rawAgent : m.event) ?? ''
    ).toLowerCase();
    const key = rawStage.replace(/[\s-]+/g, '_');
    const eventName = String(m.event || '').toLowerCase();
    if (eventName === 'complete' && isDone) streamCompleted = true;
    if (!key || key === 'message' || key === 'heartbeat' || key === 'ping' || TERMINAL.has(key)) continue;
    const status = String(m.data?.status ?? nested?.status ?? '').toLowerCase();
    const label = CANONICAL[key] ?? key.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
    const detail =
      cleanStageDetail(m.data?.message) ||
      cleanStageDetail(m.data?.detail) ||
      cleanStageDetail(nested?.detail) ||
      (typeof m.data?.percent === 'number' ? `${m.data.percent}%` : undefined) ||
      undefined;
    const prev = map.get(key);
    let st: StageItem['status'] = prev?.status ?? 'active';
    if (DONE_WORDS.includes(status)) st = 'done';
    else if (FAIL_WORDS.includes(status)) st = 'failed';
    map.set(key, { key, label, status: st, detail: detail ?? prev?.detail });
  }
  const sorted = [...map.values()].sort((a, b) => {
    const ia = ORDER.indexOf(a.key), ib = ORDER.indexOf(b.key);
    return (ia === -1 ? 999 : ia) - (ib === -1 ? 999 : ib);
  });
  return sorted.map((item, idx) => {
    if (item.status === 'failed') return item;
    if (streamCompleted || idx < sorted.length - 1) {
      return { ...item, status: 'done' };
    }
    return item;
  });
}

export function findApprovalRequest(events: SSEMessage[]): { planId?: string; plan?: Record<string, unknown> } | null {
  for (const m of events) {
    const t = String(m.data?.stage ?? m.data?.type ?? m.event ?? '').toLowerCase();
    if (t.includes('awaiting_approval') || t.includes('plan_approval') || t.includes('approval_required')) {
      const rawPlanId = m.data?.plan_id ?? m.data?.planId ?? m.data?.id;
      return { planId: rawPlanId != null ? String(rawPlanId) : undefined, plan: m.data };
    }
  }
  return null;
}

/* ============================================================
 * SECTION 2 — UI PRIMITIVES
 * ============================================================ */

type ButtonVariant = 'primary' | 'secondary' | 'ghost' | 'danger' | 'outline';
const btnStyles: Record<ButtonVariant, string> = {
  primary: 'btn-pioneer-primary',
  secondary: 'btn-pioneer-secondary',
  outline: 'border border-[#FFFFFF]/20 bg-transparent hover:border-[#FFFFFF]/45 hover:bg-[#161616]/80 text-[#F5F5F5] transition-all duration-200 ease-[cubic-bezier(0.22,1,0.36,1)] active:scale-[0.985]',
  ghost: 'hover:bg-[#161616]/80 text-[#B5B5B5] hover:text-[#F5F5F5] transition-all duration-200 ease-[cubic-bezier(0.22,1,0.36,1)] active:scale-[0.985]',
  danger: 'bg-red-900/90 border border-red-500/30 text-red-50 hover:bg-red-800/90 active:scale-[0.985] transition-all duration-200 ease-[cubic-bezier(0.22,1,0.36,1)] shadow-sm',
};

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant; loading?: boolean; size?: 'sm' | 'md';
}
export const Button = forwardRef<HTMLButtonElement, ButtonProps>(
  ({ variant = 'secondary', loading, size = 'md', className, children, disabled, ...props }, ref) => (
    <button ref={ref} disabled={disabled || loading} {...props}
      className={cn('inline-flex cursor-pointer items-center justify-center gap-2 rounded-lg font-medium transition-all duration-200 ease-[cubic-bezier(0.22,1,0.36,1)]',
        'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#FFFFFF]/60 disabled:cursor-not-allowed disabled:opacity-50',
        size === 'sm' ? 'px-3 py-1.5 text-[13px]' : 'px-4 py-2 text-sm',
        btnStyles[variant], className)}>
      {loading && <Loader2 className="h-4 w-4 animate-spin" />}
      {children}
    </button>
  )
);
Button.displayName = 'Button';

const fieldCls = 'w-full rounded-lg input-pioneer px-3.5 py-2.5 text-sm placeholder:text-[#7A7A7A] text-[#F5F5F5]';

export const Input = forwardRef<HTMLInputElement, InputHTMLAttributes<HTMLInputElement>>(
  ({ className, ...props }, ref) => <input ref={ref} className={cn(fieldCls, className)} {...props} />);
Input.displayName = 'Input';

export const Textarea = forwardRef<HTMLTextAreaElement, TextareaHTMLAttributes<HTMLTextAreaElement>>(
  ({ className, ...props }, ref) => <textarea ref={ref} className={cn(fieldCls, 'resize-none', className)} {...props} />);
Textarea.displayName = 'Textarea';

export function Badge({ children, className }: { children: ReactNode; className?: string }) {
  return <span className={cn('inline-flex items-center rounded-full border border-[#FFFFFF]/18 px-2 py-0.5 text-[11px] font-medium font-mono', className)}>{children}</span>;
}

const STATUS_STYLES: Record<string, string> = {
  completed: 'border-emerald-500/25 bg-emerald-500/10 text-emerald-400',
  complete: 'border-emerald-500/25 bg-emerald-500/10 text-emerald-400',
  approved: 'border-emerald-500/25 bg-emerald-500/10 text-emerald-400',
  supported: 'border-emerald-500/25 bg-emerald-500/10 text-emerald-400',
  indexed: 'border-emerald-500/25 bg-emerald-500/10 text-emerald-400',
  active: 'border-emerald-500/25 bg-emerald-500/10 text-emerald-400',
  failed: 'border-red-500/25 bg-red-500/10 text-red-400',
  error: 'border-red-500/25 bg-red-500/10 text-red-400',
  rejected: 'border-red-500/25 bg-red-500/10 text-red-400',
  contradicted: 'border-red-500/25 bg-red-500/10 text-red-400',
  running: 'border-amber-500/25 bg-amber-500/10 text-amber-400',
  in_progress: 'border-amber-500/25 bg-amber-500/10 text-amber-400',
  pending: 'border-amber-500/25 bg-amber-500/10 text-amber-400',
  uploaded: 'border-sky-500/25 bg-sky-500/10 text-sky-400',
  chunking: 'border-sky-500/25 bg-sky-500/10 text-sky-400',
  embedding: 'border-sky-500/25 bg-sky-500/10 text-sky-400',
  awaiting_approval: 'border-sky-500/25 bg-sky-500/10 text-sky-400',
};

export function StatusBadge({ status }: { status?: string }) {
  if (!status) return <Badge className="border-[#FFFFFF]/18 text-[#7A7A7A]">unknown</Badge>;
  return <Badge className={STATUS_STYLES[status.toLowerCase()] ?? 'border-[#FFFFFF]/18 text-[#B5B5B5]'}>{status.replace(/_/g, ' ')}</Badge>;
}

export const Skeleton = ({ className }: { className?: string }) =>
  <div className={cn('silk-skeleton rounded-md', className)} />;

export const Spinner = ({ className }: { className?: string }) =>
  <Loader2 className={cn('h-5 w-5 animate-spin text-[#FFFFFF]', className)} />;

export function FullPageSpinner() {
  return <div className="grid h-[100dvh] place-items-center bg-[#000000]"><Spinner className="h-7 w-7" /></div>;
}

export function EmptyState({ icon, title, hint, action }: { icon?: ReactNode; title: string; hint?: string; action?: ReactNode }) {
  return (
    <div className="mx-auto flex max-w-md flex-col items-center gap-3 px-6 py-16 text-center pioneer-enter">
      {icon && <div className="grid h-12 w-12 place-items-center rounded-full border border-[#FFFFFF]/18 bg-[#0E0E0E]/90 text-[#FFFFFF] shadow-[inset_0_1px_0_rgba(255,255,255,0.04)]">{icon}</div>}
      <h3 className="text-base font-serif font-semibold text-[#F5F5F5]">{title}</h3>
      {hint && <p className="text-sm text-[#7A7A7A]">{hint}</p>}
      {action}
    </div>
  );
}

export function Tabs({ tabs, active, onChange }: { tabs: { id: string; label: string }[]; active: string; onChange: (id: string) => void }) {
  return (
    <div role="tablist" className="flex gap-1 border-b border-[#1F1F1F]/80">
      {tabs.map((t) => (
        <button key={t.id} role="tab" aria-selected={active === t.id} onClick={() => onChange(t.id)}
          className={cn('relative cursor-pointer border-b-2 px-3.5 py-2 text-[13px] font-medium transition-colors duration-200 ease-[cubic-bezier(0.22,1,0.36,1)]',
            active === t.id ? 'border-[#FFFFFF] text-[#F5F5F5]' : 'border-transparent text-[#7A7A7A] hover:text-[#B5B5B5]')}>
          {t.label}
        </button>
      ))}
    </div>
  );
}

export function Dialog({ open, onClose, title, children, footer }: {
  open: boolean; onClose: () => void; title: string; children: ReactNode; footer?: ReactNode;
}) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose();
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [open, onClose]);
  if (!open) return null;
  return createPortal(
    <div className="fixed inset-0 z-50 grid place-items-center bg-black/70 p-4 backdrop-blur-md pioneer-backdrop"
      onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div role="dialog" aria-modal="true" aria-label={title}
        className="w-full max-w-md pioneer-modal rounded-xl border border-[#FFFFFF]/20 bg-[#0C0C0C]/95 backdrop-blur-xl p-5 text-[#F5F5F5] shadow-[inset_0_1px_0_rgba(255,255,255,0.05),0_24px_60px_-12px_rgba(0,0,0,0.78)]">
        <div className="mb-3 flex items-center justify-between border-b border-[#1F1F1F]/80 pb-3">
          <h2 className="text-base font-serif font-semibold text-[#FFFFFF]">{title}</h2>
          <button onClick={onClose} aria-label="Close" className="cursor-pointer rounded-md p-1 text-[#7A7A7A] hover:bg-[#161616] hover:text-[#F5F5F5] transition-colors duration-200">
            <X className="h-4 w-4" />
          </button>
        </div>
        <div className="text-sm text-[#B5B5B5]">{children}</div>
        {footer && <div className="mt-5 flex justify-end gap-2">{footer}</div>}
      </div>
    </div>, document.body
  );
}

export function ConfirmDialog({ open, onClose, onConfirm, title, message, busy }: {
  open: boolean; onClose: () => void; onConfirm: () => void; title: string; message: string; busy?: boolean;
}) {
  return (
    <Dialog open={open} onClose={onClose} title={title}
      footer={<>
        <Button onClick={onClose}>Cancel</Button>
        <Button variant="danger" onClick={onConfirm} loading={busy}>Delete</Button>
      </>}>
      <p>{message}</p>
    </Dialog>
  );
}

/* ============================================================
 * SECTION 3 — RESEARCH COMPONENTS
 * ============================================================ */

export {
  MessageContent,
  ChatGptResearchTurn,
  formatChatMarkdown,
  extractCitedNumbers,
};

export function ResearchComposer({ variant = 'hero', disabled, onSubmit, submitLabel }: {
  variant?: 'hero' | 'followup';
  disabled?: boolean;
  onSubmit: (payload: { query: string; document_id?: string; project_id?: string; research_mode?: ResearchDepthMode }) => Promise<void>;
  submitLabel?: string;
  starterPrompts?: string[];
}) {
  const [query, setQuery] = useState('');
  const [file, setFile] = useState<File | null>(null);
  const [projectId, setProjectId] = useState<string>('');
  const [researchMode, setResearchMode] = useState<ResearchDepthMode>('simple');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const { data: projects = [] } = useProjects();
  const taRef = useRef<HTMLTextAreaElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const ta = taRef.current;
    if (ta) { ta.style.height = 'auto'; ta.style.height = `${Math.min(ta.scrollHeight, 220)}px`; }
  }, [query]);

  const uploadDocument = async (f: File, pId?: string): Promise<string> => {
    const fd = new FormData();
    fd.append('file', f);
    if (pId) fd.append('project_id', pId);
    const { data } = await api.post(API.documents.upload, fd);
    const id = (data as { id?: string; document_id?: string })?.id ?? (data as { id?: string; document_id?: string })?.document_id;
    if (!id) throw new Error('Upload succeeded but no document id returned.');
    return id;
  };

  const hero = variant === 'hero';
  const minChars = hero ? 3 : 1;

  const submit = async () => {
    setError(null);
    if (!query.trim() || query.trim().length < minChars) {
      setError(
        hero
          ? 'Please enter a research question (at least 3 characters).'
          : 'Please enter a follow-up question.'
      );
      return;
    }
    setBusy(true);
    try {
      const document_id = file ? await uploadDocument(file, projectId || undefined) : undefined;
      setFile(null);
      if (fileRef.current) fileRef.current.value = '';
      await onSubmit({
        query: query.trim(),
        document_id,
        project_id: projectId || undefined,
        research_mode: researchMode,
      });
      setQuery('');
    } catch (e) {
      setError(apiError(e));
    } finally {
      setBusy(false);
    }
  };

  const activeModeMeta = RESEARCH_MODES.find((m) => m.id === researchMode) ?? RESEARCH_MODES[0];
  const canSend = query.trim().length >= minChars && !disabled && !busy;

  return (
    <div className={cn('w-full', hero && 'mx-auto max-w-[740px]')}>
      <div className="rounded-[26px] border border-[#2A2A28] bg-[#181817] transition-[border-color,background-color] duration-200 focus-within:border-[#3F3F3B] focus-within:bg-[#1B1B1A]">
        <AnimatePresence>
          {file && (
            <motion.div
              initial={{ opacity: 0, y: -6 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -6 }}
              transition={{ duration: 0.18, ease: [0.22, 1, 0.36, 1] }}
              className="px-4 pt-3"
            >
              <span className="inline-flex items-center gap-1.5 rounded-full bg-white/[0.06] px-3 py-1 text-xs text-[#F4F3EF]">
                <FileText className="h-3.5 w-3.5 text-[#D97706]" strokeWidth={1.6} />
                <span>{file.name}</span>
                <button
                  type="button"
                  onClick={() => setFile(null)}
                  aria-label="Remove attached file"
                  className="ml-0.5 cursor-pointer rounded-full p-0.5 text-[#9C9A94] transition-colors hover:bg-white/10 hover:text-[#F4F3EF]"
                >
                  <X className="h-3 w-3" />
                </button>
              </span>
            </motion.div>
          )}
        </AnimatePresence>

        <Textarea
          ref={taRef}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); submit(); } }}
          rows={hero ? 2 : 1}
          disabled={disabled || busy}
          placeholder={hero
            ? 'Ask anything to research…'
            : 'Ask a follow-up question…'}
          className={cn(
            '!border-0 !bg-transparent !shadow-none px-5 pt-4 pb-2 text-[15.5px] leading-relaxed focus:!shadow-none text-[#F4F3EF] placeholder:text-[#7E7C77] resize-none',
            hero ? 'min-h-[56px]' : 'min-h-[44px]'
          )}
        />

        <div className="flex flex-wrap items-center justify-between gap-2 px-3.5 pb-3 pt-1">
          <div className="flex flex-wrap items-center gap-1.5">
            {hero && (
              <>
                <input ref={fileRef} type="file" hidden accept=".pdf,.docx,.txt,.md,.csv,.xlsx"
                  onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
                <button
                  type="button"
                  onClick={() => fileRef.current?.click()}
                  title="Attach PDF, DOCX, CSV, or Markdown"
                  aria-label="Attach reference file"
                  className="inline-flex h-9 w-9 cursor-pointer items-center justify-center rounded-full text-[#9C9A94] transition-colors duration-200 hover:bg-white/[0.07] hover:text-[#F4F3EF] active:scale-[0.96]"
                >
                  <Paperclip className="h-4 w-4" strokeWidth={1.6} />
                </button>

                <div
                  role="group"
                  aria-label="Research depth mode"
                  className="inline-flex items-center rounded-full bg-white/[0.04] p-0.5"
                >
                  {RESEARCH_MODES.map((m) => {
                    const Icon = m.icon;
                    const active = researchMode === m.id;
                    return (
                      <button
                        key={m.id}
                        type="button"
                        onClick={() => setResearchMode(m.id)}
                        title={`${m.label} (${m.range})`}
                        aria-pressed={active}
                        className={cn(
                          'relative inline-flex cursor-pointer items-center gap-1.5 rounded-full px-3 py-1.5 text-xs font-medium transition-colors duration-200',
                          active ? 'text-[#F4F3EF]' : 'text-[#9C9A94] hover:text-[#F4F3EF]'
                        )}
                      >
                        {active && (
                          <motion.span
                            layoutId="composer-mode-pill"
                            transition={{ type: 'spring', stiffness: 380, damping: 32 }}
                            className="absolute inset-0 rounded-full bg-[#2B2B29]"
                          />
                        )}
                        <Icon className="relative z-10 h-3.5 w-3.5" strokeWidth={1.6} />
                        <span className="relative z-10">{m.label}</span>
                      </button>
                    );
                  })}
                </div>

                <span className="hidden pl-1.5 font-mono text-[11px] text-[#7E7C77] sm:inline">
                  {activeModeMeta.range}
                </span>

                {projects.length > 0 && (
                  <div className="inline-flex items-center gap-1.5 pl-1">
                    <FolderKanban className="h-3.5 w-3.5 text-[#9C9A94]" strokeWidth={1.6} />
                    <select
                      value={projectId}
                      onChange={(e) => setProjectId(e.target.value)}
                      className="cursor-pointer rounded-full bg-white/[0.04] px-3 py-1.5 text-xs text-[#C7C5BF] transition-colors duration-200 hover:bg-white/[0.08] focus:outline-none"
                    >
                      <option value="" className="bg-[#181817]">No project</option>
                      {projects.map((p) => (
                        <option key={p.project_id || p.id} value={p.project_id || p.id} className="bg-[#181817]">
                          {p.name}
                        </option>
                      ))}
                    </select>
                  </div>
                )}
              </>
            )}
          </div>

          <motion.button
            type="button"
            onClick={submit}
            disabled={disabled || busy}
            whileHover={canSend ? { scale: 1.05 } : undefined}
            whileTap={canSend ? { scale: 0.94 } : undefined}
            transition={{ duration: 0.16 }}
            aria-label={hero ? (submitLabel ?? 'Start research') : 'Send follow-up'}
            title={hero ? (submitLabel ?? 'Start research') : 'Send follow-up'}
            className={cn(
              'ml-auto inline-flex h-9 w-9 shrink-0 cursor-pointer items-center justify-center rounded-full transition-colors duration-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#D97706]/60',
              canSend
                ? 'bg-[#F4F3EF] text-[#0F0F0E] hover:bg-[#E2E0D8]'
                : 'bg-[#2A2A28] text-[#6E6C67]'
            )}
          >
            {busy ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <ArrowUp className="h-4 w-4" strokeWidth={2} />
            )}
          </motion.button>
        </div>
      </div>
      {error && (
        <p className="mt-2.5 flex items-center justify-center gap-1.5 text-[13px] text-red-400">
          <AlertTriangle className="h-3.5 w-3.5" />
          {error}
        </p>
      )}
    </div>
  );
}

function Elapsed({ running, startedAt }: { running: boolean; startedAt: number }) {
  const [, force] = useState(0);
  useEffect(() => {
    if (!running) return;
    const t = setInterval(() => force((n) => n + 1), 1000);
    return () => clearInterval(t);
  }, [running]);
  return <span className="tabular-nums font-mono">{fmtDuration(running ? Date.now() - startedAt : undefined)}</span>;
}

export function ProgressTimeline({ stages, status, error, onRetry, startedAt }: {
  stages: StageItem[]; status: StreamStatus; error?: string | null; onRetry: () => void; startedAt: number;
}) {
  return (
    <div className="rounded-xl border border-[#FFFFFF]/15 bg-[#0C0C0C]/90 backdrop-blur-md p-4 text-[#F5F5F5] shadow-[inset_0_1px_0_rgba(255,255,255,0.03)]">
      <div className="mb-3 flex items-center justify-between text-[13px]">
        <span className="flex items-center gap-2 font-medium">
          {status === 'reconnecting' ? <><RefreshCw className="h-4 w-4 animate-spin text-amber-500" /> Reconnecting…</>
            : status === 'error' ? <><AlertTriangle className="h-4 w-4 text-red-500" /> Connection lost</>
              : status === 'done' ? <><Check className="h-4 w-4 text-emerald-500" /> Finished</>
                : <><Loader2 className="h-4 w-4 animate-spin text-[#FFFFFF]" /> Executing multi-agent pipeline…</>}
        </span>
        <span className="text-[#7A7A7A]">Elapsed <Elapsed running={status === 'streaming' || status === 'connecting' || status === 'reconnecting'} startedAt={startedAt} /></span>
      </div>
      {stages.length === 0 && status !== 'done' && (
        <div className="space-y-2">
          <p className="text-[13px] text-[#7A7A7A]">Connecting to research event stream…</p>
          {(API_BASE.includes('127.0.0.1') || API_BASE.includes('localhost')) && typeof window !== 'undefined' && window.location.hostname.includes('vercel.app') && (
            <div className="mt-3 rounded-lg border border-amber-500/25 bg-amber-500/[0.08] p-3 text-xs text-amber-200">
              <p className="font-semibold text-amber-300">Backend URL required</p>
              <p className="mt-1 text-[#B5B5B5]">
                The frontend is hosted on Vercel and needs your Render backend URL to run AI agents and event streams. Paste it below:
              </p>
              <div className="mt-2.5 flex gap-2">
                <Input
                  id="render-url-input"
                  placeholder="https://quest-xxxx.onrender.com"
                  className="font-mono text-xs flex-1"
                />
                <Button
                  size="sm"
                  variant="primary"
                  onClick={() => {
                    const el = document.getElementById('render-url-input') as HTMLInputElement;
                    if (el && el.value.trim()) {
                      localStorage.setItem('questApi', el.value.trim().replace(/\/$/, ''));
                      window.location.reload();
                    }
                  }}
                >
                  Connect
                </Button>
              </div>
            </div>
          )}
        </div>
      )}
      <ol className="space-y-2.5">
        {stages.map((s, i) => (
          <li key={s.key} className="flex items-start gap-3 text-[13px] transition-opacity duration-200">
            <span className={cn('mt-0.5 grid h-4 w-4 shrink-0 place-items-center rounded-full border transition-colors duration-200',
              s.status === 'done' ? 'border-emerald-500/50 bg-emerald-500/15 text-emerald-400'
                : s.status === 'failed' ? 'border-red-500/50 bg-red-500/15 text-red-400'
                  : 'border-[#FFFFFF]/60 bg-[#FFFFFF]/15 text-[#E5E5E5]')}>
              {s.status === 'done' ? <Check className="h-2.5 w-2.5" /> : s.status === 'failed' ? <X className="h-2.5 w-2.5" /> : <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-[#E5E5E5]" />}
            </span>
            <div className="min-w-0">
              <span className={cn('font-medium transition-colors duration-200', s.status === 'active' ? 'text-[#F5F5F5]' : 'text-[#7A7A7A]')}>
                {String(i + 1).padStart(2, '0')} · {s.label}
              </span>
              {s.detail && <p className="truncate text-xs text-[#7A7A7A]">{s.detail}</p>}
            </div>
          </li>
        ))}
      </ol>
      {error && (
        <div className="mt-3 flex items-center justify-between gap-2 rounded-lg border border-red-500/30 bg-red-500/10 px-3 py-2 text-[13px] text-red-400">
          <span className="truncate">{error}</span>
          <Button size="sm" onClick={onRetry}><RefreshCw className="h-3.5 w-3.5" /> Reconnect</Button>
        </div>
      )}
    </div>
  );
}

export function ApprovalCard({ planId, plan, onDecided }: { planId?: string; plan?: Record<string, unknown>; onDecided: () => void }) {
  const toast = useToast();
  const [busy, setBusy] = useState<string | null>(null);
  const objectives = Array.isArray(plan?.objectives) ? (plan!.objectives as string[]) : [];

  const decide = async (decision: 'approve' | 'reject' | 'modify') => {
    if (!planId) { toast.push('No plan id provided.'); return; }
    setBusy(decision);
    try {
      await api.post(API.review.decide(planId), { decision });
      toast.push(`Plan ${decision}d.`, 'success');
      onDecided();
    } catch (e) { toast.push(apiError(e), 'error'); }
    finally { setBusy(null); }
  };

  return (
    <div className="rounded-xl border border-sky-500/25 bg-sky-500/[0.06] backdrop-blur-sm p-4">
      <p className="mb-2 text-[13px] font-semibold text-sky-400">Research plan awaiting human review</p>
      {objectives.length > 0 && (
        <ul className="mb-3 list-disc pl-5 text-[13px] text-[#B5B5B5]">
          {objectives.map((o, i) => <li key={i}>{o}</li>)}
        </ul>
      )}
      <div className="flex gap-2">
        <Button variant="primary" size="sm" loading={busy === 'approve'} onClick={() => decide('approve')}>Approve</Button>
        <Button size="sm" loading={busy === 'modify'} onClick={() => decide('modify')}>Request Modifications</Button>
        <Button variant="danger" size="sm" loading={busy === 'reject'} onClick={() => decide('reject')}>Reject</Button>
      </div>
    </div>
  );
}

export function SourcePanel({
  sessionId,
  focusIndex,
  fallbackSources,
}: {
  sessionId: string;
  focusIndex?: number | null;
  fallbackSources?: SourceRef[];
}) {
  const { data: serverSources = [], isLoading } = useSources(sessionId);
  const sources = serverSources.length > 0 ? serverSources : (fallbackSources || []);
  const itemRefs = useRef<(HTMLLIElement | null)[]>([]);

  useEffect(() => {
    if (focusIndex && focusIndex > 0 && focusIndex <= sources.length) {
      const target = itemRefs.current[focusIndex - 1];
      if (target) {
        target.scrollIntoView({ behavior: 'smooth', block: 'nearest', inline: 'nearest' });
      }
    }
  }, [focusIndex, sources.length]);

  if (isLoading && sources.length === 0) return <div className="space-y-2 p-1">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-16" />)}</div>;
  if (sources.length === 0) return <EmptyState icon={<FileText className="h-5 w-5" />} title="No sources yet" hint="Sources appear here once retrieved by Search agents." />;

  return (
    <ul className="w-full min-w-0 space-y-3">
      {sources.map((s, i) => {
        const isFocused = focusIndex === (i + 1);
        let domain = '';
        try {
          if (s.url) domain = new URL(s.url).hostname.replace(/^www\./, '');
        } catch (_) {}

        const statusLower = (s.citation_status || '').toLowerCase();
        const isVerified = statusLower === 'verified' || statusLower === 'live';
        const isBroken = statusLower === 'broken' || statusLower === 'failed';

        return (
          <li
            key={s.id || `src-${i}`}
            ref={(el) => { itemRefs.current[i] = el; }}
            className={cn(
              "min-w-0 overflow-hidden rounded-xl border transition-all duration-300 p-3.5 text-[13px]",
              isFocused
                ? "border-[#FFFFFF] bg-[#221A13] ring-2 ring-[#FFFFFF]/50 shadow-lg shadow-[#FFFFFF]/10"
                : "border-[#222222] bg-[#0E0E0E] hover:border-[#2B2B2B]"
            )}
          >
            <div className="flex min-w-0 items-start justify-between gap-2">
              <span className="min-w-0 flex-1 break-words [overflow-wrap:anywhere] font-medium text-[#F5F5F5] leading-snug line-clamp-2">
                {s.title ?? `Source ${i + 1}`}
              </span>
              <span className={cn(
                "shrink-0 rounded px-1.5 py-0.5 text-[11px] font-mono font-semibold border",
                isFocused
                  ? "bg-[#FFFFFF] text-[#000000] border-[#FFFFFF]"
                  : "bg-[#201A14] text-[#FFFFFF] border-[#2B2B2B]"
              )}>
                [{i + 1}]
              </span>
            </div>

            <div className="mt-2 flex min-w-0 flex-wrap items-center gap-1.5 text-[11px]">
              {domain && (
                <span className="max-w-full truncate rounded bg-[#1A1410] px-1.5 py-0.5 text-[#A08F7D] font-mono border border-[#222222]">
                  {domain}
                </span>
              )}
              {s.source_type && <Badge>{s.source_type}</Badge>}
              <span className={cn(
                "inline-flex shrink-0 items-center gap-1 rounded-full px-2 py-0.5 font-medium text-[10px]",
                isVerified
                  ? "bg-emerald-500/10 text-emerald-400 border border-emerald-500/30"
                  : isBroken
                  ? "bg-rose-500/10 text-rose-400 border border-rose-500/30"
                  : "bg-amber-500/10 text-amber-400 border border-amber-500/30"
              )}>
                {isVerified ? (
                  <><CheckCircle2 className="h-3 w-3" /> Live & Verified</>
                ) : isBroken ? (
                  <><XCircle className="h-3 w-3" /> Broken / 404</>
                ) : (
                  <><ShieldCheck className="h-3 w-3" /> Evaluating</>
                )}
              </span>
              {s.credibility_label && (
                <span className="max-w-full truncate rounded bg-[#FFFFFF]/10 text-[#FFFFFF] px-1.5 py-0.5 text-[10px] border border-[#FFFFFF]/20">
                  {s.credibility_label}
                </span>
              )}
            </div>

            {s.url && (
              <div className="mt-2.5 pt-2 border-t border-[#201A14] flex min-w-0 flex-wrap items-center justify-between gap-2 text-[11px]">
                <a
                  href={s.url}
                  target="_blank"
                  rel="noreferrer noopener"
                  className="inline-flex min-w-0 items-center gap-1 text-[#FFFFFF] hover:text-[#FFFFFF] transition-colors font-medium"
                >
                  <ExternalLink className="h-3 w-3 shrink-0" /> Open source
                </a>
                {s.published_at && (
                  <span className="truncate text-[#7A7A7A] text-[10px]">{s.published_at}</span>
                )}
              </div>
            )}
          </li>
        );
      })}
    </ul>
  );
}

export function CompletionCard({ session, onOpenReport }: { session: ResearchSession; onOpenReport: () => void }) {
  const toast = useToast();
  const [fmt, setFmt] = useState<string | null>(null);

  const doExport = async (f: 'markdown' | 'pdf' | 'docx') => {
    setFmt(f);
    try { await downloadExport(session.id, f); toast.push(`${f.toUpperCase()} exported`, 'success'); }
    catch (e) { toast.push(apiError(e), 'error'); }
    finally { setFmt(null); }
  };

  return (
    <div className="rounded-xl border border-emerald-500/40 bg-emerald-500/10 p-5">
      <p className="flex items-center gap-2 text-[15px] font-semibold text-emerald-400">
        <Check className="h-5 w-5" /> Research investigation completed
      </p>
      {session.summary ? (
        <div className="mt-2 text-sm text-[#B5B5B5]"><MessageContent content={session.summary} /></div>
      ) : (
        <p className="mt-1 text-[13px] text-[#7A7A7A]">Findings have been synthesized into a structured research report.</p>
      )}
      <div className="mt-4 flex flex-wrap gap-2">
        <Button variant="primary" size="sm" onClick={onOpenReport}>Open Report</Button>
        <Button size="sm" loading={fmt === 'markdown'} onClick={() => doExport('markdown')}><FileDown className="h-3.5 w-3.5" /> Markdown</Button>
        <Button size="sm" loading={fmt === 'pdf'} onClick={() => doExport('pdf')}>PDF</Button>
        <Button size="sm" loading={fmt === 'docx'} onClick={() => doExport('docx')}>DOCX</Button>
      </div>
    </div>
  );
}

