/**
 * Section 7 — FinalCtaSection (Built for Rigor + Clean FAQ + Closing CTA + Footer)
 * Replaces fabricated testimonials and 2-letter avatar stacks with a direct 3-column
 * proof-of-rigor block, sentence-case FAQ, sample report link, and workspace launch CTA.
 */

import React, { useEffect, useState } from 'react';
import { motion, useReducedMotion } from 'framer-motion';
import { ArrowUp, ArrowUpRight, Plus } from 'lucide-react';
import { MotionButton } from '@/components/animations/MotionButton';

const RIGOR_POINTS = [
  {
    title: 'No invented DOIs',
    desc: 'Every citation is resolved against live APIs and scraped passages.',
  },
  {
    title: 'Contradictions surfaced, not hidden',
    desc: 'When two studies disagree, Quest flags the conflict instead of averaging it away.',
  },
  {
    title: 'Export-ready formatting',
    desc: 'Download clean PDFs, DOCX files, or Markdown with numbered bibliographies intact.',
  },
];

const FAQS = [
  {
    q: 'What is Quest?',
    a: 'Quest is a research workspace built around source verification. Instead of writing from memory, it plans searches, parses web and academic sources, matches each claim to a quoted passage, and checks citations before drafting the report.',
  },
  {
    q: 'How do Simple, Medium, and Deep modes work?',
    a: 'Simple mode gathers 15–20 sources for fast checks. Medium inspects 50–60 sources for balanced reviews. Deep fans out across 100–200 sources via Firecrawl and scholarly APIs for thorough literature audits.',
  },
  {
    q: 'How does claim verification work?',
    a: 'Every draft goes through a verification pass against the retrieved passages and bibliographies. Unsupported statements are sent back for revision, and conflicting studies are highlighted explicitly.',
  },
  {
    q: 'Can I attach my own files?',
    a: 'Yes. Attach PDF, DOCX, CSV, TXT, or Markdown files from the composer. Quest indexes them by page and table so claims inside your documents are cross-checked against live literature.',
  },
];

interface FinalCtaSectionProps {
  onLaunchWorkspace: () => void;
  onScrollTop: () => void;
}

