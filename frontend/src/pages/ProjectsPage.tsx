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
import { motion } from 'framer-motion';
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
  EmptyState, Tabs, Dialog, ConfirmDialog, MessageContent, ChatGptResearchTurn, ResearchComposer,
  ProgressTimeline, ApprovalCard, SourcePanel, CompletionCard,
  type StreamStatus, type ResearchDepthMode, type StageItem, type ButtonProps
} from './shared';

/* ============================================================
 * SECTION 9 — PROJECTS (FULL UI IMPLEMENTATION)
 * ============================================================ */

export function ProjectsPage() {
  const { data: projects = [], isLoading } = useProjects();
  const { data: sessions = [] } = useSessions();
  const { data: documents = [] } = useQuery<DocumentRecord[]>({
    queryKey: ['documents'],
    queryFn: async () => asList<DocumentRecord>((await api.get(API.documents.list)).data),
  });
  const qc = useQueryClient();
  const toast = useToast();
  const navigate = useNavigate();

  // Create Modal
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [name, setName] = useState('');
  const [desc, setDesc] = useState('');
  const [domain, setDomain] = useState('general');
  const [busy, setBusy] = useState(false);

  // Edit Modal
  const [editProject, setEditProject] = useState<{ id: string; name: string; description: string } | null>(null);
  const [editBusy, setEditBusy] = useState(false);

  // Delete Confirm
  const [deleteId, setDeleteId] = useState<string | null>(null);

  // Details Modal + Project Assistant Chat
  const [viewProject, setViewProject] = useState<Project | null>(null);
  const [projChatInput, setProjChatInput] = useState('');
  const [projChatBusy, setProjChatBusy] = useState(false);
  const [projMessages, setProjMessages] = useState<Array<{ id: string; role: 'user' | 'assistant'; content: string }>>([]);
  const projChatEndRef = useRef<HTMLDivElement>(null);

  const activeViewProjectId = viewProject ? (viewProject.project_id || viewProject.id || '') : '';

  useEffect(() => {
    if (!activeViewProjectId) {
      setProjMessages([]);
      return;
    }
    try {
      const raw = sessionStorage.getItem(`quest_project_chat_${activeViewProjectId}`);
      setProjMessages(raw ? JSON.parse(raw) : []);
    } catch (_) {
      setProjMessages([]);
    }
  }, [activeViewProjectId]);

  useEffect(() => {
    if (!activeViewProjectId) return;
    try {
      sessionStorage.setItem(
        `quest_project_chat_${activeViewProjectId}`,
        JSON.stringify(projMessages.slice(-40))
      );
    } catch (_) {}
    projChatEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }, [projMessages, projChatBusy, activeViewProjectId]);

  const sendProjectQuestion = async (customText?: string) => {
    const q = (customText ?? projChatInput).trim();
    if (!q || !activeViewProjectId || projChatBusy) return;
    const historyPayload = projMessages.slice(-10).map((m) => ({
      role: m.role,
      content: m.content,
    }));
    setProjChatInput('');
    setProjMessages((prev) => [...prev, { id: `pu-${Date.now()}`, role: 'user', content: q }]);
    setProjChatBusy(true);
    try {
      const { data } = await api.post(API.chat.send, {
        project_id: activeViewProjectId,
        message: q,
        history: historyPayload,
      });
      const reply = (data as { reply?: string; answer?: string; message?: string })?.reply ??
        (data as { reply?: string; answer?: string; message?: string })?.answer ??
        (data as { reply?: string; answer?: string; message?: string })?.message ??
        'No response returned.';
      setProjMessages((prev) => [
        ...prev,
        { id: `pa-${Date.now()}`, role: 'assistant', content: String(reply) },
      ]);
    } catch (err) {
      const msg = apiError(err);
      toast.push(msg, 'error');
      setProjMessages((prev) => [
        ...prev,
        {
          id: `pa-err-${Date.now()}`,
          role: 'assistant',
          content: `> **Project Chat Error:** Could not generate a reply right now (${msg}). Please try again.`,
        },
      ]);
    } finally {
      setProjChatBusy(false);
    }
  };

  const createProject = async (e: FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    setBusy(true);
    try {
      await api.post(API.projects.create, { name: name.trim(), description: desc.trim() || null, research_domain: domain });
      toast.push('Project created.', 'success');
      qc.invalidateQueries({ queryKey: ['projects'] });
      setIsModalOpen(false);
      setName(''); setDesc('');
    } catch (err) { toast.push(apiError(err), 'error'); }
    finally { setBusy(false); }
  };

  const updateProject = async (e: FormEvent) => {
    e.preventDefault();
    if (!editProject || !editProject.name.trim()) return;
    setEditBusy(true);
    try {
      await api.patch(API.projects.update(editProject.id), {
        name: editProject.name.trim(),
        description: editProject.description.trim() || null,
      });
      toast.push('Project updated.', 'success');
      qc.invalidateQueries({ queryKey: ['projects'] });
      setEditProject(null);
    } catch (err) { toast.push(apiError(err), 'error'); }
    finally { setEditBusy(false); }
  };

  const deleteProject = async (id: string) => {
    try {
      await api.delete(API.projects.delete(id));
      toast.push('Project deleted.', 'success');
      qc.invalidateQueries({ queryKey: ['projects'] });
      if (viewProject && (viewProject.project_id === id || viewProject.id === id)) {
        setViewProject(null);
      }
      setDeleteId(null);
    } catch (err) { toast.push(apiError(err), 'error'); }
  };

  return (
    <div className="mx-auto max-w-5xl px-4 py-8">
      <div className="flex items-center justify-between mb-6">
        <div>
          <h1 className="font-serif text-2xl font-semibold text-[#FFFFFF]">Research Projects</h1>
          <p className="text-xs text-[#7A7A7A]">Multi-tenant project containers isolating investigations, reference documents, and persistent memory.</p>
        </div>
        <Button variant="primary" size="sm" onClick={() => setIsModalOpen(true)}>
          <Plus className="h-4 w-4" /> New Project
        </Button>
      </div>

      {isLoading ? (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">{[0, 1].map((i) => <Skeleton key={i} className="h-36" />)}</div>
      ) : projects.length === 0 ? (
        <EmptyState icon={<FolderKanban className="h-6 w-6" />} title="No projects created yet" hint="Create a project to organize research sessions and reference documents." />
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {projects.map((p) => {
            const pId = p.project_id || p.id || '';
            const pSessions = sessions.filter((s) => s.project_id === pId);
            const pDocs = documents.filter((d) => d.project_id === pId);

            return (
              <div
                key={pId}
                className="group relative card-pioneer p-5 flex flex-col justify-between"
              >
                <div>
                  <div className="flex justify-between items-start mb-2">
                    <button
                      onClick={() => setViewProject(p)}
                      className="text-left font-serif text-lg font-semibold text-[#F5F5F5] hover:text-[#FFFFFF] transition-colors"
                    >
                      {p.name}
                    </button>
                    <StatusBadge status={p.status} />
                  </div>
                  <p className="text-xs text-[#B5B5B5] line-clamp-2 mb-4">{p.description || 'No description provided.'}</p>
                </div>

                <div>
                  <div className="flex items-center gap-3 text-xs text-[#7A7A7A] mb-3">
                    <span className="font-mono text-[#FFFFFF]">{p.research_domain || 'general'}</span>
                    <span>·</span>
                    <span>{pSessions.length} session{pSessions.length === 1 ? '' : 's'}</span>
                    <span>·</span>
                    <span>{pDocs.length} doc{pDocs.length === 1 ? '' : 's'}</span>
                  </div>

                  <div className="flex items-center justify-between text-xs border-t border-[#222222] pt-3">
                    <button
                      onClick={() => setViewProject(p)}
                      className="inline-flex items-center gap-1 text-[#FFFFFF] hover:underline"
                    >
                      <Eye className="h-3.5 w-3.5" /> View Container
                    </button>
                    <div className="flex items-center gap-3">
                      <button
                        onClick={() => setEditProject({ id: pId, name: p.name, description: p.description || '' })}
                        className="text-[#7A7A7A] hover:text-[#F5F5F5]"
                        title="Edit Project"
                      >
                        <Pencil className="h-3.5 w-3.5" />
                      </button>
                      <button
                        onClick={() => setDeleteId(pId)}
                        className="text-red-400 hover:text-red-300"
                        title="Delete Project"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* View Project Details Modal */}
      <Dialog open={!!viewProject} onClose={() => setViewProject(null)} title={viewProject?.name || 'Project Details'}>
        {viewProject && (() => {
          const pId = viewProject.project_id || viewProject.id || '';
          const pSessions = sessions.filter((s) => s.project_id === pId);
          const pDocs = documents.filter((d) => d.project_id === pId);

          return (
            <div className="max-h-[75vh] space-y-5 overflow-y-auto scroll-smooth pr-1">
              <div>
                <p className="text-xs font-mono text-[#FFFFFF] uppercase mb-1">{viewProject.research_domain || 'General'} Domain</p>
                <p className="text-sm text-[#B5B5B5]">{viewProject.description || 'No description provided.'}</p>
              </div>

              <div>
                <div className="flex items-center justify-between mb-2">
                  <h4 className="text-xs font-mono uppercase tracking-wider text-[#7A7A7A]">Associated Investigations ({pSessions.length})</h4>
                  <Button
                    size="sm"
                    variant="primary"
                    onClick={() => {
                      setViewProject(null);
                      navigate('/app/new');
                    }}
                  >
                    <Plus className="h-3.5 w-3.5" /> New Investigation
                  </Button>
                </div>
                {pSessions.length === 0 ? (
                  <p className="text-xs text-[#7A7A7A] italic bg-[#0E0E0E] p-3 rounded border border-[#222222]">
                    No research sessions linked to this project container yet.
                  </p>
                ) : (
                  <ul className="divide-y divide-[#222222] rounded-lg border border-[#222222] bg-[#0E0E0E]">
                    {pSessions.map((s) => (
                      <li key={s.id} className="p-2.5 hover:bg-[#161616] flex justify-between items-center text-xs">
                        <button
                          onClick={() => {
                            setViewProject(null);
                            navigate(`/app/research/${s.id}`);
                          }}
                          className="font-medium text-[#F5F5F5] hover:text-[#FFFFFF] truncate max-w-xs text-left"
                        >
                          {titleFromQuery(s.title || s.topic || s.query)}
                        </button>
                        <StatusBadge status={s.status} />
                      </li>
                    ))}
                  </ul>
                )}
              </div>

              <div>
                <h4 className="text-xs font-mono uppercase tracking-wider text-[#7A7A7A] mb-2">Associated Documents ({pDocs.length})</h4>
                {pDocs.length === 0 ? (
                  <p className="text-xs text-[#7A7A7A] italic bg-[#0E0E0E] p-3 rounded border border-[#222222]">
                    No reference documents uploaded to this container.
                  </p>
                ) : (
                  <ul className="divide-y divide-[#222222] rounded-lg border border-[#222222] bg-[#0E0E0E]">
                    {pDocs.map((d) => (
                      <li key={d.document_id || d.id} className="p-2.5 flex justify-between items-center text-xs text-[#B5B5B5]">
                        <span className="truncate max-w-xs flex items-center gap-1.5">
                          <FileText className="h-3.5 w-3.5 text-[#FFFFFF]" /> {d.original_filename}
                        </span>
                        <div className="flex items-center gap-2">
                          <span className="font-mono text-[11px]">{(d.size_bytes / 1024).toFixed(1)} KB</span>
                          <StatusBadge status={d.processing_status} />
                        </div>
                      </li>
                    ))}
                  </ul>
                )}
              </div>

              {/* Project Research Assistant Chatbot (with multi-turn follow-up context) */}
              <div className="rounded-xl border border-[#262624] bg-[#141413] p-4 space-y-3">
                <div className="flex items-center justify-between border-b border-[#262624] pb-2.5">
                  <div className="flex items-center gap-2">
                    <Bot className="h-4 w-4 text-[#D97706]" />
                    <h4 className="font-serif text-base font-medium text-[#F4F3EF]">Project Assistant</h4>
                  </div>
                  <div className="flex items-center gap-3">
                    <span className="text-[11px] text-[#9C9A94]">
                      Grounded in {pSessions.length} session{pSessions.length === 1 ? '' : 's'} &amp; {pDocs.length} doc{pDocs.length === 1 ? '' : 's'}
                    </span>
                    {projMessages.length > 0 && (
                      <button
                        type="button"
                        onClick={() => setProjMessages([])}
                        className="cursor-pointer text-[11px] text-[#9C9A94] hover:text-[#F4F3EF] transition-colors"
                      >
                        Reset
                      </button>
                    )}
                  </div>
                </div>

                <div className="max-h-72 min-h-[120px] space-y-3 overflow-y-auto scroll-smooth pr-1">
                  {projMessages.length === 0 ? (
                    <div className="py-5 text-center text-xs text-[#9C9A94]">
                      Ask a synthesis question across this project&apos;s research reports and uploaded documents, then follow up naturally.
                    </div>
                  ) : (
                    projMessages.map((msg) => (
                      <motion.div
                        key={msg.id}
                        initial={{ opacity: 0, y: 6 }}
                        animate={{ opacity: 1, y: 0 }}
                        transition={{ duration: 0.22 }}
                        className={cn(
                          'rounded-xl p-3 text-sm leading-relaxed',
                          msg.role === 'user'
                            ? 'ml-auto max-w-[85%] bg-[#262624] text-[#F4F3EF]'
                            : 'mr-auto w-full bg-[#1B1B1A] border border-[#262624] text-[#F4F3EF]'
                        )}
                      >
                        {msg.role === 'user' ? (
                          <p className="whitespace-pre-wrap text-[13.5px]">{msg.content}</p>
                        ) : (
                          <ChatGptResearchTurn
                            content={msg.content}
                            provenanceLabel={`Project Brief · ${pSessions.length} session${pSessions.length === 1 ? '' : 's'} & ${pDocs.length} doc${pDocs.length === 1 ? '' : 's'}`}
                            compact
                          />
                        )}
                      </motion.div>
                    ))
                  )}
                  {projChatBusy && (
                    <div className="flex items-center gap-2 text-xs text-[#9C9A94]">
                      <Loader2 className="h-3.5 w-3.5 animate-spin text-[#D97706]" />
                      <span>Synthesizing across project sessions &amp; documents…</span>
                    </div>
                  )}
                  <div ref={projChatEndRef} />
                </div>

                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    sendProjectQuestion();
                  }}
                  className="flex items-center gap-2 border-t border-[#262624] pt-2.5"
                >
                  <Input
                    value={projChatInput}
                    onChange={(e) => setProjChatInput(e.target.value)}
                    placeholder="Ask a question or follow-up about this project…"
                    disabled={projChatBusy}
                    className="flex-1 text-xs"
                  />
                  <Button
                    variant="primary"
                    size="sm"
                    type="submit"
                    loading={projChatBusy}
                    disabled={!projChatInput.trim() || projChatBusy}
                  >
                    <Send className="h-3.5 w-3.5" /> Ask
                  </Button>
                </form>
              </div>

              <div className="flex justify-end pt-2 border-t border-[#222222]">
                <Button onClick={() => setViewProject(null)}>Close</Button>
              </div>
            </div>
          );
        })()}
      </Dialog>

      {/* Create Project Modal */}
      <Dialog open={isModalOpen} onClose={() => setIsModalOpen(false)} title="Create Research Project">
        <form onSubmit={createProject} className="space-y-4">
          <div>
            <label className="text-xs text-[#7A7A7A] mb-1 block">Project Name</label>
            <Input required value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Climate Macroeconomics" />
          </div>
          <div>
            <label className="text-xs text-[#7A7A7A] mb-1 block">Description</label>
            <Textarea value={desc} onChange={(e) => setDesc(e.target.value)} placeholder="Objectives of this research container…" />
          </div>
          <div>
            <label className="text-xs text-[#7A7A7A] mb-1 block">Domain</label>
            <select value={domain} onChange={(e) => setDomain(e.target.value)} className="w-full rounded-lg border border-[#2B2B2B] bg-[#0E0E0E] p-2 text-sm text-[#F5F5F5]">
              <option value="general">General</option>
              <option value="scientific">Scientific</option>
              <option value="economics">Economics</option>
              <option value="technology">Technology</option>
            </select>
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <Button onClick={() => setIsModalOpen(false)}>Cancel</Button>
            <Button variant="primary" type="submit" loading={busy}>Create Container</Button>
          </div>
        </form>
      </Dialog>

      {/* Edit Project Modal */}
      <Dialog open={!!editProject} onClose={() => setEditProject(null)} title="Edit Project Details">
        {editProject && (
          <form onSubmit={updateProject} className="space-y-4">
            <div>
              <label className="text-xs text-[#7A7A7A] mb-1 block">Project Name</label>
              <Input required value={editProject.name} onChange={(e) => setEditProject({ ...editProject, name: e.target.value })} />
            </div>
            <div>
              <label className="text-xs text-[#7A7A7A] mb-1 block">Description</label>
              <Textarea value={editProject.description} onChange={(e) => setEditProject({ ...editProject, description: e.target.value })} />
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <Button onClick={() => setEditProject(null)}>Cancel</Button>
              <Button variant="primary" type="submit" loading={editBusy}>Save Changes</Button>
            </div>
          </form>
        )}
      </Dialog>

      {/* Delete Confirmation */}
      <ConfirmDialog
        open={!!deleteId}
        onClose={() => setDeleteId(null)}
        title="Delete Project Container"
        message="Are you sure you want to delete this project? Associated research sessions will remain accessible under History."
        onConfirm={() => { if (deleteId) deleteProject(deleteId); }}
      />
    </div>
  );
}

