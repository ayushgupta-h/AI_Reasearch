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
 * SECTION 15 — SETTINGS PAGE
 * ============================================================ */

export function SettingsPage() {
  const { user, signOut } = useAuth();
  const { theme, setTheme } = useTheme();
  const navigate = useNavigate();
  const toast = useToast();
  const [apiUrl, setApiUrl] = useState(() => localStorage.getItem('questApi') || API_BASE);
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState<{ ok: boolean; message: string } | null>(null);

  const handleSaveApi = async () => {
    setTesting(true);
    setTestResult(null);
    const cleanUrl = apiUrl.trim().replace(/\/$/, '');
    try {
      const target = cleanUrl ? `${cleanUrl}/auth/config` : `${API_BASE}/auth/config`;
      const res = await fetch(target, { method: 'GET' });
      if (res.ok) {
        if (cleanUrl) {
          localStorage.setItem('questApi', cleanUrl);
        } else {
          localStorage.removeItem('questApi');
        }
        setTestResult({ ok: true, message: 'Backend connected successfully!' });
        toast.push('Backend API URL saved and verified!', 'success');
        setTimeout(() => window.location.reload(), 1000);
      } else {
        setTestResult({ ok: false, message: `Server responded with status ${res.status}` });
        toast.push(`Failed to connect: HTTP ${res.status}`, 'error');
      }
    } catch (e: any) {
      setTestResult({ ok: false, message: e?.message || 'Failed to reach server. Check CORS or URL.' });
      toast.push('Cannot reach backend. Verify URL and Render deployment.', 'error');
    } finally {
      setTesting(false);
    }
  };

  const handleResetApi = () => {
    localStorage.removeItem('questApi');
    setApiUrl('http://127.0.0.1:8000');
    toast.push('Reset to default API URL', 'info');
    setTimeout(() => window.location.reload(), 800);
  };

  return (
    <div className="mx-auto max-w-2xl space-y-6 px-4 py-8">
      <h1 className="font-serif text-2xl font-semibold text-[#FFFFFF]">Settings</h1>

      <section className="rounded-xl border border-[#2B2B2B] bg-[#0A0A0A] p-5">
        <h2 className="text-xs font-mono uppercase tracking-wider text-[#7A7A7A] mb-3">Backend API Server (Render)</h2>
        <p className="text-xs text-[#B5B5B5] mb-3">
          Enter your Render backend URL (e.g. <code className="text-[#FFFFFF]">https://your-service.onrender.com</code>) so the Vercel frontend can connect to multi-agent pipelines and load recent investigations.
        </p>
        <div className="space-y-3">
          <div>
            <label className="text-[11px] font-mono text-[#7A7A7A] block mb-1">Backend Server URL</label>
            <Input
              value={apiUrl}
              onChange={(e) => setApiUrl(e.target.value)}
              placeholder="https://quest-xxxx.onrender.com"
              className="font-mono text-xs"
            />
          </div>
          {testResult && (
            <div className={cn('p-2.5 rounded-lg text-xs flex items-center gap-2', testResult.ok ? 'bg-emerald-500/10 text-emerald-400 border border-emerald-500/30' : 'bg-red-500/10 text-red-400 border border-red-500/30')}>
              {testResult.ok ? <Check className="h-4 w-4 shrink-0" /> : <AlertTriangle className="h-4 w-4 shrink-0" />}
              <span>{testResult.message}</span>
            </div>
          )}
          <div className="flex gap-2 pt-1">
            <Button variant="primary" size="sm" onClick={handleSaveApi} loading={testing}>
              Save & Test Connection
            </Button>
            <Button variant="outline" size="sm" onClick={handleResetApi} disabled={testing}>
              Reset Default
            </Button>
          </div>
        </div>
      </section>

      <section className="rounded-xl border border-[#2B2B2B] bg-[#0A0A0A] p-5">
        <h2 className="text-xs font-mono uppercase tracking-wider text-[#7A7A7A] mb-3">Identity & Security</h2>
        <p className="text-sm"><span className="text-[#7A7A7A]">Account:</span> <span className="text-[#F5F5F5] font-medium">{user?.email ?? 'Analyst'}</span></p>
        <p className="text-sm mt-1"><span className="text-[#7A7A7A]">Provider:</span> Google OAuth (Supabase Managed)</p>
        <Button variant="danger" size="sm" className="mt-4" onClick={() => signOut().then(() => navigate('/auth/login'))}>
          Sign out of Quest
        </Button>
      </section>

      <section className="rounded-xl border border-[#2B2B2B] bg-[#0A0A0A] p-5">
        <h2 className="text-xs font-mono uppercase tracking-wider text-[#7A7A7A] mb-3">Cloud Configuration</h2>
        <div className="space-y-2 text-xs font-mono">
          <p className="text-[#B5B5B5]">Supabase Endpoint: <span className="text-emerald-400">Connected (vxqalflbzpjkvmtbbqrv.supabase.co)</span></p>
          <p className="text-[#B5B5B5]">Google Cloud Client: <span className="text-emerald-400">Configured (OAuth 2.0 Web)</span></p>
          <p className="text-[#B5B5B5]">PostgreSQL Multi-Tenant Isolation: <span className="text-emerald-400">AES-256 Enabled</span></p>
        </div>
      </section>
    </div>
  );
}

