import React, { useMemo, useState, type ReactNode } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { BookOpen, Check, Copy, ExternalLink } from 'lucide-react';
import type { SourceRef } from '../api/types';
import { cn } from '../lib/utils';

const LATEX_SYMBOLS: Array<[RegExp, string]> = [
  [/\\approx\b/g, '≈'],
  [/\\leq?\b/g, '≤'],
  [/\\geq?\b/g, '≥'],
  [/\\neq?\b/g, '≠'],
  [/\\equiv\b/g, '≡'],
  [/\\times\b/g, '×'],
  [/\\cdot\b/g, '·'],
  [/\\pm\b/g, '±'],
  [/\\mp\b/g, '∓'],
  [/\\(?:longrightarrow|rightarrow|to)\b/g, '→'],
  [/\\(?:longleftarrow|leftarrow)\b/g, '←'],
  [/\\(?:leftrightarrow|iff)\b/g, '↔'],
  [/\\infty\b/g, '∞'],
  [/\\propto\b/g, '∝'],
  [/\\in\b/g, '∈'],
  [/\\notin\b/g, '∉'],
  [/\\subset\b/g, '⊂'],
  [/\\subseteq\b/g, '⊆'],
  [/\\sum\b/g, '∑'],
  [/\\prod\b/g, '∏'],
  [/\\sqrt\b/g, '√'],
  [/\\log\b/g, 'log'],
  [/\\ln\b/g, 'ln'],
  [/\\exp\b/g, 'exp'],
  [/\\alpha\b/g, 'α'],
  [/\\beta\b/g, 'β'],
  [/\\gamma\b/g, 'γ'],
  [/\\delta\b/g, 'δ'],
  [/\\Delta\b/g, 'Δ'],
  [/\\varepsilon\b|\\epsilon\b/g, 'ε'],
  [/\\lambda\b/g, 'λ'],
  [/\\mu\b/g, 'μ'],
  [/\\sigma\b/g, 'σ'],
  [/\\theta\b/g, 'θ'],
  [/\\Omega\b/g, 'Ω'],
  [/\\omega\b/g, 'ω'],
  [/\\pi\b/g, 'π'],
  [/\\Theta\b/g, 'Θ'],
  [/\\,/g, ' '],
  [/\\;/g, ' '],
  [/\\!/g, ''],
  [/\\%/g, '%'],
];

const SUPERSCRIPT_MAP: Record<string, string> = {
  '0': '⁰',
  '1': '¹',
  '2': '²',
  '3': '³',
  '4': '⁴',
  '5': '⁵',
  '6': '⁶',
  '7': '⁷',
  '8': '⁸',
  '9': '⁹',
  '+': '⁺',
  '-': '⁻',
  '=': '⁼',
  '(': '⁽',
  ')': '⁾',
  n: 'ⁿ',
  i: 'ⁱ',
};

const SUBSCRIPT_MAP: Record<string, string> = {
  '0': '₀',
  '1': '₁',
  '2': '₂',
  '3': '₃',
  '4': '₄',
  '5': '₅',
  '6': '₆',
  '7': '₇',
  '8': '₈',
  '9': '₉',
  '+': '₊',
  '-': '₋',
  '=': '₌',
  '(': '₍',
  ')': '₎',
  a: 'ₐ',
  e: 'ₑ',
  i: 'ᵢ',
  j: 'ⱼ',
  k: 'ₖ',
  n: 'ₙ',
  x: 'ₓ',
};

function toMappedScript(raw: string, map: Record<string, string>): string | null {
  let out = '';
  for (const ch of raw) {
    const mapped = map[ch];
    if (!mapped) return null;
    out += mapped;
  }
  return out;
}

function convertLatexBody(expr: string): string {
  let s = expr.trim();

  // Unwrap \text{...}, \mathrm{...}, \mathbf{...}, \operatorname{...}
  s = s.replace(/\\(?:text|mathrm|mathbf|mathit|mathsf|operatorname)\{([^{}]*)\}/g, '$1');
  // Simplify \frac{a}{b}
  s = s.replace(/\\frac\{([^{}]+)\}\{([^{}]+)\}/g, '($1)/($2)');

  for (const [pattern, replacement] of LATEX_SYMBOLS) {
    s = s.replace(pattern, replacement);
  }

  // Convert braced and single-character superscripts: ^{2}, ^2, ^{n}, ^n, ^{-1}
  s = s.replace(/\^\{([^{}]+)\}/g, (_, inner: string) => toMappedScript(inner.trim(), SUPERSCRIPT_MAP) ?? `^(${inner.trim()})`);
  s = s.replace(/\^([0-9ni+\-])/g, (_, ch: string) => SUPERSCRIPT_MAP[ch] ?? `^${ch}`);

  // Convert braced and single-character subscripts: _{i}, _i, _{0}, _0
  s = s.replace(/_\{([^{}]+)\}/g, (_, inner: string) => toMappedScript(inner.trim(), SUBSCRIPT_MAP) ?? `_${inner.trim()}`);
  s = s.replace(/_([0-9aeijnx])/g, (_, ch: string) => SUBSCRIPT_MAP[ch] ?? `_${ch}`);

  // Collapse excess whitespace while preserving operators
  return s.replace(/\s+/g, ' ').trim();
}

