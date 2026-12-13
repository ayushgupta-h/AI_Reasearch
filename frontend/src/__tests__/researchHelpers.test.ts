import { describe, expect, it } from 'vitest';
import { deriveStages, findApprovalRequest, asList, normalizeSession } from '../pages/shared';
import { formatChatMarkdown, extractCitedNumbers } from '../components/ResearchChatMessage';
import { cleanComparisonText, normalizeComparisonSections } from '../lib/comparisonHelpers';
import { parseMarkdownToResearchReport } from '../lib/parseResearchReport';
import { sanitizeReportContent } from '../components/ReportViewer';
import type { ComparisonDimension } from '../api/types';
import type { SSEMessage } from '../lib/sse';

describe('research stream & normalization helpers', () => {
  it('derives stage statuses and canonical order from SSE events', () => {
    const events: SSEMessage[] = [
      { event: 'progress', data: { stage: 'search', status: 'active', detail: 'Searching arXiv' } },
      { event: 'progress', data: { stage: 'planner', status: 'completed', detail: 'Planning complete' } },
      { event: 'complete', data: { stage: 'complete' } },
    ];
    const stages = deriveStages(events);
    expect(stages.length).toBe(2);
    expect(stages.map((s) => s.key)).toEqual(['planner', 'search']);
    expect(stages[0].status).toBe('done');
    expect(stages[1].status).toBe('active');
  });

  it('extracts string planId when approval is requested', () => {
    const events: SSEMessage[] = [
      {
        event: 'progress',
        data: { stage: 'awaiting_approval', plan_id: 42, title: 'Plan v1' },
      },
    ];
    const req = findApprovalRequest(events);
    expect(req).not.toBeNull();
    expect(req?.planId).toBe('42');
  });

  it('normalizes session fields and counts', () => {
    const sess = normalizeSession({
      session_id: 's-1',
      topic: 'Quantum ML',
      sources: [{ title: 'A' }, { title: 'B' }],
      claims: [{ text: 'C1' }],
      saved_report_path: '/reports/r.md',
    });
    expect(sess.id).toBe('s-1');
    expect(sess.sources_count).toBe(2);
    expect(sess.claims_count).toBe(1);
    expect(sess.saved_report_path).toBe('/reports/r.md');
    expect(asList({ sessions: [sess] })).toHaveLength(1);
  });
});

describe('research chat markdown formatting & citation extraction', () => {
  it('converts inline LaTeX math to clean Unicode while preserving currency and code blocks', () => {
    const input = [
      'Quadratic complexity ($O(N^2)$) rises sharply ($\\approx 10^{3}$ ms) even above $100.',
      '',
      '```python',
      'cost = "$O(N^2)$"',
      'cite = [1, 2]',
      '```',
    ].join('\n');

    const formatted = formatChatMarkdown(input);
    expect(formatted).toContain('(O(N²))');
    expect(formatted).toContain('(≈ 10³ ms)');
    expect(formatted).toContain('above $100.');
    expect(formatted).toContain('cost = "$O(N^2)$"');
    expect(formatted).toContain('cite = [1, 2]');
  });

  it('normalizes single, multi-citation, and report provenance brackets without breaking Markdown links', () => {
    const input =
      'APC caches blocks [11], cuts prefill compute [3, 4], matches [Report A: Methods], and links [docs](https://example.com).';
    const formatted = formatChatMarkdown(input);

    expect(formatted).toContain('`[cite:11]`');
    expect(formatted).toContain('`[cite:3]` `[cite:4]`');
    expect(formatted).toContain('`[cite-label:Report A: Methods]`');
    expect(formatted).toContain('[docs](https://example.com)');
  });

  it('extracts unique citation numbers in order of first appearance outside code blocks', () => {
    const input = 'Point one [3, 4], point two [11], repeated [3], ignored `[99]` and [link](https://x.y).';
    expect(extractCitedNumbers(input)).toEqual([3, 4, 11]);
  });
});