export function FinalCtaSection({ onLaunchWorkspace, onScrollTop }: FinalCtaSectionProps) {
  const [openFaq, setOpenFaq] = useState<number | null>(0);
  const [showTop, setShowTop] = useState(false);
  const prefersReduced = useReducedMotion();

  useEffect(() => {
    const onScroll = () => setShowTop(window.scrollY > 700);
    window.addEventListener('scroll', onScroll, { passive: true });
    return () => window.removeEventListener('scroll', onScroll);
  }, []);

  return (
    <>
      {/* Built for Rigor Block (Copy #8) */}
      <section
        id="rigor"
        className="border-t border-[#262624] bg-[#0F0F0E] px-6 py-24 sm:py-28 md:px-12"
      >
        <div className="mx-auto max-w-7xl">
          <motion.h2
            initial={prefersReduced ? undefined : { opacity: 0, y: 16 }}
            whileInView={prefersReduced ? undefined : { opacity: 1, y: 0 }}
            viewport={{ once: true, amount: 0.3 }}
            transition={{ duration: 0.5, ease: [0.22, 1, 0.36, 1] }}
            className="max-w-2xl font-serif text-[clamp(1.85rem,3.4vw,2.85rem)] font-medium leading-[1.12] tracking-[-0.02em] text-[#F4F3EF]"
          >
            Built for work where hallucinations aren&apos;t an option.
          </motion.h2>

          <div className="mt-12 grid gap-8 md:grid-cols-3 md:gap-10">
            {RIGOR_POINTS.map((point, idx) => (
              <motion.div
                key={point.title}
                initial={prefersReduced ? undefined : { opacity: 0, y: 16 }}
                whileInView={prefersReduced ? undefined : { opacity: 1, y: 0 }}
                viewport={{ once: true, amount: 0.3 }}
                transition={{
                  duration: 0.45,
                  delay: idx * 0.08,
                  ease: [0.22, 1, 0.36, 1],
                }}
                className="border-t border-[#262624] pt-5"
              >
                <h3 className="font-serif text-[20px] font-medium text-[#F4F3EF]">
                  {point.title}
                </h3>
                <p className="mt-2.5 text-[14.5px] leading-relaxed text-[#9C9A94]">
                  {point.desc}
                </p>
              </motion.div>
            ))}
          </div>
        </div>
      </section>

      {/* Frequently Asked Questions */}
      <section
        id="faq"
        className="border-t border-[#262624] bg-[#0F0F0E] px-6 py-20 sm:py-24 md:px-10"
      >
        <div className="mx-auto max-w-2xl">
          <h2 className="mb-10 font-serif text-[clamp(1.65rem,3vw,2.35rem)] font-medium tracking-[-0.02em] text-[#F4F3EF]">
            Frequently asked questions
          </h2>

          <div className="divide-y divide-[#262624] border-y border-[#262624]">
            {FAQS.map((item, idx) => {
              const isOpen = openFaq === idx;
              return (
                <div key={item.q} className="py-5">
                  <button
                    type="button"
                    aria-expanded={isOpen}
                    onClick={() => setOpenFaq(isOpen ? null : idx)}
                    className="flex w-full cursor-pointer items-center justify-between gap-6 text-left"
                  >
                    <span className="font-sans text-[15.5px] font-medium text-[#F4F3EF]">
                      {item.q}
                    </span>
                    <Plus
                      strokeWidth={1.5}
                      className={`h-4 w-4 shrink-0 transition-transform duration-300 ease-out ${
                        isOpen ? 'rotate-45 text-[#D97706]' : 'rotate-0 text-[#9C9A94]'
                      }`}
                    />
                  </button>
                  <div className={`cred-accordion-body ${isOpen ? 'open' : ''}`}>
                    <div>
                      <p className="pt-3 pr-8 text-[14px] leading-relaxed text-[#9C9A94]">
                        {item.a}
                      </p>
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      </section>

      {/* Calm Editorial Closing CTA */}
      <section className="border-t border-[#262624] bg-[#0F0F0E] px-6 py-24 sm:py-28 md:px-10">
        <div className="mx-auto max-w-3xl text-center">
          <h2 className="font-serif text-[clamp(1.9rem,3.6vw,3rem)] font-medium leading-[1.12] tracking-[-0.02em] text-[#F4F3EF]">
            Run your next literature audit in minutes.
          </h2>
          <p className="mx-auto mt-4 max-w-xl text-[15px] leading-relaxed text-[#9C9A94]">
            Choose Simple, Medium, or Deep mode, attach your reference documents, and inspect
            every claim alongside its primary passage.
          </p>

          <div className="mt-8 flex flex-col items-center justify-center gap-3 sm:flex-row">
            <MotionButton
              variant="primary"
              onClick={onLaunchWorkspace}
              className="w-full px-6 py-3 text-[14px] sm:w-auto"
            >
              Start a research run
            </MotionButton>
            <a
              href="/samples/ev-battery-report.pdf"
              target="_blank"
              rel="noreferrer noopener"
              className="inline-flex w-full items-center justify-center gap-2 rounded-lg border border-[#262624] px-6 py-3 font-sans text-[14px] font-medium text-[#F4F3EF] transition-colors hover:border-[#4A4945] hover:bg-[#171716] sm:w-auto"
            >
              <span>Read a sample report</span>
              <ArrowUpRight className="h-4 w-4" strokeWidth={1.5} />
            </a>
          </div>
        </div>
      </section>

      {/* Minimal Architectural Footer */}
      <footer className="border-t border-[#262624] bg-[#0F0F0E] px-6 py-10 md:px-12">
        <div className="mx-auto flex max-w-7xl flex-col items-center justify-between gap-4 text-[13px] text-[#9C9A94] sm:flex-row">
          <div className="flex items-center gap-2.5">
            <span className="grid h-6 w-6 place-items-center rounded-sm bg-[#F4F3EF] font-serif text-xs font-bold text-[#0F0F0E]">
              Q
            </span>
            <span className="font-sans text-[12px] font-semibold tracking-[0.14em] text-[#F4F3EF]">
              QUEST
            </span>
          </div>
          <span>Primary-source research · Claim verification · Export-ready reports</span>
          <span>© {new Date().getFullYear()} Research AI Quest</span>
        </div>
      </footer>

      {/* Scroll-to-Top Floating Button */}
      <button
        type="button"
        aria-label="Scroll to top"
        onClick={onScrollTop}
        className={`fixed right-5 bottom-5 z-40 grid h-10 w-10 cursor-pointer place-items-center rounded-lg border border-[#262624] bg-[#171716] text-[#F4F3EF] transition-all duration-300 hover:border-[#D97706] hover:bg-[#1E1E1C] ${
          showTop
            ? 'translate-y-0 opacity-100'
            : 'pointer-events-none translate-y-4 opacity-0'
        }`}
      >
        <ArrowUp className="h-4 w-4" strokeWidth={1.5} />
      </button>
    </>
  );
}
