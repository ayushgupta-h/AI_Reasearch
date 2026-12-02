/**
 * Section 6 — SynthesisAndFollowUpSection (Copy #5 Synthesis Studio + Copy #6 Follow-Up Chat)
 * Asymmetric Warm Editorial layout pairing interactive export formats with grounded Q&A.
 */

import React, { useState } from 'react';
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion';

type ExportFmt = 'pdf' | 'docx' | 'markdown';

const EXPORT_FORMATS: Record<ExportFmt, { label: string; title: string; detail: string; sample: string }> = {
  pdf: {
    label: 'PDF',
    title: 'Executive PDF dossier',
    detail: 'Typeset typography, structured comparison tables, and clickable source footnotes.',
    sample: '14 pages · Numbered bibliography linked directly to retrieved web & DOI records.',
  },
  docx: {
    label: 'Word DOCX',
    title: 'Editable Word manuscript',
    detail: 'Native Word heading hierarchy, clean data tables, and formatted claim endnotes.',
    sample: 'Ready for team review, redlines, and legal or scientific committee circulation.',
  },
  markdown: {
    label: 'Markdown',
    title: 'GitHub-flavored Markdown',
    detail: 'Clean plain-text sections, tables, and portable reference links for docs or repos.',
    sample: 'Zero proprietary lock-in—copy directly into Notion, Obsidian, or Git repositories.',
  },
};

const FOLLOWUP_QUESTIONS = [
  {
    id: 0,
    label: 'Cost crossover',
    question: 'What drives the unit-cost crossover between LFP and solid-state by 2028?',
    answer:
      'Separator manufacturing yield for sulfide electrolytes trails liquid lines today [4, 11]. Dry-electrode coating cuts solvent recovery capital cost once plants scale above 18 GWh annually [19].',
    refs: '[4] Argonne GREET Cost Model · [11] BNEF Battery Survey · [19] Fraunhofer ISI',
  },
  {
    id: 1,
    label: 'Conflicting trials',
    question: 'Which studies disagreed on cold-weather discharge retention?',
    answer:
      'Two 2025 OEM fleet disclosures reported a 14% drop at -20°C without pre-heating [7], while doped halide bench cells retained 89% under 2C load [14]. Both conditions are separated in Section 3.',
    refs: '[7] SAE Cold Thermal Trial · [14] Joule Halide Benchmark',
  },
  {
    id: 2,
    label: 'Procurement summary',
    question: 'Summarize the procurement takeaway in two sentences.',
    answer:
      'Standardize high-volume fleets on LFP through 2027 given proven cycle life and raw-material stability [2, 9]. Reserve solid-state allocations for weight-constrained aviation and flagship trims [16].',
    refs: '[2] IEA EV Outlook · [9] Nature Materials · [16] NREL Storage Brief',
  },
];

