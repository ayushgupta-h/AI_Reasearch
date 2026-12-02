/**
 * Section 4 — DocumentAnalyzerSection (Warm Editorial Split-View)
 * Clean typography-led step selector without nested borders, glowing beams, or fake score rings.
 */

import React, { useState } from 'react';
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion';
import { FileText } from 'lucide-react';

const ANALYZER_STEPS = [
  {
    id: 0,
    title: 'Upload your files',
    desc: 'Attach PDF, DOCX, CSV, or Markdown files right from the search bar. Quest indexes them down to the page and table level.',
    docLabel: 'battery_benchmark_2026.pdf · 38 pages',
    location: 'Page 12 · Table 3',
    excerpt:
      'Sulfide-based solid electrolytes demonstrated 410 Wh/kg cell-level energy density at 25°C under 1.2 MPa stack pressure across three independent pilot runs.',
    verification: 'Indexed by page & table cell for direct citation.',
  },
  {
    id: 1,
    title: 'Extract hard data',
    desc: 'Pulls out quantitative figures, dates, and methodology caveats instead of flattening your file into a generic summary.',
    docLabel: 'battery_benchmark_2026.pdf · Extracted figures',
    location: 'Page 24 · Section 4.2',
    excerpt:
      'Thermal runaway onset temperature rose by +68°C compared against baseline NMC-811 liquid electrolyte packs tested under identical nail-penetration conditions.',
    verification: 'Preserves test conditions, sample counts, and unit ranges.',
  },
  {
    id: 2,
    title: 'Cross-check claims',
    desc: 'Benchmarks statements in your document against live web sources and peer-reviewed papers before drafting the final report.',
    docLabel: 'Cross-source benchmark audit',
    location: 'Document vs. OpenAlex & ScienceDirect',
    excerpt:
      'Consistent with cycle-life measurements in Joule (2025), while cold-temperature discharge below -15°C shows a 9% gap versus two OEM fleet disclosures.',
    verification: 'Agreement and methodological caveats surfaced alongside your file.',
  },
];

export function DocumentAnalyzerSection() {
  const [activeStage, setActiveStage] = useState(0);
  const prefersReduced = useReducedMotion();
  const current = ANALYZER_STEPS[activeStage];

  return (
    <section
      id="analyzer"
      className="border-t border-[#262624] bg-[#0F0F0E] px-6 py-24 sm:py-28 md:px-12"
    >
      <div className="mx-auto grid max-w-7xl items-center gap-12 lg:grid-cols-12 lg:gap-14">
        {/* Left: Interactive Step Selector (No double-nested borders) */}
        <div className="lg:col-span-6">
          <h2 className="font-serif text-[clamp(1.85rem,3.4vw,2.85rem)] font-medium leading-[1.12] tracking-[-0.02em] text-[#F4F3EF]">
            Audit your own PDFs against live literature.
          </h2>

          <div className="mt-8 divide-y divide-[#262624] border-y border-[#262624]">
            {ANALYZER_STEPS.map((step, idx) => {
              const active = activeStage === idx;
              return (
                <button
                  key={step.title}
                  type="button"
                  onClick={() => setActiveStage(idx)}
                  className={`relative block w-full cursor-pointer py-5 pr-4 pl-5 text-left transition-colors duration-200 ${
                    active ? 'bg-white/[0.03]' : 'hover:bg-white/[0.015]'
                  }`}
                >
                  {active && (
                    <motion.span
                      layoutId="analyzer-active-bar"
                      transition={{ type: 'spring', stiffness: 300, damping: 30 }}
                      className="absolute top-3 bottom-3 left-0 w-[2px] rounded-full bg-[#D97706]"
                    />
                  )}
                  <h3
                    className={`font-serif text-[20px] font-medium transition-colors ${
                      active ? 'text-[#F4F3EF]' : 'text-[#C7C5BF]'
                    }`}
                  >
                    {step.title}
                  </h3>
                  <p className="mt-2 text-[14px] leading-relaxed text-[#9C9A94]">
                    {step.desc}
                  </p>
                </button>
              );
            })}
          </div>
        </div>

        {/* Right: Single Clean Passage Preview Frame (zero nested inner boxes) */}
        <div className="lg:col-span-6">
          <div className="rounded-xl border border-[#262624] bg-[#171716] p-6 sm:p-8">
            <div className="flex items-center justify-between gap-3 border-b border-[#262624] pb-4">
              <div className="flex items-center gap-2.5 text-[13px] font-medium text-[#F4F3EF]">
                <FileText className="h-4 w-4 text-[#D97706]" strokeWidth={1.5} />
                <span>{current.docLabel}</span>
              </div>
              <span className="font-mono text-[11.5px] text-[#9C9A94]">
                {current.location}
              </span>
            </div>

            <AnimatePresence mode="wait">
              <motion.div
                key={current.id}
                initial={prefersReduced ? undefined : { opacity: 0, y: 10 }}
                animate={prefersReduced ? undefined : { opacity: 1, y: 0 }}
                exit={prefersReduced ? undefined : { opacity: 0, y: -8 }}
                transition={{ duration: 0.24, ease: [0.22, 1, 0.36, 1] }}
                className="pt-6"
              >
                <blockquote className="border-l-2 border-[#D97706] pl-4 font-serif text-[18px] leading-relaxed text-[#F4F3EF]">
                  &ldquo;{current.excerpt}&rdquo;
                </blockquote>
                <p className="mt-6 border-t border-[#262624] pt-4 text-[13.5px] text-[#9C9A94]">
                  {current.verification}
                </p>
              </motion.div>
            </AnimatePresence>
          </div>
        </div>
      </div>
    </section>
  );
}
