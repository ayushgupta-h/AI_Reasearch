/**
 * Section 5 — ProductShowcaseSection (Real Product Artifacts)
 * Replaces mocked telemetry widgets with a dedicated workspace screenshot/demo frame
 * (`/assets/quest-workspace-demo.png`) and a direct Sample Report CTA (`/samples/ev-battery-report.pdf`).
 */

import React, { useState } from 'react';
import { motion, useReducedMotion } from 'framer-motion';
import { ArrowUpRight, FileText, ImageIcon } from 'lucide-react';
import { MotionButton } from '@/components/animations/MotionButton';

interface ProductShowcaseSectionProps {
  onLaunchWorkspace: () => void;
}

export function ProductShowcaseSection({ onLaunchWorkspace }: ProductShowcaseSectionProps) {
  const [imgMissing, setImgMissing] = useState(false);
  const prefersReduced = useReducedMotion();

  return (
    <section
      id="showcase"
      className="border-t border-[#262624] bg-[#0F0F0E] px-6 py-24 sm:py-28 md:px-12"
    >
      <div className="mx-auto max-w-7xl">
        <div className="mb-10 max-w-2xl">
          <h2 className="font-serif text-[clamp(1.85rem,3.4vw,2.85rem)] font-medium leading-[1.12] tracking-[-0.02em] text-[#F4F3EF]">
            Built to read like a research desk, not a chat feed.
          </h2>
          <p className="mt-3 text-[15px] leading-relaxed text-[#9C9A94]">
            Review source lists, passage matches, flagged contradictions, and the
            exported dossier in one clean view.
          </p>
        </div>

        {/* Clean Real Product Screenshot Frame (drop image at frontend/public/assets/quest-workspace-demo.png) */}
        <motion.div
          initial={prefersReduced ? undefined : { opacity: 0, y: 20 }}
          whileInView={prefersReduced ? undefined : { opacity: 1, y: 0 }}
          viewport={{ once: true, amount: 0.2 }}
          transition={{ duration: 0.55, ease: [0.22, 1, 0.36, 1] }}
          className="overflow-hidden rounded-xl border border-[#262624] bg-[#171716]"
        >
          {!imgMissing ? (
            <img
              src="/assets/quest-workspace-demo.png"
              alt="Quest research workspace showing retrieved sources, inline passage verification, and synthesized report"
              onError={() => setImgMissing(true)}
              className="aspect-[16/10] w-full object-cover"
            />
          ) : (
            <div className="flex aspect-[16/10] w-full flex-col items-center justify-center gap-4 px-6 py-12 text-center">
              <ImageIcon className="h-7 w-7 text-[#9C9A94]" strokeWidth={1.5} />
              <div className="max-w-md space-y-2">
                <p className="font-serif text-xl font-medium text-[#F4F3EF]">
                  Workspace screenshot placeholder
                </p>
                <p className="text-[14px] leading-relaxed text-[#9C9A94]">
                  Drop a high-resolution capture or walkthrough image at{' '}
                  <code className="font-mono text-[12.5px] text-[#F4F3EF]">
                    frontend/public/assets/quest-workspace-demo.png
                  </code>{' '}
                  and it renders automatically here.
                </p>
              </div>
              <MotionButton
                variant="secondary"
                showArrow={false}
                onClick={onLaunchWorkspace}
                className="mt-2"
              >
                Open live workspace
              </MotionButton>
            </div>
          )}
        </motion.div>

        {/* "Read a Sample Report" CTA Block */}
        <div className="mt-6 flex flex-col justify-between gap-5 rounded-xl border border-[#262624] bg-[#171716] p-6 sm:flex-row sm:items-center sm:p-7">
          <div className="flex items-start gap-4">
            <FileText
              className="mt-0.5 h-5 w-5 shrink-0 text-[#D97706]"
              strokeWidth={1.5}
            />
            <div>
              <h3 className="font-serif text-[20px] font-medium text-[#F4F3EF]">
                Read a sample report
              </h3>
              <p className="mt-1 text-[14px] leading-relaxed text-[#9C9A94]">
                Inspect a full generated dossier with source counts, inline passage
                citations, flagged study conflicts, and a numbered bibliography.
              </p>
            </div>
          </div>

          <a
            href="/samples/ev-battery-report.pdf"
            target="_blank"
            rel="noreferrer noopener"
            className="inline-flex shrink-0 items-center justify-center gap-2 rounded-lg bg-[#F4F3EF] px-5 py-2.5 font-sans text-[13.5px] font-medium text-[#0F0F0E] transition-colors duration-200 hover:bg-[#E4E2DA] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#D97706]/60"
          >
            <span>Open sample report (PDF)</span>
            <ArrowUpRight className="h-4 w-4" strokeWidth={1.5} />
          </a>
        </div>
      </div>
    </section>
  );
}