function looksLikeLatexMath(inner: string): boolean {
  const trimmed = inner.trim();
  if (!trimmed) return false;
  // Avoid matching currency expressions like "$100" or "$4.5M"
  if (/^\d[\d,._]*(?:\s*(?:k|m|b|t|million|billion|thousand|usd|eur|gbp|%))?$/i.test(trimmed)) {
    return false;
  }
  // If inner begins cleanly with a currency value followed by prose (e.g. "$100 and $200"), skip
  if (/^\d[\d,._]*\s+(?:and|to|or|for|per|million|billion)\b/i.test(trimmed)) {
    return false;
  }
  return /[\\^_=<>]|\bO\s*\(|\bTheta\s*\(|\bOmega\s*\(/.test(trimmed);
}

/**
 * Replaces inline/display `$ ... $` LaTeX expressions with readable Unicode notation
 * while leaving currency literals (e.g., `$100`, `$4.5M`) untouched.
 */
export function formatInlineMath(text: string): string {
  if (!text || !text.includes('$')) return text;

  // Handle display math $$...$$ first
  let out = text.replace(/\$\$([^\n$]{1,200}?)\$\$/g, (match, inner: string) => {
    if (!looksLikeLatexMath(inner)) return match;
    return convertLatexBody(inner);
  });

  // Handle inline math $...$
  out = out.replace(/(?<!\\)\$([^\n$]{1,140}?)\$(?!\d)/g, (match, inner: string) => {
    if (!looksLikeLatexMath(inner)) return match;
    return convertLatexBody(inner);
  });

  return out;
}

/**
 * Formats assistant research Markdown outside fenced/inline code blocks:
 * - Converts inline LaTeX math into crisp Unicode typography
 * - Normalizes `[11]` and `[3, 4]` citations into clickable `[cite:N]` inline tokens
 * - Normalizes `[Report A: Section]` / `[Report B: Section]` into `[cite-label:...]` tokens
 */
export function formatChatMarkdown(raw: string): string {
  if (!raw) return '';
  const parts = raw.split(/(```[\s\S]*?```|`[^`\n]*`)/g);
  return parts
    .map((segment, idx) => {
      if (idx % 2 === 1) return segment;
      let s = formatInlineMath(segment);
      s = s.replace(/\[(\d+(?:\s*,\s*\d+)*)\](?!\()/g, (_, group: string) =>
        group
          .split(',')
          .map((n) => `\`[cite:${n.trim()}]\``)
          .join(' ')
      );
      s = s.replace(/\[(Report [AB]:\s*[^\]\n]+)\](?!\()/g, (_, label: string) =>
        `\`[cite-label:${label.trim().replace(/`/g, "'")}]\``
      );
      return s;
    })
    .join('');
}

/**
 * Extracts unique 1-based citation numbers in order of first appearance, ignoring code blocks.
 */
