import React from 'react';
import type {
  ResearchReportBlock,
  ResearchReportSection,
  ResearchReportSource,
} from '@/components/ui/research-report';

export interface BackendSourceInput {
  id?: string;
  source_id?: string;
  title?: string;
  url?: string;
  snippet?: string;
  publisher?: string;
  source_name?: string;
  domain?: string;
  quote?: string;
}

export interface ParsedResearchReport {
  title: string;
  dek?: string;
  sections: ResearchReportSection[];
  sources: ResearchReportSource[];
}

function slugifyId(text: string, used: Set<string>): string {
  const base =
    text
      .toLowerCase()
      .replace(/[^\p{L}\p{N}]+/gu, '-')
      .replace(/^-+|-+$/g, '')
      .slice(0, 48) || 'section';
  let candidate = base;
  let n = 2;
  while (used.has(candidate)) {
    candidate = `${base}-${n++}`;
  }
  used.add(candidate);
  return candidate;
}

function splitTableRow(line: string): string[] {
  const trimmed = line.trim().replace(/^\|/, '').replace(/\|$/, '');
  return trimmed.split(/(?<!\\)\|/).map((cell) => cell.trim().replace(/\\\|/g, '|'));
}

function isTableSeparator(line: string): boolean {
  const t = line.trim();
  if (!t.includes('-')) return false;
  const cells = splitTableRow(t);
  return cells.length > 0 && cells.every((c) => /^:?-{2,}:?$/.test(c));
}

function parseBlocks(rawBody: string): ResearchReportBlock[] {
  const lines = rawBody.replace(/\r\n/g, '\n').split('\n');
  const blocks: ResearchReportBlock[] = [];
  let i = 0;

  while (i < lines.length) {
    const startI = i;
    const line = lines[i];
    const trimmed = line.trim();

    if (!trimmed) {
      i += 1;
      continue;
    }

    // Horizontal rule -> skip cleanly (spacing separates blocks)
    if (/^([-*_]){3,}$/.test(trimmed)) {
      i += 1;
      continue;
    }

    // Fenced code block
    if (trimmed.startsWith('```')) {
      const codeLines: string[] = [line];
      i += 1;
      const bodyLines: string[] = [];
      while (i < lines.length && !lines[i].trim().startsWith('```')) {
        bodyLines.push(lines[i]);
        codeLines.push(lines[i]);
        i += 1;
      }
      if (i < lines.length) {
        codeLines.push(lines[i]);
        i += 1;
      }
      const codeText = bodyLines.join('\n');
      blocks.push({
        type: 'node',
        markdown: codeLines.join('\n'),
        node: React.createElement(
          'pre',
          {
            className:
              'chatcn-scroll overflow-x-auto rounded-lg border border-[#302319] bg-[#16120F] p-4 font-mono text-xs text-[#E9D6B6]',
          },
          React.createElement('code', null, codeText),
        ),
      });
      continue;
    }

    // Headings inside section bodies (# through ######)
    const headingMatch = /^#{1,6}\s+(.+)$/.exec(trimmed);
    if (headingMatch) {
      blocks.push({ type: 'h3', text: headingMatch[1].trim() });
      i += 1;
      continue;
    }

    // GFM Table
    if (
      trimmed.includes('|') &&
      i + 1 < lines.length &&
      isTableSeparator(lines[i + 1])
    ) {
      const head = splitTableRow(trimmed);
      i += 2;
      const rows: string[][] = [];
      while (i < lines.length) {
        const rowLine = lines[i].trim();
        if (!rowLine || !rowLine.includes('|')) break;
        const cells = splitTableRow(rowLine);
        while (cells.length < head.length) cells.push('');
        rows.push(cells.slice(0, head.length));
        i += 1;
      }
      blocks.push({ type: 'table', head, rows });
      continue;
    }

    // Blockquote
    if (trimmed.startsWith('>')) {
      const quoteLines: string[] = [];
      while (i < lines.length && lines[i].trim().startsWith('>')) {
        quoteLines.push(lines[i].trim().replace(/^>\s?/, ''));
        i += 1;
      }
      const text = quoteLines.filter(Boolean).join(' ');
      if (text) blocks.push({ type: 'quote', text });
      continue;
    }

    // Ordered list
    if (/^\d+[.)]\s+/.test(trimmed)) {
      const items: string[] = [];
      while (i < lines.length) {
        const t = lines[i].trim();
        const m = /^\d+[.)]\s+(.+)$/.exec(t);
        if (m) {
          items.push(m[1].trim());
          i += 1;
        } else if (t && !/^(#{1,6}\s|[-*•]\s|>|```|\|)/.test(t) && items.length > 0) {
          items[items.length - 1] += ` ${t}`;
          i += 1;
        } else {
          break;
        }
      }
      blocks.push({ type: 'list', ordered: true, items });
      continue;
    }

    // Unordered list
    if (/^[-*•]\s+/.test(trimmed)) {
      const items: string[] = [];
      while (i < lines.length) {
        const t = lines[i].trim();
        const m = /^[-*•]\s+(.+)$/.exec(t);
        if (m) {
          items.push(m[1].trim());
          i += 1;
        } else if (t && !/^(#{1,6}\s|\d+[.)]\s|>|```|\|)/.test(t) && items.length > 0) {
          items[items.length - 1] += ` ${t}`;
          i += 1;
        } else {
          break;
        }
      }
      blocks.push({ type: 'list', ordered: false, items });
      continue;
    }

    // Paragraph (collect contiguous lines until blank line or structural token)
    const paraLines: string[] = [];
    while (i < lines.length) {
      const t = lines[i].trim();
      if (
        !t ||
        /^#{1,6}\s+/.test(t) ||
        t.startsWith('```') ||
        t.startsWith('>') ||
        /^[-*•]\s+/.test(t) ||
        /^\d+[.)]\s+/.test(t) ||
        /^([-*_]){3,}$/.test(t) ||
        (t.includes('|') && i + 1 < lines.length && isTableSeparator(lines[i + 1]))
      ) {
        break;
      }
      paraLines.push(t);
      i += 1;
    }
    const paraText = paraLines.join(' ').trim();
    if (paraText) {
      blocks.push({ type: 'p', text: paraText });
    } else if (i === startI) {
      // Guarantee forward progress on any unhandled line token so parsing can never infinite-loop.
      blocks.push({ type: 'p', text: trimmed });
      i += 1;
    }
  }

  return blocks;
}

