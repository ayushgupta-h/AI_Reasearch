import type {
  ComparisonDifference,
  ComparisonDimension,
  ComparisonEvidence,
} from '../api/types';

export type GeneralCategoryId =
  | 'overview_scope'
  | 'key_similarities'
  | 'key_differences'
  | 'evidence_depth'
  | 'bottom_line';

export const GENERAL_CATEGORIES: ReadonlyArray<{
  id: GeneralCategoryId;
  label: string;
}> = [
  { id: 'overview_scope', label: 'Overview & Scope' },
  { id: 'key_similarities', label: 'Key Similarities' },
  { id: 'key_differences', label: 'Key Differences' },
  { id: 'evidence_depth', label: 'Evidence & Methodology' },
  { id: 'bottom_line', label: 'Key Takeaways & Bottom Line' },
];

const GENERAL_CATEGORY_IDS = new Set<string>(GENERAL_CATEGORIES.map((c) => c.id));

export interface NormalizedComparisonSection {
  id: GeneralCategoryId;
  title: string;
  verdict: string;
  reportA: string;
  reportB: string;
  evidenceA: ComparisonEvidence[];
  evidenceB: ComparisonEvidence[];
}

export function cleanComparisonText(raw?: string | null): string {
  if (!raw || typeof raw !== 'string') return '';
  let text = raw.replace(/\r\n?/g, '\n');

  // Remove raw PDF page dividers and isolated 1-3 digit page numbers
  text = text.replace(/(?:^|\n)\s*-{2,}\s*Page\s*\d+\s*-{2,}\s*(?=\n|$)/gi, '\n');
  text = text.replace(/(?:^|\n)\s*\d{1,3}\s*(?=\n|$)/g, '\n');

  // Strip generic comparison boilerplate sentences
  text = text.replace(
    /^\s*Comparative evaluation across .+?\.\s*Both reports provide independent findings\.?\s*$/gim,
    ''
  );

  text = text.replace(/[ \t]+\n/g, '\n').replace(/\n{3,}/g, '\n\n').trim();
  return text;
}

export function isEmptyPlaceholder(raw?: string | null): boolean {
  const cleaned = cleanComparisonText(raw).toLowerCase();
  if (!cleaned) return true;
  if (
    /^(?:not specified(?: in report [ab])?\.?|none(?: reported| specified)?\.?|n\/a\.?|—|-)$/i.test(
      cleaned
    )
  ) {
    return true;
  }
  return cleaned.length < 4;
}

function cleanEvidenceList(list?: ComparisonEvidence[]): ComparisonEvidence[] {
  if (!Array.isArray(list)) return [];
  const seen = new Set<string>();
  const out: ComparisonEvidence[] = [];
  for (const item of list) {
    const passage = cleanComparisonText(item?.passage);
    if (!passage || isEmptyPlaceholder(passage)) continue;
    const key = passage.slice(0, 90).toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    out.push({
      passage,
      section: cleanComparisonText(item?.section) || 'Excerpt',
      page: item?.page ?? 1,
    });
  }
  return out;
}

function dedupeAppend(existing: string[], candidate: string, globalSeen?: Set<string>): void {
  const cleaned = cleanComparisonText(candidate);
  if (isEmptyPlaceholder(cleaned)) return;
  const sig = cleaned.replace(/\s+/g, ' ').slice(0, 110).toLowerCase();
  if (globalSeen?.has(sig)) return;
  if (existing.some((e) => e.replace(/\s+/g, ' ').slice(0, 110).toLowerCase() === sig)) return;
  globalSeen?.add(sig);
  existing.push(cleaned);
}

function mapLegacyDimToGeneral(dim: ComparisonDimension): GeneralCategoryId {
  const id = (dim.dimension_id || '').toLowerCase();
  if (id === 'objectives' || id === 'executive_summary' || id === 'scope') {
    return 'overview_scope';
  }
  if (id === 'methodology' || id === 'datasets' || id === 'evidence' || id === 'assumptions' || id === 'limitations' || id === 'references') {
    return 'evidence_depth';
  }
  if (id === 'conclusions' || id === 'recommendations') {
    return 'bottom_line';
  }
  if ((dim.status || '').toLowerCase() === 'agreement') {
    return 'key_similarities';
  }
  return 'key_differences';
}