export function extractCitedNumbers(raw: string): number[] {
  if (!raw) return [];
  const seen = new Set<number>();
  const ordered: number[] = [];
  const parts = raw.split(/(```[\s\S]*?```|`[^`\n]*`)/g);
  for (let i = 0; i < parts.length; i++) {
    if (i % 2 === 1) continue;
    const regex = /\[(\d+(?:\s*,\s*\d+)*)\](?!\()/g;
    let match: RegExpExecArray | null;
    while ((match = regex.exec(parts[i])) !== null) {
      for (const token of match[1].split(',')) {
        const num = Number(token.trim());
        if (Number.isInteger(num) && num > 0 && !seen.has(num)) {
          seen.add(num);
          ordered.push(num);
        }
      }
    }
  }
  return ordered;
}

function extractNodeText(node: ReactNode): string {
  if (node == null || typeof node === 'boolean') return '';
  if (typeof node === 'string' || typeof node === 'number') return String(node);
  if (Array.isArray(node)) return node.map(extractNodeText).join('');
  if (React.isValidElement(node)) {
    return extractNodeText((node.props as { children?: ReactNode })?.children);
  }
  return '';
}

function CodeBlock({ children }: { children?: ReactNode }) {
  const [copied, setCopied] = useState(false);

  const firstChild = React.Children.toArray(children).find((c) => React.isValidElement(c)) as
    | React.ReactElement<{ className?: string; children?: ReactNode }>
    | undefined;
  const rawClass = firstChild?.props?.className || '';
  const langMatch = /language-([a-zA-Z0-9_-]+)/.exec(rawClass);
  const lang = langMatch ? langMatch[1] : 'code';
  const codeText = useMemo(() => extractNodeText(children).replace(/\n$/, ''), [children]);

  const handleCopy = () => {
    if (!codeText) return;
    navigator.clipboard?.writeText(codeText).catch(() => {});
    setCopied(true);
    setTimeout(() => setCopied(false), 1800);
  };

  return (
    <div className="my-4 overflow-hidden rounded-xl border border-[#262624] bg-[#0B0B0A]">
      <div className="flex items-center justify-between border-b border-[#222220] bg-[#141413] px-3.5 py-1.5 text-[11px] font-mono text-[#9C9A94]">
        <span className="lowercase">{lang}</span>
        <button
          type="button"
          onClick={handleCopy}
          className="inline-flex cursor-pointer items-center gap-1 rounded px-1.5 py-0.5 text-[11px] text-[#9C9A94] transition-colors hover:bg-white/[0.06] hover:text-[#F4F3EF]"
        >
          {copied ? <Check className="h-3 w-3 text-emerald-400" /> : <Copy className="h-3 w-3" />}
          <span>{copied ? 'Copied' : 'Copy'}</span>
        </button>
      </div>
      <pre className="overflow-x-auto p-4 font-mono text-[13px] leading-relaxed text-[#ECEBE6] [&_code]:!rounded-none [&_code]:!border-0 [&_code]:!bg-transparent [&_code]:!p-0 [&_code]:!text-inherit">
        {children}
      </pre>
    </div>
  );
}

function getSourceDomain(url?: string | null, publisher?: string | null): string {
  if (url) {
    try {
      return new URL(url).hostname.replace(/^www\./, '');
    } catch {
      /* ignore invalid url */
    }
  }
  return publisher || 'Source';
}

export interface MessageContentProps {
  content: string;
  onCite?: (n: number) => void;
  sources?: SourceRef[];
  compact?: boolean;
}

export function MessageContent({ content, onCite, sources, compact = false }: MessageContentProps) {
  const formatted = useMemo(() => formatChatMarkdown(content), [content]);

  return (
    <div className="quest-chat-markdown max-w-none text-[#DFDDD7]">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          h1({ children }) {
            return (
              <h1
                className={cn(
                  'font-serif font-semibold tracking-tight text-[#F4F3EF] border-b border-[#262624] pb-2 first:mt-0',
                  compact ? 'mt-4 mb-2.5 text-[17px]' : 'mt-6 mb-3 text-[21px]'
                )}
              >
                {children}
              </h1>
            );
          },
          h2({ children }) {
            return (
              <h2
                className={cn(
                  'font-serif font-semibold tracking-tight text-[#F4F3EF] border-b border-[#262624]/80 pb-1.5 first:mt-0',
                  compact ? 'mt-4 mb-2 text-[15.5px]' : 'mt-6 mb-2.5 text-[18px]'
                )}
              >
                {children}
              </h2>
            );
          },
          h3({ children }) {
            return (
              <h3
                className={cn(
                  'flex items-center gap-2 font-semibold tracking-[-0.01em] text-[#F4F3EF] first:mt-0',
                  compact ? 'mt-3.5 mb-1.5 text-[14px]' : 'mt-5 mb-2 text-[15.5px]'
                )}
              >
                <span className="h-3.5 w-[3px] shrink-0 rounded-full bg-[#D97706]/85" aria-hidden="true" />
                <span>{children}</span>
              </h3>
            );
          },
          h4({ children }) {
            return (
              <h4
                className={cn(
                  'font-semibold text-[#E8E6DF] first:mt-0',
                  compact ? 'mt-3 mb-1 text-[13px]' : 'mt-4 mb-1.5 text-[14px]'
                )}
              >
                {children}
              </h4>
            );
          },
          p({ children }) {
            return (
              <p
                className={cn(
                  'my-3 first:mt-0 last:mb-0 text-[#DFDDD7]',
                  compact ? 'text-[13.5px] leading-[1.7]' : 'text-[15px] leading-[1.78]'
                )}
              >
                {children}
              </p>
            );
          },
          strong({ children }) {
            return <strong className="font-semibold text-[#FAF9F5]">{children}</strong>;
          },
          em({ children }) {
            return <em className="italic text-[#ECEAE4]">{children}</em>;
          },
          blockquote({ children }) {
            return (
              <blockquote
                className={cn(
                  'my-4 rounded-r-xl border-l-2 border-[#D97706] bg-[#161614] px-4 py-3 text-[#F4F3EF] [&>p]:my-0 [&>p]:text-[#F4F3EF]',
                  compact && 'my-3 px-3.5 py-2.5'
                )}
              >
                {children}
              </blockquote>
            );
          },
          ul({ children }) {
            return (
              <ul className="my-3.5 list-disc space-y-2 pl-5 marker:text-[#9C9A94]">
                {children}
              </ul>
            );
          },
          ol({ children }) {
            return (
              <ol className="my-3.5 list-decimal space-y-2 pl-5 marker:font-mono marker:text-[12.5px] marker:text-[#9C9A94]">
                {children}
              </ol>
            );
          },
          li({ children }) {
            return (
              <li
                className={cn(
                  'pl-1 text-[#DFDDD7]',
                  compact ? 'text-[13.5px] leading-[1.65]' : 'text-[15px] leading-[1.72]'
                )}
              >
                {children}
              </li>
            );
          },
          table({ children }) {
            return (
              <div className="my-5 overflow-x-auto rounded-xl border border-[#262624] bg-[#131312]">
                <table className="w-full border-collapse text-left text-[13.5px]">
                  {children}
                </table>
              </div>
            );
          },
          thead({ children }) {
            return <thead className="border-b border-[#262624] bg-[#1B1B19]">{children}</thead>;
          },
          th({ children }) {
            return (
              <th className="whitespace-nowrap px-4 py-3 align-top text-[11.5px] font-semibold uppercase tracking-[0.04em] text-[#D8D6CF]">
                {children}
              </th>
            );
          },
          tbody({ children }) {
            return <tbody className="divide-y divide-[#222220]">{children}</tbody>;
          },
          tr({ children }) {
            return <tr className="transition-colors hover:bg-white/[0.025]">{children}</tr>;
          },
          td({ children }) {
            return (
              <td className="px-4 py-3 align-top leading-[1.6] text-[#DCDAD3]">
                {children}
              </td>
            );
          },
          hr() {
            return <hr className="my-6 border-0 border-t border-[#262624]" />;
          },
          a({ href, children, ...props }) {
            return (
              <a
                href={href}
                target="_blank"
                rel="noreferrer noopener"
                className="text-[#F4F3EF] underline decoration-[#D97706]/60 underline-offset-4 transition-colors hover:decoration-[#D97706]"
                {...props}
              >
                {children}
              </a>
            );
          },
          pre({ children }) {
            return <CodeBlock>{children}</CodeBlock>;
          },
          code({ className, children, ...props }) {
            const text = String(children ?? '');
            const citeMatch = !className ? /^\[cite:(\d+)\]$/.exec(text) : null;
            if (citeMatch) {
              const num = Number(citeMatch[1]);
              const matchedSource = sources && num > 0 ? sources[num - 1] : undefined;
              const tooltip = matchedSource
                ? `[${num}] ${matchedSource.title || getSourceDomain(matchedSource.url, matchedSource.publisher)}`
                : `Inspect source [${num}]`;
              return (
                <button
                  type="button"
                  onClick={() => onCite?.(num)}
                  title={tooltip}
                  className="mx-0.5 inline-flex cursor-pointer items-center justify-center rounded-md border border-white/[0.12] bg-white/[0.08] px-1.5 py-[1px] align-baseline font-mono text-[11px] font-medium text-[#F4F3EF] transition-colors hover:border-[#D97706]/50 hover:bg-[#D97706]/25"
                >
                  {num}
                </button>
              );
            }

            const labelMatch = !className ? /^\[cite-label:(.+)\]$/.exec(text) : null;
            if (labelMatch) {
              return (
                <span className="mx-0.5 inline-flex max-w-full break-words items-center rounded border border-[#D97706]/30 bg-[#D97706]/12 px-1.5 py-[1px] font-mono text-[11px] text-[#F2B86B]">
                  {labelMatch[1]}
                </span>
              );
            }

            if (!className && !text.includes('\n')) {
              return (
                <code
                  className="rounded-md border border-white/[0.08] bg-white/[0.07] px-1.5 py-0.5 font-mono text-[13px] text-[#F4F3EF]"
                  {...props}
                >
                  {children}
                </code>
              );
            }

            return (
              <code className={className} {...props}>
                {children}
              </code>
            );
          },
        }}
      >
        {formatted}
      </ReactMarkdown>
    </div>
  );
}

export interface ChatGptResearchTurnProps {
  content: string;
  sources?: SourceRef[];
  onCite?: (n: number) => void;
  provenanceLabel?: string;
  compact?: boolean;
  footerExtra?: ReactNode;
}

export function ChatGptResearchTurn({
  content,
  sources,
  onCite,
  provenanceLabel = 'Extracted from research report',
  compact = false,
  footerExtra,
}: ChatGptResearchTurnProps) {
  const [copied, setCopied] = useState(false);

  const citedSources = useMemo(() => {
    if (!sources || sources.length === 0) return [];
    const nums = extractCitedNumbers(content);
    return nums
      .map((num) => ({ num, source: sources[num - 1] }))
      .filter((entry): entry is { num: number; source: SourceRef } => Boolean(entry.source));
  }, [content, sources]);

  const handleCopy = () => {
    navigator.clipboard?.writeText(content).catch(() => {});
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  return (
    <article className="w-full space-y-3">
      {/* Assistant identity + research provenance row */}
      <div className="flex flex-wrap items-center gap-2.5">
        <span
          aria-hidden="true"
          className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-full border border-[#2F2F2C] bg-[#181817] font-serif text-[12px] font-semibold text-[#F4F3EF]"
        >
          Q
        </span>
        <span className="text-[13px] font-medium text-[#F4F3EF]">Quest Research</span>
        <span className="inline-flex items-center gap-1.5 rounded-full border border-[#D97706]/25 bg-[#D97706]/10 px-2.5 py-0.5 text-[11px] font-medium text-[#E5B87A]">
          <BookOpen className="h-3 w-3 text-[#D97706]" strokeWidth={1.75} />
          <span>{provenanceLabel}</span>
        </span>
      </div>

      {/* Main ChatGPT reading column */}
      <div className={cn(compact ? 'pl-0 sm:pl-8' : 'pl-0 sm:pl-8.5')}>
        <MessageContent content={content} sources={sources} onCite={onCite} compact={compact} />

        {/* Matched sources referenced in this turn */}
        {citedSources.length > 0 && (
          <div className="mt-4 border-t border-[#262624] pt-3">
            <div className="mb-2 text-[11px] font-medium uppercase tracking-[0.06em] text-[#9C9A94]">
              Cited from this investigation
            </div>
            <div className="flex flex-wrap gap-1.5">
              {citedSources.map(({ num, source }) => {
                const domain = getSourceDomain(source.url, source.publisher);
                const label = source.title ? `${domain} · ${source.title}` : domain;
                return (
                  <div
                    key={`${num}-${source.id || domain}`}
                    className="inline-flex max-w-full items-center overflow-hidden rounded-lg border border-[#262624] bg-[#151514] text-[11.5px] transition-colors hover:border-[#3A3A37]"
                  >
                    <button
                      type="button"
                      onClick={() => onCite?.(num)}
                      title={source.title || domain}
                      className="inline-flex max-w-[260px] cursor-pointer items-center gap-1.5 px-2.5 py-1 text-left text-[#DFDDD7] transition-colors hover:text-[#F4F3EF]"
                    >
                      <span className="font-mono text-[10.5px] font-semibold text-[#D97706]">[{num}]</span>
                      <span className="truncate">{label}</span>
                    </button>
                    {source.url && (
                      <a
                        href={source.url}
                        target="_blank"
                        rel="noreferrer noopener"
                        aria-label={`Open external source [${num}]`}
                        className="inline-flex items-center border-l border-[#262624] px-2 py-1 text-[#9C9A94] transition-colors hover:bg-white/[0.04] hover:text-[#F4F3EF]"
                      >
                        <ExternalLink className="h-3 w-3" />
                      </a>
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {footerExtra}

        {/* Quiet ChatGPT-style action row */}
        <div className="mt-3 flex items-center gap-3 pt-1 text-[11.5px] text-[#9C9A94]">
          <button
            type="button"
            onClick={handleCopy}
            className="inline-flex cursor-pointer items-center gap-1.5 rounded-md px-2 py-1 transition-colors hover:bg-white/[0.06] hover:text-[#F4F3EF]"
          >
            {copied ? <Check className="h-3.5 w-3.5 text-emerald-400" /> : <Copy className="h-3.5 w-3.5" />}
            <span>{copied ? 'Copied' : 'Copy answer'}</span>
          </button>
          {citedSources.length > 0 && (
            <span className="font-mono text-[11px] text-[#7E7C77]">
              {citedSources.length} source{citedSources.length === 1 ? '' : 's'} cited
            </span>
          )}
        </div>
      </div>
    </article>
  );
}