function parseSourcesSection(rawBody: string): ResearchReportSource[] {
  const out: ResearchReportSource[] = [];
  const lines = rawBody.replace(/\r\n/g, '\n').split('\n');
  for (const raw of lines) {
    const t = raw.trim();
    if (!t) continue;
    // Match `[n] [Title](https://...)` or `n. [Title](https://...)` or `- [Title](https://...)`
    const mdLink = /\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/.exec(t);
    if (mdLink) {
      const after = t.slice((mdLink.index ?? 0) + mdLink[0].length).replace(/^[\s,—–-]+/, '').trim();
      out.push({
        url: mdLink[2].trim(),
        title: mdLink[1].trim(),
        byline: after || undefined,
      });
      continue;
    }
    const bareUrl = /(https?:\/\/[^\s)]+)/.exec(t);
    if (bareUrl) {
      const label = t
        .replace(/^(?:\[\d+\]|\d+[.)]|[-*•])\s*/, '')
        .replace(bareUrl[1], '')
        .replace(/^[\s:—–-]+|[\s:—–-]+$/g, '')
        .trim();
      out.push({
        url: bareUrl[1].trim(),
        title: label || undefined,
      });
    }
  }
  return out;
}

function normalizeUrlKey(url?: string): string {
  return (url || '').trim().replace(/\/+$/, '').toLowerCase();
}

