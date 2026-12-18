/**
 * Research AI Quest — Enterprise Research Report Viewer
 * Built atop the chatcn ResearchReport primitive with interactive TOC,
 * hoverable citation preview cards, and multi-format export controls.
 */

import React, { useMemo } from 'react';
import {
  Award,
  Check,
  Download,
  Layers,
  Maximize2,
  Minimize2,
  Pencil,
  ShieldCheck,
} from 'lucide-react';
import { ResearchReport } from '@/components/ui/research-report';
import {
  parseMarkdownToResearchReport,
  type BackendSourceInput,
} from '@/lib/parseResearchReport';

export interface ReportQualityMetrics {
  criticScore?: number | null;
  revisionCount?: number | null;
  sourcesCount?: number | null;
  citationsVerified?: number | null;
  citationsTotal?: number | null;
  citationPassRate?: string | null;
  claimsCount?: number | null;
  provider?: string | null;
  generatedAt?: string | null;
}

export interface ReportViewerProps {
  title?: string;
  topic?: string;
  content: string;
  metrics?: ReportQualityMetrics;
  sources?: BackendSourceInput[];
  sourcesRead?: number;
  onCite?: (citationNumber: number) => void;
  onExport?: (format: 'pdf' | 'docx' | 'markdown') => Promise<void> | void;
  onEdit?: () => void;
  fullscreen?: boolean;
  onToggleFullscreen?: () => void;
}

/**
 * Normalizes and strips raw internal metadata, duplicate frontmatters, and debug appendixes
 * from the user-facing report content.
 */
