import React, { lazy, Suspense, useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { motion } from 'framer-motion';
import { Link, Navigate, NavLink, Outlet, Route, Routes, useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertTriangle, Brain, Check, FileDown, FileText, Files, FolderKanban, GitCompare, History,
  Loader2, LogOut, Menu, MessageSquare, PanelLeftClose, PanelLeftOpen, Pencil, Plus, RefreshCw, Search,
  Settings, Trash2, X,
} from 'lucide-react';

import { ReportViewer } from '../components/ReportViewer';
import { AppErrorBoundary } from '../components/AppErrorBoundary';
import { RouteFallback } from '../components/RouteFallback';
import { api, apiError, downloadExport } from '../api/client';
import { API, API_BASE } from '../api/endpoints';
import type { ClaimRecord, ResearchSession, SourceRef } from '../api/types';
import { supabaseConfigured } from '../lib/supabase';
import { cn, fmtDate, fmtDuration, titleFromQuery } from '../lib/utils';
import { useAuth } from '../providers/Auth';
import { useToast } from '../providers/ui';

export * from './shared';
import {
  asList, normalizeSession, RESEARCH_MODES, COMPLETED_DEFAULT_STAGES,
  useSessions, useSession, useSessionMutations, useSources, useClaims, useReport, useProjects,
  useResearchStream, deriveStages, findApprovalRequest,
  Button, Input, Textarea, Badge, StatusBadge, Skeleton, Spinner, FullPageSpinner,
  EmptyState, Tabs, Dialog, ConfirmDialog, MessageContent, ChatGptResearchTurn, ResearchComposer,
  ProgressTimeline, ApprovalCard, SourcePanel, CompletionCard,
  type StreamStatus, type ResearchDepthMode, type StageItem, type ButtonProps
} from './shared';

const LandingPage = lazy(() => import('./LandingPage').then((m) => ({ default: m.LandingPage })));
const ProjectsPage = lazy(() => import('./ProjectsPage').then((m) => ({ default: m.ProjectsPage })));
const DocumentsPage = lazy(() => import('./DocumentsPage').then((m) => ({ default: m.DocumentsPage })));
const ContradictionsPage = lazy(() => import('./ContradictionsPage').then((m) => ({ default: m.ContradictionsPage })));
const SettingsPage = lazy(() => import('./SettingsPage').then((m) => ({ default: m.SettingsPage })));

/* ============================================================
 * SECTION 4 — APP SHELL (SIDEBAR)
 * ============================================================ */

const NAV = [
  { to: '/app/projects', label: 'Projects', icon: FolderKanban },
  { to: '/app/documents', label: 'Documents', icon: Files },
  { to: '/app/contradictions', label: 'Report Comparison', icon: GitCompare },
  { to: '/app/history', label: 'History', icon: History },
];

export function AppShell() {
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem('rai-sidebar') === '1');
  const [sidebarWidth, setSidebarWidth] = useState(() => {
    const saved = Number(localStorage.getItem('rai-sidebar-width'));
    return Number.isFinite(saved) && saved >= 210 && saved <= 380 ? saved : 272;
  });
  const [dragging, setDragging] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const navigate = useNavigate();
  const location = useLocation();
  useEffect(() => { localStorage.setItem('rai-sidebar', collapsed ? '1' : '0'); }, [collapsed]);
  useEffect(() => { localStorage.setItem('rai-sidebar-width', String(sidebarWidth)); }, [sidebarWidth]);
  useEffect(() => { window.scrollTo(0, 0); }, [location.pathname]);

  const startResize = (e: React.MouseEvent<HTMLDivElement>) => {
    e.preventDefault();
    setDragging(true);
    const prevSelect = document.body.style.userSelect;
    const prevCursor = document.body.style.cursor;
    document.body.style.userSelect = 'none';
    document.body.style.cursor = 'col-resize';

    const onMove = (ev: MouseEvent) => {
      // clientX is absolute — sidebar starts at x=0 so clientX == sidebar width
      if (ev.clientX < 100) {
        setCollapsed(true);
      } else {
        setCollapsed(false);
        // Clamp between 210 and 420px
        setSidebarWidth(Math.min(420, Math.max(210, ev.clientX)));
      }
    };

    const onUp = () => {
      setDragging(false);
      document.body.style.userSelect = prevSelect;
      document.body.style.cursor = prevCursor;
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('mouseup', onUp);
    };

    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', onUp);
  };

  const isVercelLocalhost = typeof window !== 'undefined' &&
    window.location.hostname.includes('vercel.app') &&
    (API_BASE.includes('localhost') || API_BASE.includes('127.0.0.1'));

  return (
    <div className="fixed inset-0 flex h-[100dvh] w-full overflow-hidden bg-[#0F0F0E] text-[#F4F3EF]">
      <aside className="relative hidden shrink-0 md:flex">
        <Sidebar
          collapsed={collapsed}
          width={sidebarWidth}
          isDragging={dragging}
          onToggle={() => setCollapsed((v) => !v)}
        />
        <div
          role="separator"
          aria-orientation="vertical"
          aria-label="Resize sidebar"
          title="Drag to resize or collapse sidebar"
          onMouseDown={startResize}
          onDoubleClick={() => setCollapsed((v) => !v)}
          className={cn(
            'absolute top-0 right-0 z-20 h-full w-3 cursor-col-resize group',
            'transition-colors duration-150'
          )}
        >
          <div className={cn(
            'absolute top-0 right-0 h-full w-[3px] transition-colors duration-150',
            'group-hover:bg-white/35',
            dragging && 'bg-white/50'
          )} />
        </div>
      </aside>
      {mobileOpen && (
        <div className="fixed inset-0 z-40 md:hidden">
          <div className="pioneer-backdrop absolute inset-0 bg-black/65 backdrop-blur-sm" onClick={() => setMobileOpen(false)} />
          <div className="pioneer-drawer absolute inset-y-0 left-0 shadow-2xl"><Sidebar onNavigate={() => setMobileOpen(false)} /></div>
        </div>
      )}
      <div className="flex min-w-0 flex-1 flex-col">
        {isVercelLocalhost && (
          <div className="flex items-center justify-between gap-3 border-b border-amber-500/40 bg-amber-500/10 px-4 py-2 text-xs text-amber-200">
            <span className="flex items-center gap-2 truncate">
              <AlertTriangle className="h-4 w-4 shrink-0 text-amber-400" />
              <span>Backend not connected: Running on Vercel but API points to localhost. Set your Render URL in Settings.</span>
            </span>
            <Button size="sm" variant="outline" className="h-6 text-[11px] shrink-0 border-amber-500/40 text-amber-200 hover:bg-amber-500/20" onClick={() => navigate('/app/settings')}>
              Configure Render URL
            </Button>
          </div>
        )}
        <div className="flex h-12 items-center gap-3 border-b border-[#1F1F1F]/80 px-3 md:hidden">
          <button onClick={() => setMobileOpen(true)} className="cursor-pointer rounded-md p-2 text-[#B5B5B5] transition-colors hover:bg-[#141414] hover:text-[#F5F5F5]"><Menu className="h-5 w-5" /></button>
          <span className="font-serif text-sm font-semibold tracking-wide text-[#FFFFFF]">Quest</span>
        </div>
        <main className="min-h-0 flex-1 overflow-y-auto overflow-x-hidden pioneer-enter" key={location.pathname}><AppErrorBoundary>
          <Suspense fallback={<RouteFallback />}>
            <Outlet />
          </Suspense>
        </AppErrorBoundary></main>
      </div>
    </div>
  );
}

