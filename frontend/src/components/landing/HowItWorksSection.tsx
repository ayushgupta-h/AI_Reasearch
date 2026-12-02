/**
 * Section 3 — HowItWorksSection (Consolidated Walkthrough)
 * Merges Live Execution Tracker and Evidence Matching into a single cohesive
 * editorial flow without double-nested borders or synthetic metrics.
 */

import React, { useRef } from 'react';
import { motion, useReducedMotion, useScroll, useSpring } from 'framer-motion';

const WALKTHROUGH_STEPS = [
  {
    num: '01',
    title: 'Decompose the question into targeted searches',
    desc: 'Quest breaks multi-part questions into focused sub-queries and routes them across web pages, academic indexes, and any reference documents you attached.',
  },
  {
    num: '02',
    title: 'Watch every source get gathered in real time',
    desc: 'Follow every step over live streaming updates—from query planning and parallel scraping across Firecrawl, OpenAlex, PubMed, and arXiv through content parsing.',
  },
  {
    num: '03',
    title: 'Match every claim back to its exact passage',
    desc: 'Click any statement in your report to inspect the underlying source, the exact quoted text, and whether other studies agree or conflict.',
  },
  {
    num: '04',
    title: 'Audit and revise before synthesis finishes',
    desc: 'A verification pass checks drafts against retrieved passages and flags gaps for revision before formatting the final report for PDF, Word, or Markdown export.',
  },
];

export function HowItWorksSection() {
  const listRef = useRef<HTMLDivElement>(null);
  const prefersReduced = useReducedMotion();

  const { scrollYProgress } = useScroll({
    target: listRef,
    offset: ['start 72%', 'end 55%'],
  });
  const lineProgress = useSpring(scrollYProgress, {
    stiffness: 120,
    damping: 28,
    restDelta: 0.001,
  });

  return (
    <section
      id="how-it-works"
      className="border-t border-[#262624] bg-[#0F0F0E] px-6 py-24 sm:py-28 md:px-12"
    >
      <div className="mx-auto grid max-w-7xl items-start gap-12 lg:grid-cols-12 lg:gap-16">
        {/* Left Sticky Lead Copy */}
        <div className="lg:sticky lg:top-28 lg:col-span-5">
          <p className="text-[13px] font-medium text-[#D97706]">How Quest works</p>
          <h2 className="mt-3 font-serif text-[clamp(1.85rem,3.4vw,2.85rem)] font-medium leading-[1.12] tracking-[-0.02em] text-[#F4F3EF]">
            Watch the research happen in real time.
          </h2>
          <p className="mt-4 text-[15px] leading-relaxed text-[#9C9A94]">
            Follow every step over live streaming updates—from query planning and parallel
            scraping to claim verification and final export.
          </p>

          <div className="mt-8 rounded-xl bg-white/[0.03] p-6">
            <h3 className="font-serif text-[20px] font-medium leading-snug text-[#F4F3EF]">
              Every claim links back to its exact passage.
            </h3>
            <p className="mt-2.5 text-[14px] leading-relaxed text-[#9C9A94]">
              Click any statement in your report to inspect the underlying source, the
              exact quoted text, and whether other studies agree.
            </p>
          </div>
        </div>

        {/* Right Editorial Step Timeline */}
        <div ref={listRef} className="relative pl-7 sm:pl-9 lg:col-span-7">
          <div
            aria-hidden="true"
            className="absolute top-2 bottom-2 left-0 w-px bg-[#262624]"
          />
          <motion.div
            aria-hidden="true"
            style={{ scaleY: prefersReduced ? 1 : lineProgress }}
            className="absolute top-2 bottom-2 left-0 w-px origin-top bg-[#D97706] will-change-transform"
          />

          <div className="divide-y divide-[#262624]">
            {WALKTHROUGH_STEPS.map((step, idx) => (
              <motion.div
                key={step.num}
                initial={prefersReduced ? undefined : { opacity: 0, y: 18 }}
                whileInView={prefersReduced ? undefined : { opacity: 1, y: 0 }}
                viewport={{ once: true, amount: 0.35 }}
                transition={{
                  duration: 0.5,
                  delay: idx * 0.05,
                  ease: [0.22, 1, 0.36, 1],
                }}
                className="py-8 first:pt-1 last:pb-1"
              >
                <span className="font-mono text-[12px] text-[#9C9A94]">{step.num}</span>
                <h3 className="mt-2 font-serif text-[22px] font-medium leading-snug text-[#F4F3EF]">
                  {step.title}
                </h3>
                <p className="mt-2.5 max-w-xl text-[14.5px] leading-relaxed text-[#9C9A94]">
                  {step.desc}
                </p>
              </motion.div>
            ))}
          </div>
        </div>
      </div>
    </section>
  );
}
