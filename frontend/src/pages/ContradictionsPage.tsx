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
  ReportComparisonRecord, ComparisonDimension, ComparisonDifference,
  ComparisonCitation, ComparisonChatMessage, DashboardOverviewData
} from '../api/types';
import {
  GENERAL_CATEGORIES,
  cleanComparisonText,
  normalizeComparisonSections,
  type GeneralCategoryId,
} from '../lib/comparisonHelpers';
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
  EmptyState, Tabs, Dialog, ConfirmDialog, MessageContent, ChatGptResearchTurn, ResearchComposer,
  ProgressTimeline, ApprovalCard, SourcePanel, CompletionCard,
  type StreamStatus, type ResearchDepthMode, type StageItem, type ButtonProps
} from './shared';

/* ============================================================
 * SECTION 13 — REPORT COMPARISON & ANALYSIS (CONTRADICTIONS EVOLVED)
 * ============================================================ */

export function ContradictionsPage() {
  const qc = useQueryClient();
  const toast = useToast();

  // Queries for available source reports
  const { data: sessions = [], isLoading: sessionsLoading } = useSessions();
  const { data: documents = [], isLoading: docsLoading } = useQuery<DocumentRecord[]>({
    queryKey: ['documents'],
    queryFn: async () => asList<DocumentRecord>((await api.get(API.documents.list)).data),
  });
  const { data: projects = [] } = useProjects();

  // Saved comparisons query
  const { data: savedComparisons = [], isLoading: compLoading, refetch: refetchComparisons } = useQuery<ReportComparisonRecord[]>({
    queryKey: ['report-comparisons'],
    queryFn: async () => {
      try {
        const { data } = await api.get<{ comparisons?: ReportComparisonRecord[] }>(API.reportComparison.list);
        return data?.comparisons || asList<ReportComparisonRecord>(data);
      } catch (_) {
        return [];
      }
    },
  });

  // Active comparison state
  const [activeComparison, setActiveComparison] = useState<ReportComparisonRecord | null>(null);
  const [isComparing, setIsComparing] = useState(false);
  const [comparingError, setComparingError] = useState<string | null>(null);

  // Selection state for Report A & B
  const [reportA, setReportA] = useState<{ id: string; type: 'uploaded' | 'generated'; title: string } | null>(null);
  const [reportB, setReportB] = useState<{ id: string; type: 'uploaded' | 'generated'; title: string } | null>(null);
  const [tabA, setTabA] = useState<'uploaded' | 'generated'>('uploaded');
  const [tabB, setTabB] = useState<'uploaded' | 'generated'>('generated');
  const [searchA, setSearchA] = useState('');
  const [searchB, setSearchB] = useState('');
  const [projectA, setProjectA] = useState('all');
  const [projectB, setProjectB] = useState('all');

  // Direct upload state
  const [uploadingA, setUploadingA] = useState(false);
  const [uploadingB, setUploadingB] = useState(false);
  const fileRefA = useRef<HTMLInputElement>(null);
  const fileRefB = useRef<HTMLInputElement>(null);

  // Results view filters
  const [dimensionFilter, setDimensionFilter] = useState<'all' | GeneralCategoryId>('all');
  const [expandedDims, setExpandedDims] = useState<Set<string>>(new Set());

  // Dual-report chat state
  const [chatMessages, setChatMessages] = useState<ComparisonChatMessage[]>([]);
  const [chatInput, setChatInput] = useState('');
  const [chatBusy, setChatBusy] = useState(false);
  const chatEndRef = useRef<HTMLDivElement>(null);
  const chatTaRef = useRef<HTMLTextAreaElement>(null);

  // Export state
  const [exportBusy, setExportBusy] = useState(false);

  // Delete comparison modal
  const [deleteConfirmId, setDeleteConfirmId] = useState<string | null>(null);
  const [deleteBusy, setDeleteBusy] = useState(false);

  const toggleDimExpand = (id: string) => {
    setExpandedDims((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  // Load chat messages & reset section filters when active comparison changes
  useEffect(() => {
    setDimensionFilter('all');
    setExpandedDims(new Set());
    if (!activeComparison?.comparison_id) {
      setChatMessages([]);
      return;
    }
    api.get<{ messages?: ComparisonChatMessage[] }>(API.reportComparison.messages(activeComparison.comparison_id))
      .then(({ data }) => setChatMessages(data?.messages || asList<ComparisonChatMessage>(data)))
      .catch(() => setChatMessages([]));
  }, [activeComparison?.comparison_id]);

  // Auto-resize ChatGPT-style comparison textarea
  useEffect(() => {
    const ta = chatTaRef.current;
    if (ta) {
      ta.style.height = 'auto';
      ta.style.height = `${Math.min(ta.scrollHeight, 200)}px`;
    }
  }, [chatInput]);

  // Smoothly keep new chat turns in view
  useEffect(() => {
    if (chatMessages.length > 0 || chatBusy) {
      chatEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }
  }, [chatMessages.length, chatBusy]);

  // Inline document upload handler
  const handleDirectUpload = async (file: File, target: 'A' | 'B') => {
    const isA = target === 'A';
    isA ? setUploadingA(true) : setUploadingB(true);
    try {
      const fd = new FormData();
      fd.append('file', file);
      const { data } = await api.post(API.documents.upload, fd);
      const newDocId = (data as any)?.document_id || (data as any)?.id;
      const filename = (data as any)?.original_filename || file.name;
      toast.push(`Uploaded "${filename}" successfully.`, 'success');
      qc.invalidateQueries({ queryKey: ['documents'] });

      // Auto-select this newly uploaded document
      if (isA) {
        setReportA({ id: newDocId, type: 'uploaded', title: filename });
        setTabA('uploaded');
      } else {
        setReportB({ id: newDocId, type: 'uploaded', title: filename });
        setTabB('uploaded');
      }
    } catch (err) {
      toast.push(apiError(err), 'error');
    } finally {
      isA ? setUploadingA(false) : setUploadingB(false);
    }
  };

  // Launch comparison
  const handleRunComparison = async () => {
    setComparingError(null);
    if (!reportA || !reportB) {
      setComparingError('Please select both Report A and Report B before comparing.');
      return;
    }
    if (reportA.id === reportB.id && reportA.type === reportB.type) {
      setComparingError('Report A and Report B cannot be the exact same report. Please select two distinct reports.');
      return;
    }

    setIsComparing(true);
    try {
      const { data } = await api.post<ReportComparisonRecord>(API.reportComparison.create, {
        report_a_id: reportA.id,
        report_a_type: reportA.type,
        report_b_id: reportB.id,
        report_b_type: reportB.type,
        title: `Comparison: ${reportA.title.slice(0, 32)} vs ${reportB.title.slice(0, 32)}`,
      });
      setActiveComparison(data);
      refetchComparisons();
      toast.push('Report comparison analysis completed.', 'success');
    } catch (err) {
      const msg = apiError(err);
      setComparingError(msg);
      toast.push(msg, 'error');
    } finally {
      setIsComparing(false);
    }
  };

  // Send question in dual-report chat
  const handleSendChat = async (questionText?: string) => {
    const q = (questionText || chatInput).trim();
    if (!q || !activeComparison?.comparison_id || chatBusy) return;

    setChatInput('');
    setChatBusy(true);

    // Optimistically add user question
    const tempUserMsg: ComparisonChatMessage = {
      message_id: `temp-${Date.now()}`,
      comparison_id: activeComparison.comparison_id,
      owner_id: '',
      role: 'user',
      content: q,
      created_at: new Date().toISOString(),
    };
    setChatMessages((prev) => [...prev, tempUserMsg]);

    try {
      const { data } = await api.post<{ message: string; citations: ComparisonCitation[]; created_at: string }>(
        API.reportComparison.chat(activeComparison.comparison_id),
        { question: q }
      );
      const asstMsg: ComparisonChatMessage = {
        message_id: `asst-${Date.now()}`,
        comparison_id: activeComparison.comparison_id,
        owner_id: '',
        role: 'assistant',
        content: data.message,
        citations: data.citations || [],
        created_at: data.created_at || new Date().toISOString(),
      };
      setChatMessages((prev) => [...prev, asstMsg]);
    } catch (err) {
      const msg = apiError(err);
      toast.push('Failed to get answer: ' + msg, 'error');
      setChatMessages((prev) => [
        ...prev,
        {
          message_id: `asst-err-${Date.now()}`,
          comparison_id: activeComparison.comparison_id,
          owner_id: '',
          role: 'assistant',
          content: `> **Comparison Chat Error:** Could not generate a reply right now (${msg}). Please try again.`,
          citations: [],
          created_at: new Date().toISOString(),
        },
      ]);
    } finally {
      setChatBusy(false);
    }
  };

  // Export comparison
  const handleExport = async (format: 'pdf' | 'docx' | 'markdown') => {
    if (!activeComparison?.comparison_id) return;
    setExportBusy(true);
    try {
      await downloadComparisonExport(activeComparison.comparison_id, format);
      toast.push(`Exported report comparison as ${format.toUpperCase()}.`, 'success');
    } catch (err) {
      toast.push('Export failed: ' + apiError(err), 'error');
    } finally {
      setExportBusy(false);
    }
  };

  // Delete comparison
  const handleDeleteComparison = async (id: string) => {
    setDeleteBusy(true);
    try {
      await api.delete(API.reportComparison.delete(id));
      toast.push('Comparison deleted.', 'success');
      refetchComparisons();
      if (activeComparison?.comparison_id === id) {
        setActiveComparison(null);
      }
      setDeleteConfirmId(null);
    } catch (err) {
      toast.push(apiError(err), 'error');
    } finally {
      setDeleteBusy(false);
    }
  };

  // Filter sources for selection
  const filteredDocsA = documents.filter((d) => {
    if (projectA !== 'all' && d.project_id !== projectA) return false;
    return !searchA || d.original_filename.toLowerCase().includes(searchA.toLowerCase());
  });
  const filteredDocsB = documents.filter((d) => {
    if (projectB !== 'all' && d.project_id !== projectB) return false;
    return !searchB || d.original_filename.toLowerCase().includes(searchB.toLowerCase());
  });

  const filteredSessionsA = sessions.filter((s) => {
    if (projectA !== 'all' && s.project_id !== projectA) return false;
    const title = (s.title || s.topic || s.query || '').toLowerCase();
    return !searchA || title.includes(searchA.toLowerCase());
  });
  const filteredSessionsB = sessions.filter((s) => {
    if (projectB !== 'all' && s.project_id !== projectB) return false;
    const title = (s.title || s.topic || s.query || '').toLowerCase();
    return !searchB || title.includes(searchB.toLowerCase());
  });

  // Normalize dimensions & discrepancies into 5 general categories
  const rawDims: ComparisonDimension[] =
    activeComparison?.sections_json ||
    activeComparison?.analysis_json?.dimensions ||
    [];

  const keyDifferences: ComparisonDifference[] =
    activeComparison?.differences_json ||
    activeComparison?.analysis_json?.key_differences ||
    [];

  const normalizedSections = useMemo(
    () => normalizeComparisonSections(rawDims, keyDifferences, activeComparison?.analysis_json),
    [rawDims, keyDifferences, activeComparison?.analysis_json]
  );

  const displayedSections = useMemo(
    () =>
      dimensionFilter === 'all'
        ? normalizedSections
        : normalizedSections.filter((s) => s.id === dimensionFilter),
    [normalizedSections, dimensionFilter]
  );

  const executiveSummary = useMemo(
    () => cleanComparisonText(activeComparison?.analysis_json?.executive_summary),
    [activeComparison?.analysis_json?.executive_summary]
  );

  return (
    <div className="mx-auto max-w-7xl px-4 py-8 pioneer-enter">
      {/* Hidden file inputs for direct upload */}
      <input
        ref={fileRefA}
        type="file"
        hidden
        accept=".pdf,.docx,.txt,.md"
        onChange={(e) => {
          const f = e.target.files?.[0];
          if (f) handleDirectUpload(f, 'A');
        }}
      />
      <input
        ref={fileRefB}
        type="file"
        hidden
        accept=".pdf,.docx,.txt,.md"
        onChange={(e) => {
          const f = e.target.files?.[0];
          if (f) handleDirectUpload(f, 'B');
        }}
      />

      {/* Header & Controls */}
      <div className="mb-8 flex flex-col md:flex-row md:items-center justify-between gap-4 border-b border-[#262624] pb-5">
        <div>
          <h1 className="font-serif text-2xl font-medium text-[#F4F3EF]">Report Comparison</h1>
          <p className="mt-1 text-xs text-[#9C9A94] max-w-xl leading-relaxed">
            Compare two reports side by side, synthesize key differences, and ask follow-up questions grounded in both.
          </p>
        </div>

        {/* Action Toolbar */}
        <div className="flex flex-wrap items-center gap-2">
          {/* Saved Comparisons Dropdown */}
          {savedComparisons.length > 0 && (
            <div className="flex items-center gap-1.5 rounded-lg border border-[#2B2B2B] bg-[#0E0E0E] px-2.5 py-1 text-xs text-[#9E9E9E]">
              <History className="h-3.5 w-3.5 text-[#FFFFFF]" />
              <select
                value={activeComparison?.comparison_id || ''}
                onChange={(e) => {
                  const match = savedComparisons.find((c) => c.comparison_id === e.target.value);
                  if (match) setActiveComparison(match);
                }}
                className="bg-transparent text-[#FFFFFF] focus:outline-none max-w-[180px] truncate"
              >
                <option value="">Saved Comparisons ({savedComparisons.length})</option>
                {savedComparisons.map((c) => (
                  <option key={c.comparison_id} value={c.comparison_id}>
                    {c.title}
                  </option>
                ))}
              </select>
            </div>
          )}

          {activeComparison ? (
            <>
              {/* Export Button */}
              <div className="flex items-center gap-1">
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => handleExport('pdf')}
                  loading={exportBusy}
                  className="h-8 text-xs"
                >
                  <Download className="h-3.5 w-3.5" /> PDF
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => handleExport('docx')}
                  loading={exportBusy}
                  className="h-8 text-xs"
                >
                  DOCX
                </Button>
              </div>

              {/* Delete Active Comparison */}
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setDeleteConfirmId(activeComparison.comparison_id)}
                className="h-8 text-xs text-red-400 hover:text-red-300"
                title="Delete this comparison"
              >
                <Trash2 className="h-3.5 w-3.5" />
              </Button>

              {/* New Comparison Action */}
              <Button
                variant="primary"
                size="sm"
                onClick={() => {
                  setActiveComparison(null);
                  setReportA(null);
                  setReportB(null);
                }}
                className="h-8 text-xs"
              >
                <Plus className="h-3.5 w-3.5 mr-1" /> New Comparison
              </Button>
            </>
          ) : null}
        </div>
      </div>

      {/* PRIMARY INTERFACE: TWO-REPORT SELECTION WORKSPACE (Shown when no active comparison) */}
      {!activeComparison && (
        <div className="space-y-6">
          {comparingError && (
            <div className="flex items-center gap-2 rounded-xl border border-rose-500/40 bg-rose-500/10 p-4 text-xs text-rose-300">
              <AlertTriangle className="h-4 w-4 shrink-0 text-rose-400" />
              <span>{comparingError}</span>
            </div>
          )}

          {/* Side-by-Side Report Selection Grid */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            {/* ── LEFT PANEL: REPORT A ── */}
            <div className={cn('card-pioneer p-5 flex flex-col justify-between border', reportA ? 'border-[#D97706]/50 bg-[#181816]' : 'border-[#262624]')}>
              <div>
                <div className="flex items-center justify-between mb-3 border-b border-[#222222] pb-3">
                  <div className="flex items-center gap-2">
                    <span className="grid h-6 w-6 place-items-center rounded bg-[#FFFFFF] font-serif text-xs font-bold text-[#000000]">A</span>
                    <h2 className="font-serif text-lg font-semibold text-[#FFFFFF]">Report A</h2>
                  </div>
                  {reportA && (
                    <span className="inline-flex items-center gap-1 rounded bg-emerald-500/10 border border-emerald-500/30 px-2 py-0.5 text-[11px] text-emerald-400">
                      <CheckCircle2 className="h-3 w-3" /> Selected
                    </span>
                  )}
                </div>

                {/* Sub-tabs: Uploaded Documents vs Generated Reports */}
                <div className="flex items-center justify-between gap-2 mb-3">
                  <div className="flex rounded-lg border border-[#2B2B2B] bg-[#0E0E0E] p-0.5">
                    <button
                      type="button"
                      onClick={() => setTabA('uploaded')}
                      className={cn('flex items-center gap-1.5 px-3 py-1 text-xs rounded-md font-medium transition-all', tabA === 'uploaded' ? 'bg-[#FFFFFF] text-[#000000] font-semibold shadow-sm' : 'text-[#7A7A7A] hover:text-[#F5F5F5]')}
                    >
                      <Files className="h-3 w-3" /> Uploaded ({documents.length})
                    </button>
                    <button
                      type="button"
                      onClick={() => setTabA('generated')}
                      className={cn('flex items-center gap-1.5 px-3 py-1 text-xs rounded-md font-medium transition-all', tabA === 'generated' ? 'bg-[#FFFFFF] text-[#000000] font-semibold shadow-sm' : 'text-[#7A7A7A] hover:text-[#F5F5F5]')}
                    >
                      <FileText className="h-3 w-3" /> Generated ({sessions.length})
                    </button>
                  </div>

                  {tabA === 'uploaded' && (
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => fileRefA.current?.click()}
                      loading={uploadingA}
                      className="h-7 text-xs px-2 gap-1 border-[#FFFFFF]/50 text-[#FFFFFF] hover:bg-[#FFFFFF]/10"
                    >
                      <UploadCloud className="h-3 w-3" /> Upload PDF
                    </Button>
                  )}
                </div>

                {/* Filter and search */}
                <div className="flex items-center gap-2 mb-3">
                  <div className="relative flex-1">
                    <Search className="pointer-events-none absolute left-3 top-2.5 h-3.5 w-3.5 text-[#7A7A7A]" />
                    <Input
                      value={searchA}
                      onChange={(e) => setSearchA(e.target.value)}
                      placeholder={tabA === 'uploaded' ? 'Search uploaded documents…' : 'Search generated reports…'}
                      className="py-1.5 pl-8 text-xs h-8"
                    />
                  </div>
                  {projects.length > 0 && (
                    <select
                      value={projectA}
                      onChange={(e) => setProjectA(e.target.value)}
                      className="rounded-lg border border-[#2B2B2B] bg-[#0E0E0E] px-2 py-1 text-xs text-[#FFFFFF] h-8 focus:outline-none focus:border-[#FFFFFF]"
                    >
                      <option value="all">All Projects</option>
                      {projects.map((p) => (
                        <option key={p.project_id || p.id} value={p.project_id || p.id}>{p.name}</option>
                      ))}
                    </select>
                  )}
                </div>

                {/* Scrollable list */}
                <div className="h-64 overflow-y-auto space-y-2 pr-1">
                  {tabA === 'uploaded' ? (
                    filteredDocsA.length === 0 ? (
                      <p className="py-8 text-center text-xs text-[#7A7A7A]">No uploaded documents match your filter.</p>
                    ) : (
                      filteredDocsA.map((d) => {
                        const docId = d.document_id || d.id || '';
                        const isSelected = reportA?.id === docId && reportA?.type === 'uploaded';
                        return (
                          <div
                            key={docId}
                            onClick={() => setReportA({ id: docId, type: 'uploaded', title: d.original_filename })}
                            className={cn('cursor-pointer rounded-lg border p-3 transition-all', isSelected ? 'border-[#D97706]/60 bg-[#D97706]/10' : 'border-[#222222] bg-[#0E0E0E]/60 hover:border-[#2B2B2B] hover:bg-[#161616]')}
                          >
                            <div className="flex items-center justify-between">
                              <span className="font-medium text-xs text-[#F5F5F5] truncate max-w-[240px]">{d.original_filename}</span>
                              <Badge className="text-[10px] border-[#2B2B2B]">{(d.size_bytes / 1024).toFixed(0)} KB</Badge>
                            </div>
                            <div className="mt-1 flex items-center gap-2 text-[11px] text-[#7A7A7A]">
                              <span>{fmtDate(d.created_at)}</span>
                              <span>·</span>
                              <span className="text-[#FFFFFF] font-mono">{d.chunk_count ?? 0} chunks</span>
                            </div>
                          </div>
                        );
                      })
                    )
                  ) : filteredSessionsA.length === 0 ? (
                    <p className="py-8 text-center text-xs text-[#7A7A7A]">No generated reports match your filter.</p>
                  ) : (
                    filteredSessionsA.map((s) => {
                      const sid = s.id || s.session_id || '';
                      const title = s.title || s.topic || s.query || 'Untitled Report';
                      const isSelected = reportA?.id === sid && reportA?.type === 'generated';
                      return (
                        <div
                          key={sid}
                          onClick={() => setReportA({ id: sid, type: 'generated', title })}
                          className={cn('cursor-pointer rounded-lg border p-3 transition-all', isSelected ? 'border-[#FFFFFF] bg-[#FFFFFF]/10 shadow-[0_0_12px_rgba(255,255,255,0.2)]' : 'border-[#222222] bg-[#0E0E0E]/60 hover:border-[#2B2B2B] hover:bg-[#161616]')}
                        >
                          <div className="flex items-center justify-between">
                            <span className="font-medium text-xs text-[#F5F5F5] truncate max-w-[240px]">{title}</span>
                            <StatusBadge status={s.status} />
                          </div>
                          <div className="mt-1 flex items-center gap-2 text-[11px] text-[#7A7A7A]">
                            <span>{fmtDate(s.timestamp || s.created_at)}</span>
                            <span>·</span>
                            <span className="text-[#FFFFFF] font-mono">{s.sources_count ?? 0} sources</span>
                            <span>·</span>
                            <span className="text-[#FFFFFF] font-mono">{s.claims_count ?? 0} claims</span>
                          </div>
                        </div>
                      );
                    })
                  )}
                </div>
              </div>

              {/* Selected report footer summary */}
              <div className="mt-4 border-t border-[#222222] pt-3 text-xs">
                {reportA ? (
                  <div className="flex items-center justify-between">
                    <span className="text-[#9E9E9E]">Selected: <strong className="text-[#F5F5F5]">{reportA.title}</strong></span>
                    <button onClick={() => setReportA(null)} className="text-[#7A7A7A] hover:text-red-400">Clear</button>
                  </div>
                ) : (
                  <span className="text-[#7A7A7A] italic">Select a report from the list above or upload one directly.</span>
                )}
              </div>
            </div>

            {/* ── RIGHT PANEL: REPORT B ── */}
            <div className={cn('card-pioneer p-5 flex flex-col justify-between border', reportB ? 'border-[#D97706]/50 bg-[#181816]' : 'border-[#262624]')}>
              <div>
                <div className="flex items-center justify-between mb-3 border-b border-[#222222] pb-3">
                  <div className="flex items-center gap-2">
                    <span className="grid h-6 w-6 place-items-center rounded bg-[#FFFFFF] font-serif text-xs font-bold text-[#000000]">B</span>
                    <h2 className="font-serif text-lg font-semibold text-[#FFFFFF]">Report B</h2>
                  </div>
                  {reportB && (
                    <span className="inline-flex items-center gap-1 rounded bg-emerald-500/10 border border-emerald-500/30 px-2 py-0.5 text-[11px] text-emerald-400">
                      <CheckCircle2 className="h-3 w-3" /> Selected
                    </span>
                  )}
                </div>

                {/* Sub-tabs: Uploaded Documents vs Generated Reports */}
                <div className="flex items-center justify-between gap-2 mb-3">
                  <div className="flex rounded-lg border border-[#2B2B2B] bg-[#0E0E0E] p-0.5">
                    <button
                      type="button"
                      onClick={() => setTabB('uploaded')}
                      className={cn('flex items-center gap-1.5 px-3 py-1 text-xs rounded-md font-medium transition-all', tabB === 'uploaded' ? 'bg-[#FFFFFF] text-[#000000] font-semibold shadow-sm' : 'text-[#7A7A7A] hover:text-[#F5F5F5]')}
                    >
                      <Files className="h-3 w-3" /> Uploaded ({documents.length})
                    </button>
                    <button
                      type="button"
                      onClick={() => setTabB('generated')}
                      className={cn('flex items-center gap-1.5 px-3 py-1 text-xs rounded-md font-medium transition-all', tabB === 'generated' ? 'bg-[#FFFFFF] text-[#000000] font-semibold shadow-sm' : 'text-[#7A7A7A] hover:text-[#F5F5F5]')}
                    >
                      <FileText className="h-3 w-3" /> Generated ({sessions.length})
                    </button>
                  </div>

                  {tabB === 'uploaded' && (
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => fileRefB.current?.click()}
                      loading={uploadingB}
                      className="h-7 text-xs px-2 gap-1 border-[#FFFFFF]/50 text-[#FFFFFF] hover:bg-[#FFFFFF]/10"
                    >
                      <UploadCloud className="h-3 w-3" /> Upload PDF
                    </Button>
                  )}
                </div>

                {/* Filter and search */}
                <div className="flex items-center gap-2 mb-3">
                  <div className="relative flex-1">
                    <Search className="pointer-events-none absolute left-3 top-2.5 h-3.5 w-3.5 text-[#7A7A7A]" />
                    <Input
                      value={searchB}
                      onChange={(e) => setSearchB(e.target.value)}
                      placeholder={tabB === 'uploaded' ? 'Search uploaded documents…' : 'Search generated reports…'}
                      className="py-1.5 pl-8 text-xs h-8"
                    />
                  </div>
                  {projects.length > 0 && (
                    <select
                      value={projectB}
                      onChange={(e) => setProjectB(e.target.value)}
                      className="rounded-lg border border-[#2B2B2B] bg-[#0E0E0E] px-2 py-1 text-xs text-[#FFFFFF] h-8 focus:outline-none focus:border-[#FFFFFF]"
                    >
                      <option value="all">All Projects</option>
                      {projects.map((p) => (
                        <option key={p.project_id || p.id} value={p.project_id || p.id}>{p.name}</option>
                      ))}
                    </select>
                  )}
                </div>

                {/* Scrollable list */}
                <div className="h-64 overflow-y-auto space-y-2 pr-1">
                  {tabB === 'uploaded' ? (
                    filteredDocsB.length === 0 ? (
                      <p className="py-8 text-center text-xs text-[#7A7A7A]">No uploaded documents match your filter.</p>
                    ) : (
                      filteredDocsB.map((d) => {
                        const docId = d.document_id || d.id || '';
                        const isSelected = reportB?.id === docId && reportB?.type === 'uploaded';
                        return (
                          <div
                            key={docId}
                            onClick={() => setReportB({ id: docId, type: 'uploaded', title: d.original_filename })}
                            className={cn('cursor-pointer rounded-lg border p-3 transition-all', isSelected ? 'border-[#D97706]/60 bg-[#D97706]/10' : 'border-[#222222] bg-[#0E0E0E]/60 hover:border-[#2B2B2B] hover:bg-[#161616]')}
                          >
                            <div className="flex items-center justify-between">
                              <span className="font-medium text-xs text-[#F5F5F5] truncate max-w-[240px]">{d.original_filename}</span>
                              <Badge className="text-[10px] border-[#2B2B2B]">{(d.size_bytes / 1024).toFixed(0)} KB</Badge>
                            </div>
                            <div className="mt-1 flex items-center gap-2 text-[11px] text-[#7A7A7A]">
                              <span>{fmtDate(d.created_at)}</span>
                              <span>·</span>
                              <span className="text-[#FFFFFF] font-mono">{d.chunk_count ?? 0} chunks</span>
                            </div>
                          </div>
                        );
                      })
                    )
                  ) : filteredSessionsB.length === 0 ? (
                    <p className="py-8 text-center text-xs text-[#7A7A7A]">No generated reports match your filter.</p>
                  ) : (
                    filteredSessionsB.map((s) => {
                      const sid = s.id || s.session_id || '';
                      const title = s.title || s.topic || s.query || 'Untitled Report';
                      const isSelected = reportB?.id === sid && reportB?.type === 'generated';
                      return (
                        <div
                          key={sid}
                          onClick={() => setReportB({ id: sid, type: 'generated', title })}
                          className={cn('cursor-pointer rounded-lg border p-3 transition-all', isSelected ? 'border-[#FFFFFF] bg-[#FFFFFF]/10 shadow-[0_0_12px_rgba(255,255,255,0.2)]' : 'border-[#222222] bg-[#0E0E0E]/60 hover:border-[#2B2B2B] hover:bg-[#161616]')}
                        >
                          <div className="flex items-center justify-between">
                            <span className="font-medium text-xs text-[#F5F5F5] truncate max-w-[240px]">{title}</span>
                            <StatusBadge status={s.status} />
                          </div>
                          <div className="mt-1 flex items-center gap-2 text-[11px] text-[#7A7A7A]">
                            <span>{fmtDate(s.timestamp || s.created_at)}</span>
                            <span>·</span>
                            <span className="text-[#FFFFFF] font-mono">{s.sources_count ?? 0} sources</span>
                            <span>·</span>
                            <span className="text-[#FFFFFF] font-mono">{s.claims_count ?? 0} claims</span>
                          </div>
                        </div>
                      );
                    })
                  )}
                </div>
              </div>

              {/* Selected report footer summary */}
              <div className="mt-4 border-t border-[#222222] pt-3 text-xs">
                {reportB ? (
                  <div className="flex items-center justify-between">
                    <span className="text-[#9E9E9E]">Selected: <strong className="text-[#F5F5F5]">{reportB.title}</strong></span>
                    <button onClick={() => setReportB(null)} className="text-[#7A7A7A] hover:text-red-400">Clear</button>
                  </div>
                ) : (
                  <span className="text-[#7A7A7A] italic">Select a report from the list above or upload one directly.</span>
                )}
              </div>
            </div>
          </div>

          {/* Prominent COMPARE REPORTS Trigger */}
          <div className="flex flex-col items-center justify-center pt-2">
            <Button
              variant="primary"
              size="md"
              onClick={handleRunComparison}
              loading={isComparing}
              disabled={!reportA || !reportB || isComparing}
              className="px-8 py-3 text-sm font-semibold tracking-wide btn-pioneer-primary shadow-xl"
            >
              <GitCompare className="h-4 w-4 mr-2" />
              {isComparing ? 'Analyzing & Cross-Examining Reports…' : 'COMPARE REPORTS'}
            </Button>
            <p className="mt-2 text-xs text-[#7A7A7A]">
              Supports all combinations: Uploaded vs Generated, Generated vs Generated, Uploaded vs Uploaded.
            </p>
          </div>
        </div>
      )}

      {/* COMPARISON RESULTS WORKSPACE (Minimal ChatGPT-Style Reading Column) */}
      {activeComparison && (
        <div className="mx-auto max-w-4xl space-y-8">
          {/* Quiet Header Strip: Report A vs Report B */}
          <div className="flex flex-col gap-3 border-b border-[#262624] pb-5 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:gap-4 min-w-0">
              <div className="flex items-center gap-2 min-w-0">
                <span className="grid h-5 w-5 shrink-0 place-items-center rounded-full bg-[#F4F3EF] font-serif text-[11px] font-semibold text-[#0F0F0E]">
                  A
                </span>
                <span className="truncate font-serif text-[15px] font-medium text-[#F4F3EF]" title={activeComparison.report_a_title}>
                  {activeComparison.report_a_title}
                </span>
                <span className="shrink-0 font-mono text-[10px] uppercase tracking-wider text-[#9C9A94]">
                  {activeComparison.report_a_type}
                </span>
              </div>

              <span className="hidden sm:inline font-mono text-xs text-[#7E7C77]">vs</span>

              <div className="flex items-center gap-2 min-w-0">
                <span className="grid h-5 w-5 shrink-0 place-items-center rounded-full border border-[#3A3A37] bg-[#1B1B19] font-serif text-[11px] font-semibold text-[#F4F3EF]">
                  B
                </span>
                <span className="truncate font-serif text-[15px] font-medium text-[#F4F3EF]" title={activeComparison.report_b_title}>
                  {activeComparison.report_b_title}
                </span>
                <span className="shrink-0 font-mono text-[10px] uppercase tracking-wider text-[#9C9A94]">
                  {activeComparison.report_b_type}
                </span>
              </div>
            </div>
          </div>

          {/* Executive Summary Callout */}
          {executiveSummary && (
            <div className="rounded-r-xl border-l-2 border-[#D97706] bg-[#151514] px-5 py-4">
              <div className="mb-1.5 text-[11px] font-medium uppercase tracking-[0.06em] text-[#D97706]">
                Comparative Summary
              </div>
              <MessageContent content={executiveSummary} />
            </div>
          )}

          {/* Minimal General-Category Cross-Examination */}
          <section className="space-y-6">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <h2 className="font-serif text-xl font-medium text-[#F4F3EF]">Comparative Breakdown</h2>
              <div className="flex flex-wrap gap-1.5">
                {[
                  { id: 'all' as const, label: 'All' },
                  ...GENERAL_CATEGORIES.filter((cat) =>
                    normalizedSections.some((sec) => sec.id === cat.id)
                  ),
                ].map((tab) => (
                  <button
                    key={tab.id}
                    type="button"
                    onClick={() => setDimensionFilter(tab.id)}
                    className={cn(
                      'cursor-pointer rounded-full px-3 py-1 text-xs transition-colors',
                      dimensionFilter === tab.id
                        ? 'bg-[#F4F3EF] font-medium text-[#0F0F0E]'
                        : 'bg-[#171716] text-[#9C9A94] hover:bg-[#1F1F1D] hover:text-[#F4F3EF]'
                    )}
                  >
                    {tab.label}
                  </button>
                ))}
              </div>
            </div>

            {displayedSections.length === 0 ? (
              <p className="py-6 text-sm text-[#9C9A94]">
                No comparative notes available for this category yet. Ask a follow-up question below to explore this aspect directly.
              </p>
            ) : (
              <div className="space-y-8">
                {displayedSections.map((sec) => {
                  const isExpanded = expandedDims.has(sec.id);
                  const hasEvidence = sec.evidenceA.length > 0 || sec.evidenceB.length > 0;
                  const hasReportColumns = Boolean(sec.reportA || sec.reportB);

                  return (
                    <article key={sec.id} className="space-y-4 border-t border-[#262624] pt-7 first:border-t-0 first:pt-2">
                      <h3 className="flex items-center gap-2.5 font-serif text-lg font-medium text-[#F4F3EF]">
                        <span className="h-4 w-[3px] shrink-0 rounded-full bg-[#D97706]" aria-hidden="true" />
                        <span>{sec.title}</span>
                      </h3>

                      {sec.verdict && (
                        <MessageContent content={sec.verdict} />
                      )}

                      {hasReportColumns && (
                        <div className="grid grid-cols-1 gap-6 pt-1 md:grid-cols-2 md:gap-8 md:divide-x md:divide-[#262624]">
                          <div className="min-w-0 space-y-2">
                            <div className="font-mono text-[11px] font-medium text-[#9C9A94] truncate" title={activeComparison.report_a_title}>
                              A · {activeComparison.report_a_title}
                            </div>
                            {sec.reportA ? (
                              <MessageContent content={sec.reportA} compact />
                            ) : (
                              <p className="text-[13.5px] italic text-[#7E7C77]">No direct coverage in this section.</p>
                            )}
                          </div>

                          <div className="min-w-0 space-y-2 md:pl-8">
                            <div className="font-mono text-[11px] font-medium text-[#9C9A94] truncate" title={activeComparison.report_b_title}>
                              B · {activeComparison.report_b_title}
                            </div>
                            {sec.reportB ? (
                              <MessageContent content={sec.reportB} compact />
                            ) : (
                              <p className="text-[13.5px] italic text-[#7E7C77]">No direct coverage in this section.</p>
                            )}
                          </div>
                        </div>
                      )}

                      {hasEvidence && (
                        <div className="pt-1">
                          <button
                            type="button"
                            onClick={() => toggleDimExpand(sec.id)}
                            className="inline-flex cursor-pointer items-center gap-1.5 text-xs text-[#9C9A94] transition-colors hover:text-[#F4F3EF]"
                          >
                            {isExpanded ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
                            <span>{isExpanded ? 'Hide source excerpts' : 'View source excerpts'}</span>
                          </button>

                          {isExpanded && (
                            <div className="mt-3 grid grid-cols-1 gap-4 pt-2 md:grid-cols-2 md:gap-8">
                              <div className="space-y-2.5">
                                {sec.evidenceA.map((ev, i) => (
                                  <blockquote key={i} className="border-l-2 border-[#3A3A37] pl-3 text-[13px] leading-relaxed text-[#C7C5BF]">
                                    “{ev.passage}”
                                    <span className="mt-1 block font-mono text-[10.5px] text-[#7E7C77]">
                                      Report A · {ev.section || 'Excerpt'}
                                    </span>
                                  </blockquote>
                                ))}
                              </div>
                              <div className="space-y-2.5">
                                {sec.evidenceB.map((ev, i) => (
                                  <blockquote key={i} className="border-l-2 border-[#3A3A37] pl-3 text-[13px] leading-relaxed text-[#C7C5BF]">
                                    “{ev.passage}”
                                    <span className="mt-1 block font-mono text-[10.5px] text-[#7E7C77]">
                                      Report B · {ev.section || 'Excerpt'}
                                    </span>
                                  </blockquote>
                                ))}
                              </div>
                            </div>
                          )}
                        </div>
                      )}
                    </article>
                  );
                })}
              </div>
            )}
          </section>

          {/* CHATGPT-STYLE DUAL-REPORT CONVERSATION */}
          <section className="space-y-6 border-t border-[#262624] pt-8">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <h2 className="font-serif text-xl font-medium text-[#F4F3EF]">Chat with both reports</h2>
              <span className="text-xs text-[#9C9A94]">Grounded in Report A &amp; Report B</span>
            </div>

            {chatMessages.length === 0 && (
              <div className="flex flex-wrap gap-2">
                {[
                  'What are the main differences and key points highlighted by both reports?',
                  'Where do these two reports agree or reinforce each other?',
                  'Which report has stronger evidence and methodology?',
                  'Summarize both reports side by side in simple terms.',
                ].map((chip) => (
                  <button
                    key={chip}
                    type="button"
                    onClick={() => handleSendChat(chip)}
                    disabled={chatBusy}
                    className="cursor-pointer rounded-full border border-[#262624] bg-[#171716] px-3.5 py-1.5 text-xs text-[#C7C5BF] transition-colors hover:border-[#3A3A37] hover:bg-[#1E1E1C] hover:text-[#F4F3EF] disabled:opacity-50"
                  >
                    {chip}
                  </button>
                ))}
              </div>
            )}

            {chatMessages.length > 0 && (
              <div className="space-y-6">
                {chatMessages.map((msg, i) => (
                  <div
                    key={msg.message_id || i}
                    className={cn('flex', msg.role === 'user' ? 'justify-end' : 'justify-start')}
                  >
                    {msg.role === 'user' ? (
                      <div className="max-w-[85%] rounded-3xl bg-[#222220] px-4 py-2.5 text-[15px] leading-relaxed text-[#F4F3EF]">
                        <p className="whitespace-pre-wrap">{msg.content}</p>
                      </div>
                    ) : (
                      <ChatGptResearchTurn
                        content={msg.content}
                        provenanceLabel="Comparative Synthesis · Report A & Report B"
                        footerExtra={
                          msg.citations && msg.citations.length > 0 ? (
                            <div className="mt-4 border-t border-[#262624] pt-3">
                              <div className="mb-2 text-[11px] font-medium uppercase tracking-[0.06em] text-[#9C9A94]">
                                Cited sections across both reports
                              </div>
                              <div className="flex flex-wrap gap-1.5">
                                {msg.citations.map((c, ci) => (
                                  <span
                                    key={ci}
                                    title={c.snippet}
                                    className="inline-flex max-w-[280px] items-center gap-1.5 truncate rounded-lg border border-[#262624] bg-[#151514] px-2.5 py-1 font-mono text-[11px] text-[#DFDDD7]"
                                  >
                                    <span className="font-semibold text-[#D97706]">{c.source}</span>
                                    <span className="truncate">{cleanComparisonText(c.section)}</span>
                                  </span>
                                ))}
                              </div>
                            </div>
                          ) : undefined
                        }
                      />
                    )}
                  </div>
                ))}
              </div>
            )}

            {chatBusy && (
              <div className="flex items-center gap-2.5 py-2 text-sm text-[#9C9A94]">
                <span
                  aria-hidden="true"
                  className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-full border border-[#2F2F2C] bg-[#181817] font-serif text-[12px] font-semibold text-[#F4F3EF]"
                >
                  Q
                </span>
                <Loader2 className="h-3.5 w-3.5 animate-spin text-[#D97706]" />
                <span>Synthesizing answer from Report A &amp; Report B…</span>
              </div>
            )}

            <div ref={chatEndRef} />

            {/* ChatGPT-style rounded pill composer */}
            <form
              onSubmit={(e) => {
                e.preventDefault();
                handleSendChat();
              }}
              className="rounded-[26px] border border-[#2A2A28] bg-[#181817] transition-[border-color,background-color] duration-200 focus-within:border-[#3F3F3B] focus-within:bg-[#1B1B1A]"
            >
              <textarea
                ref={chatTaRef}
                value={chatInput}
                onChange={(e) => setChatInput(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !e.shiftKey) {
                    e.preventDefault();
                    handleSendChat();
                  }
                }}
                rows={1}
                disabled={chatBusy}
                placeholder="Ask anything comparing Report A and Report B…"
                className="w-full resize-none border-0 bg-transparent px-5 pt-3.5 pb-1.5 text-[15px] leading-relaxed text-[#F4F3EF] placeholder:text-[#7E7C77] focus:outline-none min-h-[44px]"
              />
              <div className="flex items-center justify-between px-3.5 pb-3 pt-1">
                <span className="pl-2 text-[11px] text-[#7E7C77]">
                  Enter to send · Shift+Enter for new line
                </span>
                <button
                  type="submit"
                  disabled={!chatInput.trim() || chatBusy}
                  aria-label="Ask across both reports"
                  className={cn(
                    'inline-flex h-9 w-9 shrink-0 cursor-pointer items-center justify-center rounded-full transition-colors duration-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#D97706]/60',
                    chatInput.trim() && !chatBusy
                      ? 'bg-[#F4F3EF] text-[#0F0F0E] hover:bg-[#E2E0D8]'
                      : 'bg-[#2A2A28] text-[#6E6C67] cursor-not-allowed'
                  )}
                >
                  {chatBusy ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <ArrowUp className="h-4 w-4" strokeWidth={2} />
                  )}
                </button>
              </div>
            </form>
          </section>
        </div>
      )}

      {/* Delete Confirmation Modal */}
      <ConfirmDialog
        open={Boolean(deleteConfirmId)}
        onClose={() => setDeleteConfirmId(null)}
        onConfirm={() => deleteConfirmId && handleDeleteComparison(deleteConfirmId)}
        busy={deleteBusy}
        title="Delete Report Comparison"
        message="Are you sure you want to permanently delete this report comparison and its conversational history?"
      />
    </div>
  );
}