export function parseMarkdownToResearchReport(input: {
  title?: string;
  topic?: string;
  markdown: string;
  sources?: BackendSourceInput[];
}): ParsedResearchReport {
  const raw = (input.markdown || '').replace(/\r\n/g, '\n').trim();
  const lines = raw.split('\n');

  let resolvedTitle =
    input.title && input.title.trim() && input.title.trim() !== 'Research Report'
      ? input.title.trim()
      : '';

  // Strip leading H1 if present and promote it to title if needed
  let startIndex = 0;
  for (let i = 0; i < Math.min(lines.length, 6); i++) {
    const t = lines[i].trim();
    if (!t) continue;
    const h1 = /^#\s+(.+)$/.exec(t);
    if (h1) {
      if (!resolvedTitle) resolvedTitle = h1[1].trim();
      startIndex = i + 1;
    }
    break;
  }
  if (!resolvedTitle) {
    resolvedTitle = input.topic?.trim() || 'Synthesized Intelligence Report';
  }

  const bodyLines = lines.slice(startIndex);
  const usedIds = new Set<string>();

  // Split by ## headings
  const chunks: Array<{ heading: string | null; content: string }> = [];
  let currentHeading: string | null = null;
  let buf: string[] = [];

  for (const line of bodyLines) {
    const h2 = /^##\s+(.+)$/.exec(line.trim());
    if (h2) {
      chunks.push({ heading: currentHeading, content: buf.join('\n') });
      currentHeading = h2[1].trim();
      buf = [];
    } else {
      buf.push(line);
    }
  }
  chunks.push({ heading: currentHeading, content: buf.join('\n') });

  let dek: string | undefined;
  const sections: ResearchReportSection[] = [];
  const parsedSources: ResearchReportSource[] = [];

  for (const chunk of chunks) {
    const trimmedContent = chunk.content.trim();
    if (!chunk.heading) {
      if (!trimmedContent) continue;
      // Extract preamble paragraphs as dek if concise; push remainder into Overview
      const preambleBlocks = parseBlocks(trimmedContent);
      if (
        !dek &&
        preambleBlocks.length > 0 &&
        typeof preambleBlocks[0] !== 'string' &&
        preambleBlocks[0].type === 'p'
      ) {
        dek = preambleBlocks[0].text;
        const rest = preambleBlocks.slice(1);
        if (rest.length > 0) {
          sections.push({
            id: slugifyId('overview', usedIds),
            title: 'Overview',
            blocks: rest,
          });
        }
      } else if (preambleBlocks.length > 0) {
        sections.push({
          id: slugifyId('overview', usedIds),
          title: 'Overview',
          blocks: preambleBlocks,
        });
      }
      continue;
    }

    if (/^(sources|references|bibliography|citations)$/i.test(chunk.heading)) {
      parsedSources.push(...parseSourcesSection(trimmedContent));
      continue;
    }

    const blocks = parseBlocks(trimmedContent);
    sections.push({
      id: slugifyId(chunk.heading, usedIds),
      title: chunk.heading,
      blocks,
    });
  }

  if (sections.length === 0 && raw) {
    sections.push({
      id: 'overview',
      title: 'Overview',
      blocks: parseBlocks(bodyLines.join('\n')),
    });
  }

  // Merge backend sources (preserving citation index ordering) with parsed markdown sources
  const mergedSources: ResearchReportSource[] = [];
  const byUrl = new Map<string, number>();

  for (const src of input.sources || []) {
    const url = (src.url || '').trim();
    if (!url) continue;
    const key = normalizeUrlKey(url);
    if (byUrl.has(key)) continue;
    byUrl.set(key, mergedSources.length);
    mergedSources.push({
      id: src.source_id || src.id || url,
      url,
      title: src.title?.trim() || undefined,
      snippet: src.snippet?.trim() || undefined,
      domain: src.domain?.trim() || undefined,
      byline: (src.publisher || src.source_name || '').trim() || undefined,
      quote: src.quote?.trim() || undefined,
    });
  }

  for (const ps of parsedSources) {
    const key = normalizeUrlKey(ps.url);
    const existingIdx = byUrl.get(key);
    if (existingIdx !== undefined) {
      const existing = mergedSources[existingIdx];
      mergedSources[existingIdx] = {
        ...existing,
        title: existing.title || ps.title,
        byline: existing.byline || ps.byline,
      };
    } else {
      byUrl.set(key, mergedSources.length);
      mergedSources.push(ps);
    }
  }

  return {
    title: resolvedTitle,
    dek,
    sections,
    sources: mergedSources,
  };
}