describe('report comparison cleaning & general-category normalization', () => {
  it('strips PDF page dividers and comparison boilerplate', () => {
    const raw = [
      '--- Page 1 ---',
      '1',
      'GPT — A Comprehensive Review on Enabling Technologies.',
      'Comparative evaluation across Executive Summary. Both reports provide independent findings.',
    ].join('\n');

    const cleaned = cleanComparisonText(raw);
    expect(cleaned).not.toContain('--- Page 1 ---');
    expect(cleaned).not.toContain('Both reports provide independent findings');
    expect(cleaned).toContain('GPT — A Comprehensive Review on Enabling Technologies.');
  });

  it('consolidates legacy 13-dimension records into 5 minimal categories and drops empty placeholders', () => {
    const legacyDims: ComparisonDimension[] = [
      {
        dimension_id: 'executive_summary',
        title: 'Executive Summary',
        report_a_content: '--- Page 1 ---\nSurvey of GPT applications.',
        report_b_content: 'Technical analysis of decoder-only transformers.',
        comparison_verdict: 'Comparative evaluation across Executive Summary. Both reports provide independent findings.',
        status: 'partial_contradiction',
      },
      {
        dimension_id: 'datasets',
        title: 'Datasets, Sample Sizes & Population',
        report_a_content: 'Not specified in Report A.',
        report_b_content: 'Not specified in Report B.',
        comparison_verdict: 'Comparative evaluation across Datasets, Sample Sizes & Population. Both reports provide independent findings.',
        status: 'missing_information',
      },
      {
        dimension_id: 'methodology',
        title: 'Methodology & Research Design',
        report_a_content: 'Systematic literature survey.',
        report_b_content: 'Multi-stage primary verification pipeline.',
        comparison_verdict: 'Different evidence-gathering strategies.',
        status: 'methodological_difference',
      },
    ];

    const sections = normalizeComparisonSections(legacyDims, [
      {
        category: 'Scope Difference',
        severity: 'medium',
        description: 'Survey breadth vs. architectural depth.',
        report_a_claim: 'Maps cross-industry applications.',
        report_b_claim: 'Examines scaling laws and mechanistic interpretability.',
        explanation: 'Report A prioritizes breadth while Report B focuses on internals.',
        resolution_notes: 'Combine both perspectives.',
      },
    ]);

    expect(sections.map((s) => s.id)).toEqual(['overview_scope', 'key_differences', 'evidence_depth']);
    expect(sections[0].reportA).toBe('Survey of GPT applications.');
    expect(sections[0].verdict).toBe('');
    expect(sections[1].verdict).toContain('Scope Difference');
  });

  it('marks prior stages done, strips Rich box borders, and completes all stages when isDone is true', () => {
    const events: SSEMessage[] = [
      { event: 'progress', data: { stage: 'strategist', status: 'active', detail: '╭── Query Intake ──╮' } },
      { event: 'progress', data: { stage: 'search_engine', status: 'active', detail: '│ Querying OpenAlex │' } },
      { event: 'progress', data: { stage: 'exporter', status: 'active', detail: '───────────────────' } },
    ];

    const running = deriveStages(events, false);
    expect(running.map((s) => s.status)).toEqual(['done', 'done', 'active']);
    expect(running[0].detail).toBe('Query Intake');
    expect(running[1].detail).toBe('Querying OpenAlex');
    expect(running[2].detail).toBeUndefined();

    const finished = deriveStages(events, true);
    expect(finished.every((s) => s.status === 'done')).toBe(true);
  });
});

describe('research report parser & sanitizer freeze fixes', () => {
  it('parses reports containing multiple H1 headings inside section bodies without hanging', () => {
    const markdown = [
      '# tell me what is DNA and RNA',
      '',
      '## Key Findings',
      '',
      '# Illumina',
      'Sequencing platforms read DNA and RNA bases rapidly.',
      '',
      '# DNA and RNA Analysis Market Size',
      '- Clinical diagnostics adoption increased.',
      '1. Automated extraction workflows.',
      '---',
      'Additional paragraph after rule.',
    ].join('\n');

    const parsed = parseMarkdownToResearchReport({ topic: 'DNA and RNA', markdown });
    expect(parsed.title).toBe('tell me what is DNA and RNA');
    expect(parsed.sections).toHaveLength(1);
    const headings = parsed.sections[0].blocks
      .filter((b): b is { type: 'h3'; text: string } => typeof b !== 'string' && b.type === 'h3')
      .map((b) => b.text);
    expect(headings).toEqual(['Illumina', 'DNA and RNA Analysis Market Size']);
  });

  it('strips leading YAML frontmatter while keeping Markdown body between horizontal rules', () => {
    const raw = [
      '---',
      'title: "DNA and RNA"',
      'critic_score: 9/10',
      '---',
      '',
      '# DNA and RNA',
      '',
      'First section paragraph.',
      '',
      '---',
      '',
      'Important findings between two horizontal rules.',
      '',
      '---',
      '',
      'Final section paragraph.',
    ].join('\n');

    const cleaned = sanitizeReportContent(raw);
    expect(cleaned).not.toContain('critic_score: 9/10');
    expect(cleaned).toContain('Important findings between two horizontal rules.');
    expect(cleaned).toContain('Final section paragraph.');
  });
});