export function normalizeComparisonSections(
  rawDims: ComparisonDimension[] = [],
  keyDifferences: ComparisonDifference[] = [],
  analysis?: Record<string, any>
): NormalizedComparisonSection[] {
  const usesGeneralSchema =
    rawDims.length > 0 && rawDims.every((d) => GENERAL_CATEGORY_IDS.has((d.dimension_id || '').toLowerCase()));

  if (usesGeneralSchema) {
    const byId = new Map<GeneralCategoryId, ComparisonDimension>();
    for (const d of rawDims) {
      byId.set(d.dimension_id.toLowerCase() as GeneralCategoryId, d);
    }

    const diffVerdicts = (keyDifferences || [])
      .filter((diff) => diff && diff.description)
      .map((diff) => {
        const parts = [`- **${diff.category || 'Difference'}:** ${cleanComparisonText(diff.description)}`];
        if (diff.explanation) parts.push(cleanComparisonText(diff.explanation));
        return parts.join(' — ');
      });

    return GENERAL_CATEGORIES.map(({ id, label }) => {
      const dim = byId.get(id);
      const reportA = cleanComparisonText(dim?.report_a_content);
      const reportB = cleanComparisonText(dim?.report_b_content);
      let verdict = cleanComparisonText(dim?.comparison_verdict);

      if (id === 'key_differences' && diffVerdicts.length > 0) {
        const extraBullets = diffVerdicts.filter(
          (line) => !verdict.toLowerCase().includes(line.slice(0, 32).toLowerCase())
        );
        if (extraBullets.length > 0) {
          verdict = verdict ? `${verdict}\n\n${extraBullets.join('\n')}` : extraBullets.join('\n');
        }
      }

      return {
        id,
        title: cleanComparisonText(dim?.title) || label,
        verdict,
        reportA: isEmptyPlaceholder(reportA) ? '' : reportA,
        reportB: isEmptyPlaceholder(reportB) ? '' : reportB,
        evidenceA: cleanEvidenceList(dim?.evidence_a),
        evidenceB: cleanEvidenceList(dim?.evidence_b),
      };
    }).filter((s) => Boolean(s.verdict || s.reportA || s.reportB));
  }

  // Legacy 13-dimension normalization: filter out empty/placeholder blocks,
  // deduplicate repeated boilerplate, and consolidate into the 5 general categories.
  const buckets = new Map<
    GeneralCategoryId,
    {
      verdicts: string[];
      aParts: string[];
      bParts: string[];
      evA: ComparisonEvidence[];
      evB: ComparisonEvidence[];
    }
  >();

  for (const { id } of GENERAL_CATEGORIES) {
    buckets.set(id, { verdicts: [], aParts: [], bParts: [], evA: [], evB: [] });
  }

  const seenGlobalA = new Set<string>();
  const seenGlobalB = new Set<string>();

  for (const dim of rawDims || []) {
    const cleanA = cleanComparisonText(dim.report_a_content);
    const cleanB = cleanComparisonText(dim.report_b_content);
    const cleanV = cleanComparisonText(dim.comparison_verdict);
    const hasA = !isEmptyPlaceholder(cleanA);
    const hasB = !isEmptyPlaceholder(cleanB);

    if (!hasA && !hasB && !cleanV) continue;

    const targetId = mapLegacyDimToGeneral(dim);
    const bucket = buckets.get(targetId)!;
    if (cleanV) dedupeAppend(bucket.verdicts, cleanV);
    if (hasA) dedupeAppend(bucket.aParts, cleanA, seenGlobalA);
    if (hasB) dedupeAppend(bucket.bParts, cleanB, seenGlobalB);
    bucket.evA.push(...cleanEvidenceList(dim.evidence_a));
    bucket.evB.push(...cleanEvidenceList(dim.evidence_b));
  }

  // Fold structured key_differences into Key Differences
  const diffBucket = buckets.get('key_differences')!;
  for (const diff of keyDifferences || []) {
    if (!diff?.description) continue;
    const lineParts = [`- **${diff.category || 'Difference'}:** ${cleanComparisonText(diff.description)}`];
    if (diff.explanation) lineParts.push(cleanComparisonText(diff.explanation));
    if (diff.resolution_notes) lineParts.push(`*Reconciliation:* ${cleanComparisonText(diff.resolution_notes)}`);
    dedupeAppend(diffBucket.verdicts, lineParts.join(' — '));
    if (diff.report_a_claim) dedupeAppend(diffBucket.aParts, diff.report_a_claim);
    if (diff.report_b_claim) dedupeAppend(diffBucket.bParts, diff.report_b_claim);
  }

  // Fold methodology_comparison & evidence_strength into Evidence & Methodology
  const evBucket = buckets.get('evidence_depth')!;
  const methMeta = analysis?.methodology_comparison;
  if (methMeta && typeof methMeta === 'object') {
    if (methMeta.comparison) dedupeAppend(evBucket.verdicts, methMeta.comparison);
    if (methMeta.report_a_method) dedupeAppend(evBucket.aParts, methMeta.report_a_method);
    if (methMeta.report_b_method) dedupeAppend(evBucket.bParts, methMeta.report_b_method);
  }
  const strengthMeta = analysis?.evidence_strength;
  if (strengthMeta && typeof strengthMeta === 'object') {
    if (strengthMeta.synthesis) dedupeAppend(evBucket.verdicts, strengthMeta.synthesis);
    if (strengthMeta.report_a_assessment) dedupeAppend(evBucket.aParts, strengthMeta.report_a_assessment);
    if (strengthMeta.report_b_assessment) dedupeAppend(evBucket.bParts, strengthMeta.report_b_assessment);
  }

  // Fold unresolved_questions into Key Takeaways & Bottom Line
  const bottomBucket = buckets.get('bottom_line')!;
  const openQs: unknown = analysis?.unresolved_questions;
  if (Array.isArray(openQs)) {
    const validQs = openQs
      .map((q) => cleanComparisonText(String(q || '')))
      .filter((q) => !isEmptyPlaceholder(q));
    if (validQs.length > 0) {
      bottomBucket.verdicts.push(validQs.map((q) => `- **Open question:** ${q}`).join('\n'));
    }
  }

  // Deduplicate evidence lists across merged legacy dimensions
  return GENERAL_CATEGORIES.map(({ id, label }) => {
    const b = buckets.get(id)!;
    return {
      id,
      title: label,
      verdict: b.verdicts.join('\n\n'),
      reportA: b.aParts.join('\n\n'),
      reportB: b.bParts.join('\n\n'),
      evidenceA: cleanEvidenceList(b.evA),
      evidenceB: cleanEvidenceList(b.evB),
    };
  }).filter((s) => Boolean(s.verdict || s.reportA || s.reportB));
}