export function SynthesisAndFollowUpSection() {
  const [fmt, setFmt] = useState<ExportFmt>('pdf');
  const [activeQa, setActiveQa] = useState(0);
  const prefersReduced = useReducedMotion();

  const currentExport = EXPORT_FORMATS[fmt];
  const currentQa = FOLLOWUP_QUESTIONS[activeQa];

  return (
    <section
      id="studio"
      className="border-t border-[#262624] bg-[#0F0F0E] px-6 py-24 sm:py-28 md:px-12"
    >
      <div className="mx-auto max-w-7xl space-y-20">
        {/* Part A: Synthesis & Critic Loop */}
        <div className="grid items-start gap-10 lg:grid-cols-12 lg:gap-14">
          <div className="lg:col-span-5">
            <h2 className="font-serif text-[clamp(1.85rem,3.4vw,2.85rem)] font-medium leading-[1.12] tracking-[-0.02em] text-[#F4F3EF]">
              Audited before you ever read it.
            </h2>
            <p className="mt-4 text-[15px] leading-relaxed text-[#9C9A94]">
              A built-in critic pass checks the draft for unsupported claims and
              contradictions, sending it back for revision until the citations hold up.
              Export to PDF, Word, or Markdown in one click.
            </p>
          </div>

          <div className="rounded-xl border border-[#262624] bg-[#171716] p-6 sm:p-8 lg:col-span-7">
            <div className="flex items-center gap-6 border-b border-[#262624]">
              {(['pdf', 'docx', 'markdown'] as ExportFmt[]).map((item) => {
                const active = fmt === item;
                return (
                  <button
                    key={item}
                    type="button"
                    onClick={() => setFmt(item)}
                    className={`relative cursor-pointer pb-3 font-sans text-[13.5px] font-medium transition-colors ${
                      active ? 'text-[#F4F3EF]' : 'text-[#9C9A94] hover:text-[#F4F3EF]'
                    }`}
                  >
                    {EXPORT_FORMATS[item].label}
                    {active && (
                      <motion.span
                        layoutId="export-tab-underline"
                        transition={{ type: 'spring', stiffness: 320, damping: 32 }}
                        className="absolute inset-x-0 bottom-0 h-[1.5px] bg-[#D97706]"
                      />
                    )}
                  </button>
                );
              })}
            </div>

            <AnimatePresence mode="wait">
              <motion.div
                key={fmt}
                initial={prefersReduced ? undefined : { opacity: 0, y: 8 }}
                animate={prefersReduced ? undefined : { opacity: 1, y: 0 }}
                exit={prefersReduced ? undefined : { opacity: 0, y: -8 }}
                transition={{ duration: 0.22, ease: [0.22, 1, 0.36, 1] }}
                className="pt-6"
              >
                <h3 className="font-serif text-[22px] font-medium text-[#F4F3EF]">
                  {currentExport.title}
                </h3>
                <p className="mt-2 text-[14.5px] leading-relaxed text-[#C7C5BF]">
                  {currentExport.detail}
                </p>
                <p className="mt-5 border-t border-[#262624] pt-4 text-[13.5px] text-[#9C9A94]">
                  {currentExport.sample}
                </p>
              </motion.div>
            </AnimatePresence>
          </div>
        </div>

        {/* Part B: Follow-Up Chat */}
        <div
          id="assistant"
          className="grid items-start gap-10 border-t border-[#262624] pt-20 lg:grid-cols-12 lg:gap-14"
        >
          <div className="lg:col-span-5">
            <h2 className="font-serif text-[clamp(1.85rem,3.4vw,2.85rem)] font-medium leading-[1.12] tracking-[-0.02em] text-[#F4F3EF]">
              Keep questioning the report.
            </h2>
            <p className="mt-4 text-[15px] leading-relaxed text-[#9C9A94]">
              Every completed run stays indexed in your session. Ask follow-up questions,
              compare numbers, or dig into conflicting studies—with inline citations pulled
              from the same evidence pool.
            </p>

            <div className="mt-6 flex flex-wrap gap-2">
              {FOLLOWUP_QUESTIONS.map((item) => {
                const active = activeQa === item.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => setActiveQa(item.id)}
                    className={`cursor-pointer rounded-full px-3.5 py-1.5 font-sans text-[13px] font-medium transition-colors ${
                      active
                        ? 'bg-[#F4F3EF] text-[#0F0F0E]'
                        : 'bg-white/[0.04] text-[#9C9A94] hover:bg-white/[0.08] hover:text-[#F4F3EF]'
                    }`}
                  >
                    {item.label}
                  </button>
                );
              })}
            </div>
          </div>

          <div className="rounded-xl border border-[#262624] bg-[#171716] p-6 sm:p-8 lg:col-span-7">
            <AnimatePresence mode="wait">
              <motion.div
                key={currentQa.id}
                initial={prefersReduced ? undefined : { opacity: 0, y: 10 }}
                animate={prefersReduced ? undefined : { opacity: 1, y: 0 }}
                exit={prefersReduced ? undefined : { opacity: 0, y: -8 }}
                transition={{ duration: 0.24, ease: [0.22, 1, 0.36, 1] }}
                className="space-y-5"
              >
                <div className="flex justify-end">
                  <p className="max-w-[85%] rounded-2xl bg-[#262624] px-4 py-2.5 text-[14px] leading-relaxed text-[#F4F3EF]">
                    {currentQa.question}
                  </p>
                </div>

                <div className="rounded-xl bg-white/[0.03] p-5">
                  <p className="text-[14.5px] leading-relaxed text-[#F4F3EF]">
                    {currentQa.answer}
                  </p>
                  <p className="mt-4 border-t border-[#262624] pt-3 font-mono text-[12px] text-[#9C9A94]">
                    {currentQa.refs}
                  </p>
                </div>
              </motion.div>
            </AnimatePresence>
          </div>
        </div>
      </div>
    </section>
  );
}