export function sanitizeReportContent(raw: string): string {
  if (!raw || typeof raw !== 'string') return '';

  let text = raw.trim();

  // 1. Remove YAML frontmatter if fenced by --- (only strip mid-doc blocks that look like YAML key: value pairs)
  text = text.replace(/^---\s*\n[\s\S]*?\n---\s*\n?/g, '');
  text = text.replace(/\n---\s*\n([\s\S]*?)\n---\s*\n?/g, (match, inner: string) => {
    const innerLines = inner.split('\n').map((l) => l.trim()).filter(Boolean);
    const looksLikeFrontmatter =
      innerLines.length > 0 && innerLines.every((l) => /^[a-z0-9_ -]+:\s*/i.test(l));
    return looksLikeFrontmatter ? '\n\n' : match;
  });

  // 2. Remove loose un-fenced metadata lines (title: "...", generated_at: "...", etc.)
  const metadataRegex =
    /^(?:title|generated_at|provider|research_question|critic_score|revisions|revision_count|max_revisions|sources_analyzed|sources_cited|citations_checked|citations_verified|claims_verified|claims_unverified|claims_contradicted|contradictions_detected|citation_pass_rate|source_credibility_evaluated):\s*.*$/gim;
  text = text.replace(metadataRegex, '');

  // 3. Remove appended internal debug appendices
  const appendixMarkers = [
    /\n#{1,3}\s*Citation Validation Appendix[\s\S]*/i,
    /\nCitation Validation Appendix[\s\S]*/i,
    /\n#{1,3}\s*Source Credibility Assessment[\s\S]*/i,
    /\nSource Credibility Assessment[\s\S]*/i,
  ];
  for (const marker of appendixMarkers) {
    text = text.replace(marker, '');
  }

  // 4. Remove duplicate repetitive titles (e.g. H1 followed immediately by raw plain text title)
  const lines = text.split('\n');
  const cleanedLines: string[] = [];
  let firstH1 = '';

  for (let i = 0; i < lines.length; i++) {
    const trimmed = lines[i].trim();
    if (trimmed.startsWith('# ')) {
      const h1Val = trimmed.replace(/^#\s+/, '').trim().toLowerCase();
      if (!firstH1) {
        firstH1 = h1Val;
        cleanedLines.push(lines[i]);
      } else if (h1Val === firstH1) {
        continue;
      } else {
        cleanedLines.push(lines[i]);
      }
    } else if (
      firstH1 &&
      cleanedLines.length < 5 &&
      trimmed.toLowerCase() === firstH1
    ) {
      continue;
    } else {
      cleanedLines.push(lines[i]);
    }
  }

  text = cleanedLines.join('\n');
  text = text.replace(/\n{3,}/g, '\n\n').trim();

  return text;
}

export function ReportViewer({
  title,
  topic,
  content,
  metrics,
  sources,
  sourcesRead,
  onCite,
  onExport,
  onEdit,
  fullscreen,
  onToggleFullscreen,
}: ReportViewerProps) {
  const cleanedContent = useMemo(
    () => sanitizeReportContent(content),
    [content],
  );

  const parsed = useMemo(
    () =>
      parseMarkdownToResearchReport({
        title,
        topic,
        markdown: cleanedContent,
        sources,
      }),
    [title, topic, cleanedContent, sources],
  );

  const formattedDate = useMemo(() => {
    if (!metrics?.generatedAt) return undefined;
    try {
      const d = new Date(metrics.generatedAt);
      if (isNaN(d.getTime())) return undefined;
      return d.toLocaleDateString(undefined, {
        month: 'short',
        day: 'numeric',
        year: 'numeric',
      });
    } catch {
      return undefined;
    }
  }, [metrics?.generatedAt]);

  const effectiveSourcesRead =
    sourcesRead ?? (metrics?.sourcesCount != null ? metrics.sourcesCount : undefined);

  const hasQualityStrip =
    metrics?.criticScore != null ||
    (metrics?.revisionCount != null && metrics.revisionCount > 0) ||
    metrics?.citationsVerified != null ||
    Boolean(metrics?.provider);

  const extraActions = (
    <>
      {onExport && (
        <>
          <button
            type="button"
            onClick={() => onExport('pdf')}
            className="inline-flex h-7 cursor-pointer items-center gap-1 rounded-[var(--chatcn-radius-sm)] bg-[var(--chatcn-card)] px-2.5 text-[0.8125rem]/[1.25rem] font-medium text-[var(--chatcn-fg)] shadow-[var(--chatcn-shadow-xs)] transition-all duration-200 hover:bg-[var(--chatcn-fill-hover)] active:scale-[0.97] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white/50"
            title="Export PDF Document"
          >
            <Download className="h-3.5 w-3.5 text-rose-400" />
            PDF
          </button>
          <button
            type="button"
            onClick={() => onExport('docx')}
            className="inline-flex h-7 cursor-pointer items-center gap-1 rounded-[var(--chatcn-radius-sm)] bg-[var(--chatcn-card)] px-2.5 text-[0.8125rem]/[1.25rem] font-medium text-[var(--chatcn-fg)] shadow-[var(--chatcn-shadow-xs)] transition-all duration-200 hover:bg-[var(--chatcn-fill-hover)] active:scale-[0.97] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white/50"
            title="Export DOCX Document"
          >
            <Download className="h-3.5 w-3.5 text-sky-400" />
            Word
          </button>
        </>
      )}
      {onEdit && (
        <button
          type="button"
          onClick={onEdit}
          className="inline-flex h-7 cursor-pointer items-center gap-1 rounded-[var(--chatcn-radius-sm)] bg-[var(--chatcn-card)] px-2.5 text-[0.8125rem]/[1.25rem] font-medium text-[var(--chatcn-fg)] shadow-[var(--chatcn-shadow-xs)] transition-all duration-200 hover:bg-[var(--chatcn-fill-hover)] active:scale-[0.97] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white/50"
          title="Open Fullscreen Report Editor"
        >
          <Pencil className="h-3.5 w-3.5 text-white/80" />
          Edit
        </button>
      )}
      {onToggleFullscreen && (
        <button
          type="button"
          onClick={onToggleFullscreen}
          className="inline-flex size-7 cursor-pointer items-center justify-center rounded-[var(--chatcn-radius-sm)] bg-[var(--chatcn-card)] text-[var(--chatcn-fg-muted)] shadow-[var(--chatcn-shadow-xs)] transition-all duration-200 hover:bg-[var(--chatcn-fill-hover)] hover:text-[var(--chatcn-fg)] active:scale-[0.97] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white/50"
          title={fullscreen ? 'Exit Fullscreen' : 'Fullscreen Reading Mode'}
        >
          {fullscreen ? (
            <Minimize2 className="h-3.5 w-3.5" />
          ) : (
            <Maximize2 className="h-3.5 w-3.5" />
          )}
        </button>
      )}
    </>
  );

  return (
    <div className="mx-auto w-full min-w-0 max-w-5xl overflow-hidden rounded-xl border border-white/15 bg-[#0D0D0D] px-5 py-7 shadow-[inset_0_1px_0_rgba(255,255,255,0.05),0_24px_60px_-24px_rgba(0,0,0,0.9)] transition-colors duration-300 sm:px-8 sm:py-8">
      {hasQualityStrip && (
        <div className="mb-5 flex flex-wrap items-center gap-2 border-b border-white/10 pb-4">
          <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-0.5 text-[11px] font-medium text-emerald-400">
            <ShieldCheck className="h-3 w-3" /> Verified Intelligence Report
          </span>
          {metrics?.criticScore != null && (
            <span className="inline-flex items-center gap-1 rounded-full border border-white/25 bg-white/[0.06] px-2.5 py-0.5 font-mono text-[11px] font-medium text-white">
              <Award className="h-3 w-3 text-white/80" /> Quality: {metrics.criticScore}/10
            </span>
          )}
          {metrics?.revisionCount != null && metrics.revisionCount > 0 && (
            <span className="inline-flex items-center gap-1 rounded-full border border-white/15 bg-[#141414] px-2.5 py-0.5 font-mono text-[11px] text-neutral-300">
              <Layers className="h-3 w-3 text-neutral-400" /> {metrics.revisionCount} Cycles
            </span>
          )}
          {metrics?.citationsVerified != null && (
            <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/25 bg-emerald-500/10 px-2.5 py-0.5 text-[11px] text-emerald-400/90">
              <Check className="h-3 w-3 text-emerald-400" />
              {metrics.citationsVerified}/{metrics.citationsTotal ?? metrics.citationsVerified} Citations Verified
            </span>
          )}
        </div>
      )}

      <ResearchReport
        title={parsed.title}
        dek={parsed.dek}
        sections={parsed.sections}
        sources={parsed.sources}
        sourcesRead={effectiveSourcesRead}
        date={formattedDate}
        toc={true}
        density="comfortable"
        actions={extraActions}
        onCiteClick={onCite}
        onDownload={
          onExport
            ? () => {
                onExport('markdown');
              }
            : undefined
        }
      />
    </div>
  );
}
