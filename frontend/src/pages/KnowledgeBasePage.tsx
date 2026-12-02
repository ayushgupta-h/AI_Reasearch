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
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import {
  Activity, AlertTriangle, Brain, Check, ChevronRight, ExternalLink,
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

import {
  asList, normalizeSession, RESEARCH_MODES, COMPLETED_DEFAULT_STAGES,
  useSessions, useSession, useSessionMutations, useSources, useClaims, useReport, useProjects,
  useResearchStream, deriveStages, findApprovalRequest,
  Button, Input, Textarea, Badge, StatusBadge, Skeleton, Spinner, FullPageSpinner,
  EmptyState, Tabs, Dialog, ConfirmDialog, MessageContent, ResearchComposer,
  ProgressTimeline, ApprovalCard, SourcePanel, CompletionCard,
  type StreamStatus, type ResearchDepthMode, type StageItem, type ButtonProps
} from './shared';

/* ============================================================
 * SECTION 12 — KNOWLEDGE BASE (FULL UI IMPLEMENTATION)
 * ============================================================ */

export function KnowledgeBasePage() {
  const [q, setQ] = useState('');
  const [sourceType, setSourceType] = useState<'all' | 'document' | 'research'>('all');
  const [selectedProject, setSelectedProject] = useState<string>('all');
  const [verificationFilter, setVerificationFilter] = useState<'all' | 'verified'>('all');
  const [results, setResults] = useState<MemoryRecord[]>([]);
  const [busy, setBusy] = useState(false);
  const [stats, setStats] = useState<KnowledgeStats>({
    total_documents: 0,
    total_chunks: 0,
    total_memories: 0,
    contributing_sessions: 0,
  });
  const [initialLoaded, setInitialLoaded] = useState(false);
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const { data: projects = [] } = useProjects();
  const navigate = useNavigate();

  const loadStats = useCallback(async () => {
    try {
      const { data } = await api.get<KnowledgeStats>(API.knowledge.stats);
      if (data) {
        setStats({
          total_documents: data.total_documents || 0,
          total_chunks: data.total_chunks || 0,
          total_memories: data.total_memories || 0,
          contributing_sessions: data.contributing_sessions || 0,
        });
      }
    } catch (_) {}
  }, []);

  const fetchKnowledge = useCallback(
    async (
      searchQuery = '',
      srcType = sourceType,
      proj = selectedProject,
      ver = verificationFilter
    ) => {
      setBusy(true);
      try {
        const params = new URLSearchParams();
        if (searchQuery.trim()) params.set('q', searchQuery.trim());
        if (srcType !== 'all') params.set('source_type', srcType);
        if (proj !== 'all') params.set('project_id', proj);
        if (ver === 'verified') params.set('verification_status', 'verified');
        params.set('k', '40');

        const url = `${API.knowledge.search}?${params.toString()}`;
        const { data } = await api.get<{ results?: MemoryRecord[]; memories?: MemoryRecord[] }>(url);
        setResults(data?.results || data?.memories || asList<MemoryRecord>(data));
      } catch (_) {
        setResults([]);
      } finally {
        setBusy(false);
        setInitialLoaded(true);
      }
    },
    [sourceType, selectedProject, verificationFilter]
  );

  useEffect(() => {
    loadStats();
    fetchKnowledge(q, sourceType, selectedProject, verificationFilter);
  }, [loadStats, fetchKnowledge, sourceType, selectedProject, verificationFilter]);

  const onSearch = (e: FormEvent) => {
    e.preventDefault();
    fetchKnowledge(q, sourceType, selectedProject, verificationFilter);
  };

  const onDeleteRecord = async (recordId: string) => {
    if (!window.confirm('Are you sure you want to remove this record from persistent memory?')) return;
    try {
      await api.delete(API.knowledge.delete(recordId));
      setResults((prev) => prev.filter((r) => r.id !== recordId && r.memory_id !== recordId));
      loadStats();
    } catch (err) {
      alert('Could not delete record: ' + apiError(err));
    }
  };

  return (
    <div className="mx-auto max-w-6xl px-4 py-8">
      {/* Header */}
      <div className="mb-6 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2 mb-1">
            <span className="inline-flex items-center gap-1.5 rounded-full border border-[#FFFFFF]/40 bg-[#FFFFFF]/10 px-2.5 py-0.5 text-[11px] font-medium text-[#FFFFFF]">
              <Brain className="h-3.5 w-3.5 text-[#FFFFFF]" /> Persistent Vector RAG
            </span>
            <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 text-[10px] text-emerald-400">
              <ShieldCheck className="h-3 w-3" /> AES-256-GCM
            </span>
          </div>
          <h1 className="font-serif text-3xl font-semibold text-[#FFFFFF]">
            Research Memory & Knowledge Base
          </h1>
          <p className="text-xs text-[#9E9E9E] mt-1 max-w-2xl leading-relaxed">
            Persistent cross-investigation intelligence system. Unified retrieval combining uploaded
            reference literature and verified research findings across all sessions and projects.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            onClick={() => {
              loadStats();
              fetchKnowledge(q, sourceType, selectedProject, verificationFilter);
            }}
            loading={busy}
          >
            <RefreshCw className="h-3.5 w-3.5 mr-1" /> Refresh
          </Button>
          <Button
            variant="primary"
            size="sm"
            onClick={() => navigate('/app/documents')}
          >
            <UploadCloud className="h-3.5 w-3.5 mr-1" /> Add Documents
          </Button>
        </div>
      </div>

      {/* Real-time Overview Statistics Cards */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3 mb-6">
        <div className="card-pioneer p-4 shadow-md">
          <div className="flex items-center justify-between mb-2">
            <span className="text-xs font-medium text-[#9E9E9E]">Indexed Documents</span>
            <FileText className="h-4 w-4 text-[#FFFFFF]" />
          </div>
          <div className="font-serif text-2xl font-bold text-[#FFFFFF]">{stats.total_documents}</div>
          <p className="text-[11px] text-[#786958] mt-0.5">PDF, DOCX, TXT literature</p>
        </div>

        <div className="card-pioneer p-4 shadow-md">
          <div className="flex items-center justify-between mb-2">
            <span className="text-xs font-medium text-[#9E9E9E]">Vectorized Chunks</span>
            <Files className="h-4 w-4 text-[#FFFFFF]" />
          </div>
          <div className="font-serif text-2xl font-bold text-[#FFFFFF]">{stats.total_chunks}</div>
          <p className="text-[11px] text-[#786958] mt-0.5">ChromaDB encrypted blocks</p>
        </div>

        <div className="card-pioneer p-4 shadow-md">
          <div className="flex items-center justify-between mb-2">
            <span className="text-xs font-medium text-[#9E9E9E]">Research Memories</span>
            <Brain className="h-4 w-4 text-[#FFFFFF]" />
          </div>
          <div className="font-serif text-2xl font-bold text-[#FFFFFF]">{stats.total_memories}</div>
          <p className="text-[11px] text-[#786958] mt-0.5">Summaries, claims & evidence</p>
        </div>

        <div className="card-pioneer p-4 shadow-md">
          <div className="flex items-center justify-between mb-2">
            <span className="text-xs font-medium text-[#9E9E9E]">Contributing Sessions</span>
            <History className="h-4 w-4 text-[#FFFFFF]" />
          </div>
          <div className="font-serif text-2xl font-bold text-[#FFFFFF]">{stats.contributing_sessions}</div>
          <p className="text-[11px] text-[#786958] mt-0.5">Past research runs</p>
        </div>
      </div>

      {/* Semantic Search Bar */}
      <form onSubmit={onSearch} className="flex gap-2 mb-4">
        <div className="relative flex-1">
          <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-[#7A7A7A]" />
          <Input
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Natural-language semantic search across documents, verified claims, and prior investigations…"
            className="pl-9 bg-[#0A0A0A] border-[#2B2B2B] text-[#FFFFFF] placeholder-[#6E6050]"
          />
        </div>
        <Button variant="primary" type="submit" loading={busy}>
          <Search className="h-4 w-4 mr-1" /> Search
        </Button>
        {q && (
          <Button
            variant="outline"
            onClick={() => {
              setQ('');
              fetchKnowledge('', sourceType, selectedProject, verificationFilter);
            }}
          >
            Clear
          </Button>
        )}
      </form>

      {/* Multi-Dimensional Filter Controls */}
      <div className="mb-6 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#222222] bg-[#080808] p-3">
        {/* Source Type Filter Tabs */}
        <div className="flex items-center gap-1 bg-[#181614] p-1 rounded-lg border border-[#3A2A1E]">
          <button
            type="button"
            onClick={() => setSourceType('all')}
            className={`px-3 py-1 text-xs rounded-md font-medium transition-colors ${
              sourceType === 'all'
                ? 'bg-[#FFFFFF] text-[#000000] shadow-sm font-semibold'
                : 'text-[#9E9E9E] hover:text-[#FFFFFF]'
            }`}
          >
            All Knowledge
          </button>
          <button
            type="button"
            onClick={() => setSourceType('document')}
            className={`flex items-center gap-1.5 px-3 py-1 text-xs rounded-md font-medium transition-colors ${
              sourceType === 'document'
                ? 'bg-[#FFFFFF] text-[#000000] shadow-sm font-semibold'
                : 'text-[#9E9E9E] hover:text-[#FFFFFF]'
            }`}
          >
            <FileText className="h-3 w-3" /> Uploaded Documents
          </button>
          <button
            type="button"
            onClick={() => setSourceType('research')}
            className={`flex items-center gap-1.5 px-3 py-1 text-xs rounded-md font-medium transition-colors ${
              sourceType === 'research'
                ? 'bg-[#FFFFFF] text-[#000000] shadow-sm font-semibold'
                : 'text-[#9E9E9E] hover:text-[#FFFFFF]'
            }`}
          >
            <Brain className="h-3 w-3" /> Research Findings
          </button>
        </div>

        {/* Project & Verification Dropdowns */}
        <div className="flex items-center gap-2">
          {/* Project selector */}
          <div className="flex items-center gap-1.5 text-xs text-[#9E9E9E]">
            <FolderKanban className="h-3.5 w-3.5 text-[#FFFFFF]" />
            <select
              value={selectedProject}
              onChange={(e) => setSelectedProject(e.target.value)}
              className="rounded-lg border border-[#2B2B2B] bg-[#141210] px-2.5 py-1 text-xs text-[#FFFFFF] focus:border-[#FFFFFF] focus:outline-none"
            >
              <option value="all">All Projects</option>
              {projects.map((p) => (
                <option key={p.project_id || p.id} value={p.project_id || p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </div>

          {/* Verification Status selector */}
          <div className="flex items-center gap-1.5 text-xs text-[#9E9E9E]">
            <Filter className="h-3.5 w-3.5 text-[#FFFFFF]" />
            <select
              value={verificationFilter}
              onChange={(e) => setVerificationFilter(e.target.value as 'all' | 'verified')}
              className="rounded-lg border border-[#2B2B2B] bg-[#141210] px-2.5 py-1 text-xs text-[#FFFFFF] focus:border-[#FFFFFF] focus:outline-none"
            >
              <option value="all">All Statuses</option>
              <option value="verified">Verified Only</option>
            </select>
          </div>
        </div>
      </div>

      {/* Results Header */}
      <div className="mb-3 flex items-center justify-between text-xs text-[#7A7A7A]">
        <span>
          Showing <strong className="text-[#FFFFFF]">{results.length}</strong> knowledge record
          {results.length === 1 ? '' : 's'}
        </span>
        {results.length > 0 && (
          <span className="font-mono text-[11px] text-[#FFFFFF]">
            ChromaDB Semantic Index · AES-256 Authenticated
          </span>
        )}
      </div>

      {/* Knowledge Cards List */}
      {busy && !initialLoaded ? (
        <div className="space-y-3">
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} className="h-28 rounded-xl" />
          ))}
        </div>
      ) : results.length > 0 ? (
        <div className="space-y-3">
          {results.map((r, i) => {
            const recordId = (r.id || r.memory_id || `rec-${i}`).toString();
            const memoryText =
              r.content || r.content_text || r.summary || (typeof r === 'string' ? r : JSON.stringify(r));
            const meta = (r as any).metadata || {};
            const isDoc =
              r.source_type === 'document' ||
              meta.source_type === 'document' ||
              r.content_type === 'document_chunk' ||
              meta.content_type === 'document_chunk' ||
              Boolean(r.document_id || meta.document_id);

            const cType = r.content_type || meta.content_type || (isDoc ? 'document_chunk' : 'claim');
            const vStatus = r.verification_status || meta.verification_status || 'verified';
            const sessionId = r.session_id || meta.session_id;
            const docId = r.document_id || meta.document_id;
            const filename = r.filename || meta.filename || meta.title || r.topic;
            const isExpanded = expandedId === recordId;

            return (
              <div
                key={recordId}
                className="group card-pioneer p-4 shadow-md"
              >
                {/* Header row */}
                <div className="flex flex-wrap items-center justify-between gap-2 mb-2.5">
                  <div className="flex items-center gap-2">
                    {/* Source & Content Type Badges */}
                    {isDoc ? (
                      <span className="inline-flex items-center gap-1 rounded-md border border-cyan-800/40 bg-cyan-950/40 px-2 py-0.5 text-[10px] font-medium text-cyan-300">
                        <FileText className="h-3 w-3" /> Document Chunk
                      </span>
                    ) : cType === 'summary' ? (
                      <span className="inline-flex items-center gap-1 rounded-md border border-purple-800/40 bg-purple-950/40 px-2 py-0.5 text-[10px] font-medium text-purple-300">
                        <Sparkles className="h-3 w-3" /> Executive Summary
                      </span>
                    ) : cType === 'evidence' ? (
                      <span className="inline-flex items-center gap-1 rounded-md border border-amber-800/40 bg-amber-950/40 px-2 py-0.5 text-[10px] font-medium text-amber-300">
                        <ShieldCheck className="h-3 w-3" /> Evidence Passage
                      </span>
                    ) : (
                      <span className="inline-flex items-center gap-1 rounded-md border border-[#FFFFFF]/40 bg-[#FFFFFF]/10 px-2 py-0.5 text-[10px] font-medium text-[#FFFFFF]">
                        <Brain className="h-3 w-3 text-[#FFFFFF]" /> Research Finding
                      </span>
                    )}

                    {/* Verification Status Badge */}
                    <span
                      className={`inline-flex items-center gap-1 rounded-full px-2 py-0.2 text-[10px] font-medium ${
                        vStatus === 'verified'
                          ? 'border border-emerald-500/30 bg-emerald-500/10 text-emerald-400'
                          : vStatus === 'partially_verified'
                          ? 'border border-amber-500/30 bg-amber-500/10 text-amber-400'
                          : 'border border-[#554332] bg-[#221B14] text-[#9E9E9E]'
                      }`}
                    >
                      <CheckCircle2 className="h-2.5 w-2.5" />
                      {vStatus.replace('_', ' ')}
                    </span>

                    {/* Confidence score pill if present */}
                    {r.confidence != null && (
                      <span className="text-[10px] font-mono text-[#9E9E9E] bg-[#181614] px-1.5 py-0.5 rounded border border-[#222222]">
                        {Math.round(Number(r.confidence) * 100)}% conf
                      </span>
                    )}

                    {/* Source label / Document Name */}
                    {filename && (
                      <span className="text-xs font-serif font-medium text-[#FFFFFF] truncate max-w-xs">
                        {filename}
                      </span>
                    )}
                  </div>

                  {/* Actions */}
                  <div className="flex items-center gap-2">
                    {sessionId && (
                      <button
                        type="button"
                        onClick={() => navigate(`/app/research/${sessionId}`)}
                        className="inline-flex items-center gap-1 text-[11px] text-[#FFFFFF] hover:underline hover:text-[#FFFFFF]"
                      >
                        View Session <ArrowUpRight className="h-3 w-3" />
                      </button>
                    )}
                    {docId && (
                      <button
                        type="button"
                        onClick={() => navigate('/app/documents')}
                        className="inline-flex items-center gap-1 text-[11px] text-cyan-400 hover:underline"
                      >
                        View Documents <ArrowUpRight className="h-3 w-3" />
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => onDeleteRecord(recordId)}
                      title="Delete from knowledge base"
                      className="p-1 text-[#655543] hover:text-red-400 opacity-60 group-hover:opacity-100 transition-opacity"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>

                {/* Content Passage */}
                <div className="text-xs text-[#D8CAB5] leading-relaxed mb-3">
                  {memoryText.length > 280 && !isExpanded ? (
                    <>
                      <p>{memoryText.slice(0, 280)}…</p>
                      <button
                        type="button"
                        onClick={() => setExpandedId(recordId)}
                        className="mt-1 text-[11px] font-medium text-[#FFFFFF] hover:underline"
                      >
                        Show full passage
                      </button>
                    </>
                  ) : (
                    <>
                      <p>{memoryText}</p>
                      {memoryText.length > 280 && (
                        <button
                          type="button"
                          onClick={() => setExpandedId(null)}
                          className="mt-1 text-[11px] font-medium text-[#FFFFFF] hover:underline"
                        >
                          Show less
                        </button>
                      )}
                    </>
                  )}
                </div>

                {/* Footer metadata */}
                <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[#222222] pt-2 text-[11px] text-[#786958] font-mono">
                  <div className="flex items-center gap-2">
                    <span>ChromaDB Vector Store</span>
                    {(meta.project_id || r.project_id) && (
                      <>
                        <span>·</span>
                        <span className="text-[#9E9E9E]">Project: {meta.project_id || r.project_id}</span>
                      </>
                    )}
                    {meta.chunk_index != null && (
                      <>
                        <span>·</span>
                        <span>Chunk #{meta.chunk_index}</span>
                      </>
                    )}
                  </div>
                  {(r.created_at || meta.created_at) && (
                    <span>{fmtDate(r.created_at || meta.created_at)}</span>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      ) : (
        <EmptyState
          icon={<Brain className="h-8 w-8 text-[#FFFFFF]" />}
          title={q ? 'No matching memory findings' : 'Knowledge Base Ready'}
          hint={
            q
              ? 'Try adjusting your search terms or selecting "All Knowledge" to expand your query scope.'
              : 'Upload reference papers and reports in the Documents workspace, or complete an investigation to automatically populate persistent memory.'
          }
        />
      )}
    </div>
  );
}