function Sidebar({ collapsed, width = 272, isDragging = false, onToggle, onNavigate }: {
  collapsed?: boolean;
  width?: number;
  isDragging?: boolean;
  onToggle?: () => void;
  onNavigate?: () => void;
}) {
  const { user, signOut } = useAuth();
  const toast = useToast();
  const navigate = useNavigate();
  const location = useLocation();
  const activeId = /^\/app\/research\/([^/]+)/.exec(location.pathname)?.[1] ?? null;
  const { data: sessions = [], isLoading } = useSessions();
  const { rename, remove } = useSessionMutations();
  const [q, setQ] = useState('');
  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [renameValue, setRenameValue] = useState('');
  const [deleteId, setDeleteId] = useState<string | null>(null);

  const isUntitled = (s: ResearchSession) => {
    const t = (s.title || s.topic || s.query || '').trim().toLowerCase();
    return !t || t === 'untitled' || t === 'untitled research' || t === 'unknown';
  };

  const filtered = sessions
    .filter((s) => !isUntitled(s))
    .filter((s) => !q || (s.title ?? s.topic ?? s.query ?? '').toLowerCase().includes(q.toLowerCase()))
    .slice(0, 25);

  const openSession = (id: string) => { navigate(`/app/research/${id}`); onNavigate?.(); };

  return (
    <div
      style={onToggle ? { width: collapsed ? 60 : width } : undefined}
      className={cn(
        'flex h-full flex-col overflow-hidden border-r border-[#262624] bg-[#141413]',
        !onToggle && 'w-72',
        !isDragging && 'transition-[width] duration-300 ease-[cubic-bezier(0.22,1,0.36,1)]'
      )}
    >
      <div className={cn('flex items-center border-b border-[#262624] px-3', collapsed ? 'flex-col justify-center gap-2 py-3' : 'h-14 justify-between gap-2')}>
        <Link to="/" className="flex items-center gap-2.5">
          <div className="grid h-7 w-7 shrink-0 place-items-center rounded-sm bg-[#F4F3EF] font-serif text-sm font-bold text-[#0F0F0E]">Q</div>
          {!collapsed && <span className="truncate font-sans text-xs font-semibold uppercase tracking-[0.2em] text-[#F4F3EF]">Quest</span>}
        </Link>
        {onToggle && (
          <button
            type="button"
            onClick={onToggle}
            aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            className="hidden cursor-pointer rounded-md p-1.5 text-neutral-400 transition-colors duration-200 hover:bg-white/[0.08] hover:text-white md:block"
          >
            {collapsed ? <PanelLeftOpen className="h-4 w-4" /> : <PanelLeftClose className="h-4 w-4" />}
          </button>
        )}
      </div>

      <div className="p-3">
        <Button variant="primary" className={cn('w-full', collapsed && 'px-0')} onClick={() => { navigate('/app/new'); onNavigate?.(); }}>
          <Plus className="h-4 w-4" />{!collapsed && 'New Research'}
        </Button>
      </div>

      {!collapsed && (
        <div className="relative px-3 pb-2">
          <Search className="pointer-events-none absolute left-5 top-2.5 h-4 w-4 text-neutral-500" />
          <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search investigations…" className="py-1.5 pl-8 text-[13px]" />
        </div>
      )}

      <div className="min-h-0 flex-1 overflow-y-auto px-2 space-y-4">
        {!collapsed && <p className="px-2 pt-2 font-display text-[10px] font-semibold uppercase tracking-[0.26em] text-neutral-500">Workspace</p>}
        <nav className="space-y-0.5" aria-label="Workspace">
          {NAV.map(({ to, label, icon: Icon }) => (
            <NavLink key={to} to={to} onClick={onNavigate} title={collapsed ? label : undefined}
              className={({ isActive }) => cn(
                'nav-link-pioneer flex cursor-pointer items-center gap-2.5 rounded-md border border-transparent px-2.5 py-2 text-[13px] text-neutral-400 hover:bg-white/[0.05] hover:text-white',
                isActive && 'bg-white/[0.08] border-white/20 text-white font-medium',
                collapsed && 'justify-center px-0'
              )}>
              <Icon className="h-4 w-4 shrink-0 text-white/85" />{!collapsed && label}
            </NavLink>
          ))}
        </nav>

        {!collapsed && (
          <div>
            <p className="px-2 pb-1 font-display text-[10px] font-semibold uppercase tracking-[0.26em] text-neutral-500">Recent</p>
            {(API_BASE.includes('127.0.0.1') || API_BASE.includes('localhost')) && typeof window !== 'undefined' && window.location.hostname.includes('vercel.app') ? (
              <div className="px-2 py-3 text-center">
                <p className="text-[11px] text-amber-300">Backend not connected</p>
                <button onClick={() => navigate('/app/settings')} className="mt-1 cursor-pointer text-[11px] text-[#FFFFFF] underline hover:text-[#FFFFFF]">
                  Configure Render URL
                </button>
              </div>
            ) : isLoading ? (
              <div className="flex justify-center py-4"><Spinner /></div>
            ) : filtered.length === 0 ? (
              <p className="px-3 py-2 text-[12px] text-[#7A7A7A]">{q ? 'No matches' : 'No research sessions'}</p>
            ) : (
              <ul className="space-y-0.5">
                {filtered.map((s) => (
                  <li key={s.id} className="group relative">
                    <button onClick={() => openSession(s.id)}
                      className={cn(
                        'w-full cursor-pointer truncate rounded-md px-2.5 py-1.5 pr-7 text-left text-[12.5px] text-[#7A7A7A] transition-colors duration-200 hover:bg-[#141414] hover:text-[#F5F5F5]',
                        activeId === s.id && 'bg-[#181818] border-l-2 border-[#FFFFFF] text-[#FFFFFF] font-medium pl-3'
                      )}>
                      {titleFromQuery(s.title || s.topic || s.query)}
                    </button>
                    <span className="absolute right-1 top-1 flex items-center opacity-0 transition-opacity duration-200 group-hover:opacity-100 focus-within:opacity-100">
                      <button onClick={() => setDeleteId(s.id)} aria-label="Delete session" className="cursor-pointer rounded p-1 text-[#7A7A7A] transition-colors hover:text-red-400"><Trash2 className="h-3 w-3" /></button>
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </div>

      <div className="border-t border-[#1F1F1F]/80 p-3">
        <div className="flex items-center gap-2.5">
          <div className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-[#1B1B1B] border border-[#FFFFFF]/18 text-xs font-bold text-[#FFFFFF]">
            {(user?.email?.[0] ?? 'Q').toUpperCase()}
          </div>
          {!collapsed && (
            <div className="min-w-0 flex-1">
              <p className="truncate text-[12px] font-medium text-[#F5F5F5]">{user?.email ?? 'Signed in'}</p>
              <button onClick={() => signOut().then(() => navigate('/auth/login'))} className="cursor-pointer text-[11px] text-[#7A7A7A] transition-colors hover:text-red-400">
                Sign out
              </button>
            </div>
          )}
          <NavLink
            to="/app/settings"
            onClick={onNavigate}
            title="Settings"
            className={({ isActive }) => cn(
              'shrink-0 cursor-pointer rounded-lg p-2 text-[#7A7A7A] transition-colors duration-200 hover:bg-[#141414] hover:text-[#FFFFFF]',
              isActive && 'bg-[#181818] text-[#FFFFFF]',
              collapsed && 'mx-auto'
            )}
          >
            <Settings className="h-4 w-4" />
          </NavLink>
        </div>
      </div>

      <ConfirmDialog open={!!deleteId} onClose={() => setDeleteId(null)} busy={remove.isPending}
        title="Delete research session" message="This permanently deletes the session, claims, and generated reports."
        onConfirm={() => { if (deleteId) remove.mutate(deleteId, { onSuccess: () => { setDeleteId(null); toast.push('Session deleted', 'success'); navigate('/app/new'); } }); }} />
    </div>
  );
}

/* ============================================================
 * SECTION 5 — AUTH PAGES
 * ============================================================ */

function AuthShell({ title, children, footer }: { title: string; children: ReactNode; footer?: ReactNode }) {
  return (
    <div className="relative grid min-h-[100dvh] place-items-center overflow-hidden bg-[#000000] px-4 text-[#F5F5F5]">
      <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(ellipse_at_top,rgba(255,255,255,0.07),transparent_65%)]" />
      <div className="relative w-full max-w-sm pioneer-enter">
        <div className="mb-6 flex items-center justify-center gap-2.5">
          <div className="grid h-9 w-9 place-items-center rounded-lg bg-gradient-to-b from-[#FFFFFF] to-[#D4D4D4] font-serif text-lg font-bold text-[#000000] shadow-[inset_0_1px_0_rgba(255,255,255,0.4)]">Q</div>
          <span className="font-serif text-lg font-semibold tracking-wide text-[#FFFFFF]">Quest</span>
        </div>
        <div className="rounded-2xl border border-[#FFFFFF]/16 bg-[#0C0C0C]/90 backdrop-blur-xl p-6 shadow-[inset_0_1px_0_rgba(255,255,255,0.04),0_24px_60px_-16px_rgba(0,0,0,0.75)]">
          <h1 className="mb-5 text-center text-lg font-serif font-semibold text-[#FFFFFF]">{title}</h1>
          {children}
        </div>
        {footer && <p className="mt-4 text-center text-[13px] text-[#7A7A7A]">{footer}</p>}
      </div>
    </div>
  );
}

export function LoginPage() {
  const { user, authError, clearAuthError, signIn, signInWithGoogle } = useAuth();
  const toast = useToast();
  const navigate = useNavigate();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (user) return <Navigate to="/app/new" replace />;

  const visibleError = error || authError;

  const submit = async (e: FormEvent) => {
    e.preventDefault(); setError(null); clearAuthError(); setBusy(true);
    const { error: signInErr } = await signIn(email.trim(), password);
    setBusy(false);
    if (signInErr) setError(signInErr.message);
    else navigate('/app/new', { replace: true });
  };

  return (
    <AuthShell title="Sign in to Quest" footer={<>New researcher? <Link className="text-[#FFFFFF] hover:underline" to="/auth/signup">Create an account</Link></>}>
      <form onSubmit={submit} className="space-y-3">
        <Input type="email" required placeholder="Email" value={email} onChange={(e) => setEmail(e.target.value)} />
        <Input type="password" required placeholder="Password" value={password} onChange={(e) => setPassword(e.target.value)} />
        {visibleError && <p className="text-[13px] text-red-400">{visibleError}</p>}
        <Button variant="primary" className="w-full" loading={busy} type="submit">Sign in with Email</Button>
      </form>
      <div className="relative my-4 text-center">
        <span className="bg-[#0A0A0A] px-2 text-xs text-[#7A7A7A]">OR</span>
      </div>
      <Button className="w-full" onClick={() => { clearAuthError(); signInWithGoogle().then(({ error: oauthErr }) => oauthErr && toast.push(oauthErr.message, 'error')); }}>
        Continue with Google
      </Button>
      <p className="mt-3 text-center text-xs"><Link className="text-[#7A7A7A] hover:underline" to="/auth/forgot-password">Forgot password?</Link></p>
    </AuthShell>
  );
}

export function SignUpPage() {
  const { user, signUp, signInWithGoogle } = useAuth();
  const toast = useToast();
  const navigate = useNavigate();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [confirmSent, setConfirmSent] = useState(false);

  if (user) return <Navigate to="/app/new" replace />;

  const submit = async (e: FormEvent) => {
    e.preventDefault(); setError(null);
    if (password !== confirm) { setError('Passwords do not match.'); return; }
    setBusy(true);
    const { error: signUpErr, needsEmailConfirmation } = await signUp(email.trim(), password);
    setBusy(false);
    if (signUpErr) {
      setError(signUpErr.message);
    } else if (needsEmailConfirmation) {
      setConfirmSent(true);
    } else {
      navigate('/app/new', { replace: true });
    }
  };

  return (
    <AuthShell title="Create Quest Account" footer={<>Already registered? <Link className="text-[#FFFFFF] hover:underline" to="/auth/login">Sign in</Link></>}>
      {confirmSent ? (
        <div className="space-y-3 text-center">
          <p className="text-sm text-emerald-400">Account created! Please check your email and click the confirmation link to activate your workspace.</p>
          <Link className="inline-block text-xs text-[#FFFFFF] hover:underline" to="/auth/login">Return to Sign in</Link>
        </div>
      ) : (
        <>
          <form onSubmit={submit} className="space-y-3">
            <Input type="email" required placeholder="Work Email" value={email} onChange={(e) => setEmail(e.target.value)} />
            <Input type="password" required placeholder="Password (min 8 chars)" value={password} onChange={(e) => setPassword(e.target.value)} minLength={8} />
            <Input type="password" required placeholder="Confirm Password" value={confirm} onChange={(e) => setConfirm(e.target.value)} />
            {error && <p className="text-[13px] text-red-400">{error}</p>}
            <Button variant="primary" className="w-full" loading={busy} type="submit">Create Account</Button>
          </form>
          <Button className="mt-3 w-full" onClick={() => signInWithGoogle().then(({ error: oauthErr }) => oauthErr && toast.push(oauthErr.message, 'error'))}>Sign up with Google</Button>
        </>
      )}
    </AuthShell>
  );
}

export function ForgotPasswordPage() {
  const { resetPassword } = useAuth();
  const [email, setEmail] = useState('');
  const [sent, setSent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  return (
    <AuthShell title="Reset Password" footer={<Link className="text-[#FFFFFF] hover:underline" to="/auth/login">Back to Sign in</Link>}>
      {sent ? <p className="text-center text-sm text-emerald-400">Password reset instructions sent to your email.</p> : (
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            setError(null);
            setBusy(true);
            const { error: resetErr } = await resetPassword(email.trim());
            setBusy(false);
            if (resetErr) setError(resetErr.message);
            else setSent(true);
          }}
          className="space-y-3"
        >
          <Input type="email" required placeholder="Email" value={email} onChange={(e) => setEmail(e.target.value)} />
          {error && <p className="text-[13px] text-red-400">{error}</p>}
          <Button variant="primary" className="w-full" loading={busy} type="submit">Send Reset Link</Button>
        </form>
      )}
    </AuthShell>
  );
}

export function ResetPasswordPage() {
  const { updatePassword } = useAuth();
  const navigate = useNavigate();
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [updated, setUpdated] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    if (password !== confirm) {
      setError('Passwords do not match.');
      return;
    }
    setBusy(true);
    const { error: updateErr } = await updatePassword(password);
    setBusy(false);
    if (updateErr) {
      setError(updateErr.message);
    } else {
      setUpdated(true);
      setTimeout(() => navigate('/app/new', { replace: true }), 1200);
    }
  };

  return (
    <AuthShell title="Set New Password" footer={<Link className="text-[#FFFFFF] hover:underline" to="/auth/login">Back to Sign in</Link>}>
      {updated ? (
        <p className="text-center text-sm text-emerald-400">Password updated. Redirecting to workspace…</p>
      ) : (
        <form onSubmit={submit} className="space-y-3">
          <Input type="password" required minLength={8} placeholder="New Password (min 8 chars)" value={password} onChange={(e) => setPassword(e.target.value)} />
          <Input type="password" required minLength={8} placeholder="Confirm New Password" value={confirm} onChange={(e) => setConfirm(e.target.value)} />
          {error && <p className="text-[13px] text-red-400">{error}</p>}
          <Button variant="primary" className="w-full" loading={busy} type="submit">Update Password</Button>
        </form>
      )}
    </AuthShell>
  );
}

/* ============================================================
 * SECTION 6 — WORKSPACE & SESSIONS
 * ============================================================ */

const ACTIVE_STATUSES = new Set(['pending', 'queued', 'planning', 'running', 'in_progress', 'processing', 'awaiting_approval']);
interface Msg { id: string; role: 'user' | 'assistant'; content: string }

export function WorkspacePage() {
  const { sessionId } = useParams();
  return sessionId ? <SessionView key={sessionId} sessionId={sessionId} /> : <NewResearch />;
}

function NewResearch() {
  const navigate = useNavigate();
  const toast = useToast();
  return (
    <div className="relative h-full w-full overflow-y-auto scroll-smooth bg-[#0F0F0E]">
      <div className="mx-auto flex min-h-full w-full max-w-[760px] flex-col items-center justify-center px-4 py-12 text-center">
        <motion.h1
          initial={{ opacity: 0, y: 12 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.42, ease: [0.22, 1, 0.36, 1] }}
          className="mb-7 font-sans text-[28px] font-medium tracking-[-0.02em] text-[#F4F3EF] sm:text-[34px]"
        >
          What would you like to research?
        </motion.h1>

        <motion.div
          initial={{ opacity: 0, y: 14 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.46, delay: 0.08, ease: [0.22, 1, 0.36, 1] }}
          className="w-full"
        >
          <ResearchComposer
            onSubmit={async ({ query, document_id, project_id, research_mode }) => {
              try {
                const sid = Array.from(crypto.getRandomValues(new Uint8Array(16)))
                  .map((b) => b.toString(16).padStart(2, '0'))
                  .join('');
                sessionStorage.setItem(
                  `pending_research_${sid}`,
                  JSON.stringify({ query, document_id, project_id, research_mode })
                );
                navigate(`/app/research/${sid}`);
              } catch (e) {
                toast.push(apiError(e), 'error');
                throw e;
              }
            }}
          />
        </motion.div>

        <motion.p
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          transition={{ duration: 0.45, delay: 0.16, ease: [0.22, 1, 0.36, 1] }}
          className="mt-4 text-xs text-[#7E7C77]"
        >
          Enter to send · Shift+Enter for new line · Attach PDF, DOCX, CSV, or Markdown
        </motion.p>
      </div>
    </div>
  );
}

function SessionView({ sessionId }: { sessionId: string }) {
  const { data: session, isLoading, isError } = useSession(sessionId);
  const { data: report, isLoading: reportLoading } = useReport(sessionId, session?.saved_report_path);
  const { data: sessionSources = [] } = useSources(sessionId);
  const qc = useQueryClient();
  const toast = useToast();
  const navigate = useNavigate();
  const scrollRef = useRef<HTMLDivElement>(null);

  const [pendingMeta, setPendingMeta] = useState<{ query: string; document_id?: string; project_id?: string; research_mode?: ResearchDepthMode } | null>(() => {
    try {
      const raw = sessionStorage.getItem(`pending_research_${sessionId}`);
      return raw ? JSON.parse(raw) : null;
    } catch (_) {
      return null;
    }
  });

  // Consume pending launch payload once mounted so page refreshes don't spawn duplicate runs.
  useEffect(() => {
    try {
      sessionStorage.removeItem(`pending_research_${sessionId}`);
    } catch (_) { }
  }, [sessionId]);

  const pendingQuery = pendingMeta?.query ?? null;
  const isActive = Boolean(pendingQuery) || (!!session && ACTIVE_STATUSES.has(String(session.status).toLowerCase()));
  const { events, status, error: streamError, restart } = useResearchStream(sessionId, isActive, pendingQuery, pendingMeta);
  const [followUps, setFollowUps] = useState<Msg[]>(() => {
    try {
      const raw = sessionStorage.getItem(`quest_followups_${sessionId}`);
      return raw ? JSON.parse(raw) : [];
    } catch (_) {
      return [];
    }
  });
  useEffect(() => {
    try {
      sessionStorage.setItem(`quest_followups_${sessionId}`, JSON.stringify(followUps.slice(-40)));
    } catch (_) { }
  }, [followUps, sessionId]);
  const [chatBusy, setChatBusy] = useState(false);
  const [railTab, setRailTab] = useState<'sources' | 'evidence'>('sources');
  const [focusSource, setFocusSource] = useState<number | null>(null);

  const startedAtRef = useRef(Date.now());
  useEffect(() => { startedAtRef.current = Date.now(); }, [sessionId]);

  const completeEvt = useMemo(
    () =>
      events.slice().reverse().find((e) => {
        const inner =
          e.data?.data && typeof e.data.data === 'object'
            ? (e.data.data as Record<string, unknown>)
            : undefined;
        return (
          e.event === 'complete' ||
          e.data?.stage === 'complete' ||
          e.data?.type === 'complete' ||
          inner?.stage === 'complete' ||
          inner?.type === 'complete'
        );
      }),
    [events]
  );

  const completePayload = useMemo<Record<string, any> | undefined>(() => {
    if (!completeEvt?.data) return undefined;
    const raw = completeEvt.data as Record<string, any>;
    return raw?.data && typeof raw.data === 'object' ? (raw.data as Record<string, any>) : raw;
  }, [completeEvt]);

  const done =
    status === 'done' ||
    Boolean(completeEvt) ||
    (!!session && (String(session.status).toLowerCase() === 'completed' || Boolean(session.report_content)));

  useEffect(() => {
    if (pendingQuery) {
      qc.invalidateQueries({ queryKey: ['sessions'] });
    }
  }, [pendingQuery, qc]);

  useEffect(() => {
    if (!done) return;
    try {
      sessionStorage.removeItem(`pending_research_${sessionId}`);
    } catch (_) { }
    if (pendingMeta) setPendingMeta(null);
    qc.invalidateQueries({ queryKey: ['session', sessionId] });
    qc.invalidateQueries({ queryKey: ['sessions'] });
    qc.invalidateQueries({ queryKey: ['report', sessionId] });
    qc.invalidateQueries({ queryKey: ['sources', sessionId] });
    qc.invalidateQueries({ queryKey: ['claims', sessionId] });
  }, [done, sessionId, qc]);

  // Fallback poll while active in case the SSE stream drops mid-run or a frame is missed.
  useEffect(() => {
    if (!isActive || done) return;
    const timer = window.setInterval(() => {
      qc.invalidateQueries({ queryKey: ['session', sessionId] });
    }, 15_000);
    return () => window.clearInterval(timer);
  }, [isActive, done, sessionId, qc]);

  // Extract live report, sources and claims directly from the SSE event stream or session
  const liveReportContent = useMemo<string>(() => {
    if (report?.content) return report.content;
    return String(completePayload?.report || completePayload?.final_report || session?.report_content || '');
  }, [report?.content, completePayload, session?.report_content]);

  const liveSources = useMemo<SourceRef[] | undefined>(() => {
    const raw = completePayload?.sources;
    if (Array.isArray(raw)) {
      return raw.map((s: any, i: number) => ({
        id: s.source_id || `src-${i + 1}`,
        source_id: s.source_id || `src-${i + 1}`,
        title: s.title || s.url || `Source ${i + 1}`,
        url: s.url,
        publisher: s.source_name || s.publisher || 'Web',
        source_type: s.source_type || 'web',
        citation_status: s.citation_status || 'verified',
      }));
    }
    return undefined;
  }, [completePayload]);

  const liveClaims = useMemo<ClaimRecord[] | undefined>(() => {
    const raw = completePayload?.claims;
    if (Array.isArray(raw)) {
      return raw.map((c: any, i: number) => ({
        id: c.claim_id || `claim-${i + 1}`,
        claim_id: c.claim_id || `claim-${i + 1}`,
        text: c.text || c.conclusion || c.claim_text || `Claim ${i + 1}`,
        verification_status: c.status || c.verification_status || 'supported',
        status: c.status || c.verification_status || 'supported',
        confidence: c.confidence != null ? c.confidence : 0.9,
        claim_type: c.claim_type || 'factual',
        supporting_evidence: c.supporting_evidence || [],
        contradicting_evidence: c.contradicting_evidence || [],
      }));
    }
    return undefined;
  }, [completePayload]);

  const activeSources = useMemo<SourceRef[]>(
    () => (sessionSources.length > 0 ? sessionSources : (liveSources ?? session?.sources ?? [])),
    [sessionSources, liveSources, session?.sources]
  );

  // Poll for report content after completion — the exporter may write the
  // report file slightly after the session status flips to 'done', so keep
  // refetching until the report content is available (max ~60 seconds).
  useEffect(() => {
    if (!done || report) return;
    let attempts = 0;
    const timer = setInterval(() => {
      qc.invalidateQueries({ queryKey: ['report', sessionId] });
      attempts += 1;
      if (attempts >= 30) clearInterval(timer);
    }, 2000);
    return () => clearInterval(timer);
  }, [done, report, sessionId, qc]);

  const stages = useMemo(() => deriveStages(events, done), [events, done]);
  const approval = useMemo(() => findApprovalRequest(events), [events]);

  const displayTitle = session?.title ?? session?.query ?? session?.topic ?? pendingQuery ?? 'Research Investigation';
  const displayStatus = done ? 'completed' : (status === 'streaming' || status === 'connecting' ? 'in_progress' : session?.status ?? 'running');

  const initialQuery = session?.query || session?.topic || pendingQuery;

  const sendFollowUp = async ({ query }: { query: string }) => {
    const historyPayload = followUps.slice(-10).map((m) => ({
      role: m.role,
      content: m.content,
    }));
    setFollowUps((f) => [...f, { id: `u${Date.now()}`, role: 'user', content: query }]);
    setChatBusy(true);
    try {
      const { data } = await api.post(API.chat.send, {
        session_id: sessionId,
        message: query,
        history: historyPayload,
      });
      const text = (data as { reply?: string; response?: string; answer?: string; content?: string; message?: string })?.reply ??
        (data as { reply?: string; response?: string; answer?: string; content?: string; message?: string })?.response ??
        (data as { reply?: string; response?: string; answer?: string; content?: string; message?: string })?.answer ??
        (data as { reply?: string; response?: string; answer?: string; content?: string; message?: string })?.content ??
        (data as { reply?: string; response?: string; answer?: string; content?: string; message?: string })?.message;
      setFollowUps((f) => [...f, { id: `a${Date.now()}`, role: 'assistant', content: String(text || 'No reply.') }]);
    } catch (e) {
      const msg = apiError(e);
      toast.push(msg, 'error');
      setFollowUps((f) => [
        ...f,
        {
          id: `a-err-${Date.now()}`,
          role: 'assistant',
          content: `> **Follow-up Error:** Could not generate a reply right now (${msg}). Please try again.`,
        },
      ]);
    } finally { setChatBusy(false); }
  };

  useEffect(() => {
    if (followUps.length > 0 || chatBusy) {
      scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: 'smooth' });
    }
  }, [followUps.length, chatBusy]);

  if (isLoading && !pendingQuery) return <FullPageSpinner />;
  if ((isError || !session) && !pendingQuery) return <EmptyState title="Session not found" hint="This session may not exist or does not belong to your account." />;

  return (
    <div className="flex h-full min-h-0 w-full overflow-hidden">
      <div className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden bg-[#0F0F0E]">
        <div ref={scrollRef} className="min-h-0 flex-1 overflow-y-auto overflow-x-hidden scroll-smooth">
          <div className="mx-auto w-full max-w-4xl min-w-0 space-y-6 px-4 py-8 sm:px-6">
            <header className="border-b border-[#262624] pb-4">
              <h1 className="font-serif text-2xl font-medium text-[#F4F3EF] break-words [overflow-wrap:anywhere]">{titleFromQuery(displayTitle)}</h1>
              <p className="mt-1 text-xs text-[#9C9A94]">Session {sessionId.slice(0, 10)} · Status: <StatusBadge status={displayStatus} /></p>
            </header>

            {initialQuery && (
              <motion.div
                initial={{ opacity: 0, y: 8 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.25, ease: [0.22, 1, 0.36, 1] }}
                className="flex justify-end"
              >
                <div className="max-w-[88%] min-w-0 rounded-3xl bg-[#222220] px-4 py-2.5 text-[15px] text-[#F4F3EF]">
                  <p className="whitespace-pre-wrap break-words [overflow-wrap:anywhere] leading-relaxed">{initialQuery}</p>
                </div>
              </motion.div>
            )}

            {(!done && (isActive || status === 'connecting' || status === 'streaming' || status === 'reconnecting' || status === 'error')) && (
              <ProgressTimeline stages={stages} status={status} error={streamError} onRetry={restart} startedAt={startedAtRef.current} />
            )}

            {approval && <ApprovalCard planId={approval.planId} plan={approval.plan} onDecided={() => qc.invalidateQueries({ queryKey: ['session', sessionId] })} />}
            {done && (
              <div className="space-y-6">
                <CompletionCard
                  session={session || ({ id: sessionId, title: displayTitle, query: displayTitle, status: 'completed' } as any)}
                  onOpenReport={() => navigate(`/app/research/${sessionId}/report`)}
                />

                {(reportLoading && !liveReportContent) ? (
                  <div className="rounded-2xl border border-[#2B2B2B] bg-[#0E0E0E] p-6 space-y-3 py-8">
                    <div className="flex items-center gap-2 text-sm text-[#FFFFFF]">
                      <Loader2 className="h-4 w-4 animate-spin" /> Loading synthesized report…
                    </div>
                    <Skeleton className="h-4 w-3/4" />
                    <Skeleton className="h-32 w-full" />
                  </div>
                ) : (liveReportContent || report?.content) ? (
                  <ReportViewer
                    title={report?.title || session?.title || session?.topic || displayTitle}
                    topic={session?.topic || displayTitle}
                    content={liveReportContent || report?.content || ''}
                    sources={activeSources}
                    metrics={{
                      criticScore: session?.critic_score,
                      revisionCount: session?.revision_count,
                      sourcesCount: (liveSources && liveSources.length > 0 ? liveSources.length : session?.sources?.length),
                      citationsVerified: session?.citations_verified,
                      citationsTotal: session?.citations_total,
                      provider: session?.provider,
                      generatedAt: session?.timestamp || session?.created_at,
                    }}
                    onCite={(citationNum) => {
                      setRailTab('sources');
                      setFocusSource(citationNum);
                    }}
                    onExport={async (fmt) => {
                      try {
                        await downloadExport(sessionId, fmt);
                        toast.push(`${fmt.toUpperCase()} export downloaded`, 'success');
                      } catch (e) {
                        toast.push(apiError(e), 'error');
                      }
                    }}
                    onEdit={() => navigate(`/app/research/${sessionId}/report`)}
                  />
                ) : (
                  <div className="rounded-2xl border border-[#2B2B2B] bg-[#0E0E0E] p-6 text-center text-sm text-[#7A7A7A]">
                    Report generated. Click <strong className="text-[#FFFFFF]">Fullscreen Editor</strong> or export above to view.
                  </div>
                )}
              </div>
            )}

            {/* Follow-up conversation queries & answers render BELOW the report */}
            {followUps.length > 0 && (
              <div className="space-y-5 border-t border-[#262624] pt-6">
                <div className="flex items-center gap-2 text-xs font-medium text-[#9C9A94]">
                  <MessageSquare className="h-3.5 w-3.5" strokeWidth={1.6} />
                  <span>Follow-up conversation</span>
                </div>
                {followUps.map((m) => (
                  <motion.div
                    key={m.id}
                    initial={{ opacity: 0, y: 10 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ duration: 0.28, ease: [0.22, 1, 0.36, 1] }}
                    className={cn('flex', m.role === 'user' ? 'justify-end' : 'justify-start')}
                  >
                    <div
                      className={cn(
                        m.role === 'user'
                          ? 'max-w-[85%] min-w-0 rounded-3xl bg-[#222220] px-4 py-2.5 text-[15px] text-[#F4F3EF]'
                          : 'w-full min-w-0 py-1 text-[#F4F3EF]'
                      )}
                    >
                      {m.role === 'user' ? (
                        <p className="whitespace-pre-wrap break-words [overflow-wrap:anywhere] leading-relaxed">{m.content}</p>
                      ) : (
                        <ChatGptResearchTurn
                          content={m.content}
                          sources={activeSources}
                          onCite={(citationNum) => {
                            setRailTab('sources');
                            setFocusSource(citationNum);
                          }}
                          provenanceLabel={
                            activeSources.length > 0
                              ? `Extracted from report & ${activeSources.length} verified sources`
                              : 'Extracted from research report'
                          }
                        />
                      )}
                    </div>
                  </motion.div>
                ))}
                {chatBusy && (
                  <motion.div
                    initial={{ opacity: 0, y: 6 }}
                    animate={{ opacity: 1, y: 0 }}
                    className="flex justify-start"
                  >
                    <div className="flex items-center gap-2.5 py-2 text-sm text-[#9C9A94]">
                      <span
                        aria-hidden="true"
                        className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-full border border-[#2F2F2C] bg-[#181817] font-serif text-[12px] font-semibold text-[#F4F3EF]"
                      >
                        Q
                      </span>
                      <Loader2 className="h-3.5 w-3.5 animate-spin text-[#D97706]" />
                      <span>Synthesizing answer from research report &amp; verified sources…</span>
                    </div>
                  </motion.div>
                )}
              </div>
            )}
          </div>
        </div>

        <div className="shrink-0 border-t border-[#262624] bg-[#0F0F0E] px-4 py-3">
          <div className="mx-auto max-w-4xl">
            {done || Boolean(liveReportContent) ? (
              <ResearchComposer variant="followup" disabled={chatBusy} onSubmit={sendFollowUp} />
            ) : (
              <p className="text-center text-xs text-[#7E7C77]">Follow-up assistant unlocks when the research run finishes.</p>
            )}
          </div>
        </div>
      </div>

      <aside className="hidden w-80 shrink-0 min-w-0 flex-col overflow-hidden border-l border-[#1F1F1F]/80 lg:flex bg-[#080808]">
        <div className="shrink-0 p-4 pb-3">
          <Tabs active={railTab} onChange={(t) => setRailTab(t as typeof railTab)}
            tabs={[{ id: 'sources', label: 'Sources' }, { id: 'evidence', label: 'Evidence' }]} />
        </div>
        <div className="min-h-0 min-w-0 flex-1 overflow-y-auto overflow-x-hidden p-4 pt-1">
          {railTab === 'sources' && <SourcePanel sessionId={sessionId} focusIndex={focusSource} fallbackSources={liveSources} />}
          {railTab === 'evidence' && <EvidencePanel sessionId={sessionId} fallbackClaims={liveClaims} />}
        </div>
      </aside>
    </div>
  );
}

function EvidencePanel({
  sessionId,
  fallbackClaims,
}: {
  sessionId: string;
  fallbackClaims?: ClaimRecord[];
}) {
  const { data: serverClaims = [], isLoading } = useClaims(sessionId);
  const claims = serverClaims.length > 0 ? serverClaims : (fallbackClaims || []);

  if (isLoading && claims.length === 0) return <Spinner />;
  if (claims.length === 0) return <EmptyState title="No claims extracted yet" hint="Evidence claims appear here once cross-verified." />;
  return (
    <ul className="w-full min-w-0 space-y-2.5 text-xs">
      {claims.map((c, i) => {
        const rawText = String(c.text || (c as any).conclusion || (c as any).claim_text || '').replace(/\*\*/g, '');
        return (
          <li key={c.id || `claim-${i}`} className="min-w-0 overflow-hidden rounded-lg border border-[#2B2B2B] bg-[#0E0E0E] p-3 text-[#B5B5B5]">
            <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2">
              <StatusBadge status={c.verification_status || c.status || 'verified'} />
              {c.confidence != null && <span className="shrink-0 font-mono text-[#FFFFFF]">{(Number(c.confidence) * 100).toFixed(0)}% conf</span>}
            </div>
            <p className="min-w-0 break-words [overflow-wrap:anywhere] text-[#F5F5F5] font-medium leading-relaxed">{rawText}</p>
          </li>
        );
      })}
    </ul>
  );
}

/* ============================================================
 * SECTION 7 — HISTORY PAGE
 * ============================================================ */

export function HistoryPage() {
  const { data: sessions = [], isLoading } = useSessions();
  const { data: projects = [] } = useProjects();
  const { remove } = useSessionMutations();
  const navigate = useNavigate();
  const [q, setQ] = useState('');
  const [statusFilter, setStatusFilter] = useState<'all' | 'completed' | 'in_progress' | 'failed'>('all');
  const [projectFilter, setProjectFilter] = useState<string>('all');
  const [deleteId, setDeleteId] = useState<string | null>(null);

  const isUntitled = (s: ResearchSession) => {
    const t = (s.title || s.topic || s.query || '').trim().toLowerCase();
    return !t || t === 'untitled' || t === 'untitled research' || t === 'unknown';
  };

  const projectMap = useMemo(() => {
    const map = new Map<string, string>();
    for (const p of projects) {
      if (p.project_id) map.set(p.project_id, p.name);
      if (p.id) map.set(p.id, p.name);
    }
    return map;
  }, [projects]);

  const filtered = sessions
    .filter((s) => !isUntitled(s))
    .filter((s) => {
      if (statusFilter === 'all') return true;
      const st = String(s.status || '').toLowerCase();
      if (statusFilter === 'completed') return st === 'completed' || st === 'done';
      if (statusFilter === 'in_progress') return st === 'running' || st === 'in_progress' || st === 'planning' || st === 'queued';
      if (statusFilter === 'failed') return st === 'failed' || st === 'error';
      return true;
    })
    .filter((s) => {
      if (projectFilter === 'all') return true;
      return s.project_id === projectFilter;
    })
    .filter((s) => !q || (s.title ?? s.topic ?? s.query ?? '').toLowerCase().includes(q.toLowerCase()));

  return (
    <div className="mx-auto max-w-5xl px-4 py-8">
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 mb-6">
        <div>
          <h1 className="font-serif text-2xl font-semibold text-[#FFFFFF]">Research History</h1>
          <p className="text-xs text-[#7A7A7A]">Comprehensive log of all investigations, extracted claims, and generated reports.</p>
        </div>
        <div className="flex items-center gap-2">
          {projects.length > 0 && (
            <div className="flex items-center gap-1.5 rounded-lg border border-[#2B2B2B] bg-[#0E0E0E] px-2.5 py-1 text-xs text-[#7A7A7A]">
              <FolderKanban className="h-3.5 w-3.5 text-[#FFFFFF]" />
              <select
                value={projectFilter}
                onChange={(e) => setProjectFilter(e.target.value)}
                className="bg-transparent text-[#FFFFFF] focus:outline-none"
              >
                <option value="all">All Projects</option>
                {projects.map((p) => (
                  <option key={p.project_id || p.id} value={p.project_id || p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            </div>
          )}
        </div>
      </div>

      <div className="flex flex-col sm:flex-row items-stretch sm:items-center justify-between gap-3 mb-5">
        <div className="relative flex-1">
          <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-[#7A7A7A]" />
          <Input
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Search previous investigations…"
            className="pl-9"
          />
        </div>
        <div className="flex items-center rounded-lg border border-[#2B2B2B] bg-[#0E0E0E] p-1 text-xs">
          {(['all', 'completed', 'in_progress', 'failed'] as const).map((st) => (
            <button
              key={st}
              onClick={() => setStatusFilter(st)}
              className={cn(
                'rounded-md px-3 py-1 font-medium capitalize transition-colors',
                statusFilter === st ? 'bg-[#222222] text-[#FFFFFF]' : 'text-[#7A7A7A] hover:text-[#F5F5F5]'
              )}
            >
              {st.replace('_', ' ')}
            </button>
          ))}
        </div>
      </div>

      {isLoading ? (
        <div className="space-y-2">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-16" />)}</div>
      ) : filtered.length === 0 ? (
        <EmptyState icon={<History className="h-6 w-6" />} title="No research sessions found" hint="Start an investigation from New Research or adjust your filters." />
      ) : (
        <ul className="divide-y divide-[#222222] card-pioneer overflow-hidden shadow-xl">
          {filtered.map((s) => {
            const pName = s.project_id ? projectMap.get(s.project_id) : null;
            return (
              <li key={s.id}>
                <button
                  onClick={() => navigate(`/app/research/${s.id}`)}
                  className="group flex w-full items-center justify-between px-4 py-3.5 text-left hover:bg-[#161616] transition-colors"
                >
                  <div className="min-w-0 flex-1 pr-4">
                    <div className="flex items-center gap-2">
                      <p className="truncate text-[14.5px] font-medium text-[#F5F5F5]">{titleFromQuery(s.title || s.topic || s.query)}</p>
                      {pName && (
                        <span className="inline-flex items-center gap-1 rounded bg-[#FFFFFF]/10 px-1.5 py-0.5 text-[11px] font-mono text-[#FFFFFF] border border-[#FFFFFF]/20">
                          <FolderKanban className="h-2.5 w-2.5" /> {pName}
                        </span>
                      )}
                    </div>
                    <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-[#7A7A7A]">
                      <span>{fmtDate(s.created_at || s.timestamp)}</span>
                      <span>·</span>
                      <span className="text-[#FFFFFF] font-mono">{s.sources_count ?? 0} sources</span>
                      <span>·</span>
                      <span className="text-[#FFFFFF] font-mono">{s.claims_count ?? 0} claims</span>
                      {s.critic_score != null && (
                        <>
                          <span>·</span>
                          <span className="font-mono text-[#FFFFFF]">Score: {s.critic_score}/10</span>
                        </>
                      )}
                      {s.provider && (
                        <>
                          <span>·</span>
                          <span className="font-mono uppercase">{s.provider}</span>
                        </>
                      )}
                    </div>
                  </div>
                  <div className="flex items-center gap-3">
                    <StatusBadge status={s.status} />
                    <button
                      onClick={(e) => {
                        e.stopPropagation();
                        setDeleteId(s.id);
                      }}
                      className="p-1 text-[#7A7A7A] hover:text-red-400 transition-colors"
                      title="Delete session"
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  </div>
                </button>
              </li>
            );
          })}
        </ul>
      )}

      <ConfirmDialog open={!!deleteId} onClose={() => setDeleteId(null)}
        title="Delete Session" message="Delete this investigation and all generated claims and reports?"
        onConfirm={() => { if (deleteId) remove.mutate(deleteId, { onSuccess: () => setDeleteId(null) }); }} />
    </div>
  );
}

/* ============================================================
 * SECTION 8 — REPORT EDITOR
 * ============================================================ */

export function ReportEditorPage() {
  const { sessionId = '' } = useParams();
  const qc = useQueryClient();
  const toast = useToast();
  const { data: session } = useSession(sessionId);
  const { data: report, isLoading } = useReport(sessionId, session?.saved_report_path);
  const { data: sessionSources = [] } = useSources(sessionId);

  const [content, setContent] = useState('');
  const [dirty, setDirty] = useState(false);
  const [preview, setPreview] = useState(true);
  const [saving, setSaving] = useState(false);
  const [version, setVersion] = useState<number>(1);
  const [activeReportId, setActiveReportId] = useState<string>('');
  const [exportingFmt, setExportingFmt] = useState<'pdf' | 'docx' | 'markdown' | null>(null);
  const hydratedSessionRef = useRef<string>('');

  const resolvedTitle = report?.title || session?.title || session?.topic || 'Research Report';

  const handleExport = async (fmt: 'pdf' | 'docx' | 'markdown') => {
    setExportingFmt(fmt);
    try {
      await downloadExport(sessionId, fmt, {
        content: content || undefined,
        topic: resolvedTitle,
      });
      toast.push(`${fmt.toUpperCase()} exported`, 'success');
    } catch (e) {
      toast.push(apiError(e), 'error');
    } finally {
      setExportingFmt(null);
    }
  };

  useEffect(() => {
    if (hydratedSessionRef.current !== sessionId) {
      setContent('');
      setDirty(false);
      setVersion(1);
      setActiveReportId('');
    }
  }, [sessionId]);

  useEffect(() => {
    if (report?.id) setActiveReportId(report.id);
    if (typeof report?.version === 'number') setVersion(report.version);

    const text = report?.content || (session as any)?.report_content || (session as any)?.content || (session as any)?.report;
    if (text && (hydratedSessionRef.current !== sessionId || (!dirty && !content))) {
      setContent(text);
      setDirty(false);
      hydratedSessionRef.current = sessionId;
    }
  }, [report, session, sessionId, dirty, content]);

  const save = async () => {
    if (!content.trim()) {
      toast.push('Report content cannot be empty.', 'error');
      return;
    }
    setSaving(true);
    try {
      const targetId = String(activeReportId || report?.id || sessionId);
      const res = await api.post(API.reports.update(targetId), { content_markdown: content });
      const saved = res.data as { report_id?: string; version?: number; content_markdown?: string } | undefined;
      const nextVersion = typeof saved?.version === 'number' ? saved.version : version + 1;
      if (saved?.report_id) setActiveReportId(saved.report_id);
      setVersion(nextVersion);
      if (saved?.content_markdown) setContent(saved.content_markdown);
      setDirty(false);
      await Promise.all([
        qc.invalidateQueries({ queryKey: ['report', sessionId] }),
        qc.invalidateQueries({ queryKey: ['session', sessionId] }),
        qc.invalidateQueries({ queryKey: ['sessions'] }),
      ]);
      toast.push(`Saved Version ${nextVersion}.`, 'success');
    } catch (e) { toast.push(apiError(e), 'error'); }
    finally { setSaving(false); }
  };

  if (isLoading) return <FullPageSpinner />;

  return (
    <div className="flex h-full flex-col">
      <div className="flex items-center justify-between border-b border-[#222222] bg-[#0A0A0A] px-6 py-3">
        <div>
          <h2 className="font-serif text-lg font-semibold text-[#FFFFFF]">{report?.title || session?.title || session?.topic || 'Research Report'}</h2>
          <p className="text-xs text-[#7A7A7A]">
            Version {version} · {report?.verification_status || 'verified'}
            {dirty ? <span className="ml-2 text-amber-400">· Unsaved changes</span> : <span className="ml-2 text-emerald-400/80">· Saved</span>}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Button size="sm" onClick={() => setPreview(!preview)}>{preview ? 'Edit Markdown' : 'Preview'}</Button>
          <Button size="sm" variant="primary" loading={saving} onClick={save} disabled={!dirty}>Save Version</Button>
          <Button size="sm" loading={exportingFmt === 'markdown'} onClick={() => handleExport('markdown')}>Export MD</Button>
          <Button size="sm" loading={exportingFmt === 'docx'} onClick={() => handleExport('docx')}>Export Word</Button>
          <Button size="sm" loading={exportingFmt === 'pdf'} onClick={() => handleExport('pdf')}>Export PDF</Button>
        </div>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto p-8">
        {preview ? (
          content ? (
            <div className="mx-auto max-w-5xl">
              <ReportViewer
                title={report?.title || session?.title || session?.topic || 'Research Report'}
                topic={session?.topic}
                content={content}
                sources={sessionSources.length > 0 ? sessionSources : (session?.sources ?? [])}
                metrics={{
                  criticScore: session?.critic_score,
                  revisionCount: session?.revision_count,
                  sourcesCount: session?.sources?.length,
                  citationsVerified: session?.citations_verified,
                  citationsTotal: session?.citations_total,
                  provider: session?.provider,
                  generatedAt: session?.timestamp || session?.created_at,
                }}
                onCite={(n) => {
                  toast.push(`Citation [${n}] reference in document`, 'info');
                }}
                onExport={handleExport}
              />
            </div>
          ) : (
            <div className="mx-auto max-w-md py-16 text-center">
              <FileText className="mx-auto mb-3 h-10 w-10 text-[#7A7A7A]" />
              <h3 className="text-base font-medium text-[#FFFFFF]">No report content available</h3>
              <p className="mt-1 text-xs text-[#7A7A7A]">This investigation does not have a generated report yet.</p>
            </div>
          )
        ) : (
          <textarea value={content} onChange={(e) => { setContent(e.target.value); setDirty(true); }}
            placeholder="Type markdown content..."
            className="w-full h-full bg-transparent font-mono text-sm resize-none focus:outline-none text-[#F5F5F5]" />
        )}
      </div>
    </div>
  );
}


/* ============================================================
 * SECTION 16 — MAIN ROUTER (App)
 * ============================================================ */

function RequireAuth({ children }: { children: ReactNode }) {
  const { user, loading } = useAuth();
  const location = useLocation();
  if (loading) return <FullPageSpinner />;
  if (!user) return <Navigate to="/auth/login" state={{ from: location.pathname }} replace />;
  return <>{children}</>;
}

export function App() {
  return (
    <AppErrorBoundary>
      <Suspense fallback={<RouteFallback />}>
        <Routes>
          <Route path="/" element={<LandingPage />} />
          <Route path="/auth/login" element={<LoginPage />} />
          <Route path="/auth/signup" element={<SignUpPage />} />
          <Route path="/auth/forgot-password" element={<ForgotPasswordPage />} />
          <Route path="/auth/reset-password" element={<ResetPasswordPage />} />

          <Route path="/app" element={<RequireAuth><AppShell /></RequireAuth>}>
            <Route index element={<Navigate to="/app/new" replace />} />
            <Route path="new" element={<WorkspacePage />} />
            <Route path="research/:sessionId" element={<WorkspacePage />} />
            <Route path="research/:sessionId/report" element={<ReportEditorPage />} />
            <Route path="history" element={<HistoryPage />} />
            <Route path="projects" element={<ProjectsPage />} />
            <Route path="documents" element={<DocumentsPage />} />
            <Route path="review" element={<Navigate to="/app/new" replace />} />
            <Route path="knowledge" element={<Navigate to="/app/documents" replace />} />
            <Route path="contradictions" element={<ContradictionsPage />} />
            <Route path="compare" element={<Navigate to="/app/contradictions" replace />} />
            <Route path="system" element={<Navigate to="/app/new" replace />} />
            <Route path="settings" element={<SettingsPage />} />
          </Route>

          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </Suspense>
    </AppErrorBoundary>
  );
}

export default App;
