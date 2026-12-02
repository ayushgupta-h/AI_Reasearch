/**
 * Section 2 — SourceDiscoverySection (11 Specialized LangGraph Agents · Pinned Horizontal Scroll)
 * Wraps the section in a tall 420vh outer scroll container on desktop/tablet (`>= 768px`) with
 * an inner `sticky top-0 h-screen overflow-hidden` viewport and Framer Motion `useScroll`,
 * `useTransform`, and `useSpring` (`stiffness: 100, damping: 30`) so vertical scrolling smoothly
 * slides horizontally across all 11 backend agents (`01` -> `11`) before releasing to the next section.
 */

import React, { useLayoutEffect, useRef, useState } from 'react';
import { motion, useScroll, useSpring, useTransform } from 'framer-motion';
import {
  BookOpen,
  Compass,
  Database,
  FileOutput,
  GitCompare,
  History,
  PenTool,
  RefreshCw,
  Scale,
  Search,
  ShieldCheck,
} from 'lucide-react';

const PIPELINE_AGENTS = [
  {
    icon: Compass,
    node: 'intake_node',
    name: 'Strategist Agent',
    desc: 'Parses your question, breaks it into targeted sub-queries, and prepares a structured research plan before searches start.',
  },
  {
    icon: History,
    node: 'memory_retrieval_node',
    name: 'Memory Agent',
    desc: 'Retrieves relevant findings, verified citations, and prior context from your investigation memory and project history.',
  },
  {
    icon: Search,
    node: 'search_node',
    name: 'Search Agent',
    desc: 'Fans out across Firecrawl, OpenAlex, Semantic Scholar, PubMed, arXiv, and web APIs while scoring source credibility.',
  },
  {
    icon: BookOpen,
    node: 'reader_node',
    name: 'Reader Agent',
    desc: 'Runs deep web scraping via Crawl4AI to extract clean primary text from top-ranked pages and attached reference files.',
  },
  {
    icon: Database,
    node: 'rag_node',
    name: 'Knowledge RAG Agent',
    desc: 'Indexes scraped pages and your uploaded PDF, DOCX, CSV, or Markdown files into tenant-isolated passages for retrieval.',
  },
  {
    icon: GitCompare,
    node: 'analyst_node',
    name: 'Analyst Agent',
    desc: 'Synthesizes cross-source evidence, extracts hard figures and methodology caveats, and detects contradictions between studies.',
  },
  {
    icon: ShieldCheck,
    node: 'claims_node',
    name: 'Claim Verifier Agent',
    desc: 'Extracts individual factual statements, links each claim to its exact source passage, and marks support or conflict.',
  },
  {
    icon: PenTool,
    node: 'writer_node',
    name: 'Writer Agent',
    desc: 'Drafts the structured research report with inline numbered citations anchored strictly to verified evidence passages.',
  },
  {
    icon: Scale,
    node: 'critic_node',
    name: 'Critic Agent',
    desc: 'Audits the draft for unsupported statements, weak citations, structural gaps, and unresolved contradictions before release.',
  },
  {
    icon: RefreshCw,
    node: 'refiner_node',
    name: 'Refiner Agent',
    desc: 'Runs an autonomous self-correction loop, revising flagged sections against primary passages until every citation holds up.',
  },
  {
    icon: FileOutput,
    node: 'exporter_node',
    name: 'Exporter Agent',
    desc: 'Cleans markdown formatting, verifies bibliography links, and packages the final report for PDF, Word DOCX, and Markdown export.',
  },
];

export function SourceDiscoverySection() {
  const sectionRef = useRef<HTMLElement>(null);
  const viewportRef = useRef<HTMLDivElement>(null);
  const trackRef = useRef<HTMLDivElement>(null);

  const [isDesktop, setIsDesktop] = useState<boolean>(() =>
    typeof window !== 'undefined' ? window.innerWidth >= 768 : true
  );
  const [maxShift, setMaxShift] = useState(0);

  useLayoutEffect(() => {
    const updateBounds = () => {
      const desktop = window.innerWidth >= 768;
      setIsDesktop(desktop);
      if (!desktop || !viewportRef.current || !trackRef.current) {
        setMaxShift(0);
        return;
      }
      const shift = Math.max(
        0,
        trackRef.current.scrollWidth - viewportRef.current.clientWidth + 48
      );
      setMaxShift(shift);
    };

    updateBounds();
    const rafId = window.requestAnimationFrame(updateBounds);

    const observer =
      typeof ResizeObserver !== 'undefined' ? new ResizeObserver(updateBounds) : null;
    if (observer) {
      if (viewportRef.current) observer.observe(viewportRef.current);
      if (trackRef.current) observer.observe(trackRef.current);
    }

    if (typeof document !== 'undefined' && document.fonts?.ready) {
      document.fonts.ready.then(updateBounds).catch(() => {});
    }

    window.addEventListener('resize', updateBounds, { passive: true });
    return () => {
      window.cancelAnimationFrame(rafId);
      observer?.disconnect();
      window.removeEventListener('resize', updateBounds);
    };
  }, []);

  const { scrollYProgress } = useScroll({
    target: sectionRef,
    offset: ['start start', 'end end'],
  });

  const smoothProgress = useSpring(scrollYProgress, {
    stiffness: 100,
    damping: 30,
    restDelta: 0.001,
  });

  const x = useTransform(smoothProgress, [0, 1], [0, -maxShift]);

  return (
    <section
      id="discovery"
      ref={sectionRef}
      className="relative border-t border-[#262624] bg-[#0F0F0E] md:h-[420vh]"
    >
      <div
        ref={viewportRef}
        className="py-16 md:sticky md:top-0 md:flex md:h-screen md:flex-col md:justify-center md:overflow-hidden md:py-0"
      >
        <div className="mx-auto mb-10 w-full max-w-7xl px-6 md:mb-12 md:px-12">
          <div className="flex flex-col justify-between gap-6 md:flex-row md:items-end">
            <h2 className="max-w-xl font-serif text-[clamp(1.85rem,3.4vw,2.85rem)] font-medium leading-[1.12] tracking-[-0.02em] text-[#F4F3EF]">
              Eleven specialized agents, one orchestrated run.
            </h2>
            <p className="max-w-md text-[14.5px] leading-relaxed text-[#9C9A94] sm:text-[15px]">
              Every query flows through a stateful LangGraph pipeline—from query planning
              and parallel retrieval to claim verification, critic review, and export.
            </p>
          </div>

          {/* Synchronized horizontal scroll progress line */}
          <div className="mt-6 hidden h-px w-full overflow-hidden bg-[#262624] md:block">
            <motion.div
              style={{ scaleX: smoothProgress }}
              className="h-full origin-left bg-[#D97706] will-change-transform"
            />
          </div>
        </div>

        {/* Horizontal Sticky Track on >=768px, Vertical Grid on Mobile */}
        <div className="w-full px-6 md:px-12">
          <motion.div
            ref={trackRef}
            style={isDesktop ? { x } : undefined}
            className="grid gap-4 sm:grid-cols-2 md:flex md:w-max md:flex-nowrap md:gap-5 md:pl-[max(0px,calc((100vw-80rem)/2))] md:pr-16 will-change-transform"
          >
            {PIPELINE_AGENTS.map((agent, idx) => {
              const Icon = agent.icon;
              return (
                <article
                  key={agent.node}
                  data-agent-card
                  className="flex flex-col justify-between rounded-xl border border-[#262624] bg-[#171716] p-6 transition-colors duration-200 hover:border-[#3A3A37] md:w-[330px] md:shrink-0 lg:w-[355px]"
                >
                  <div>
                    <div className="mb-6 flex items-center justify-between">
                      <Icon className="h-5 w-5 text-[#D97706]" strokeWidth={1.5} />
                      <span className="font-mono text-[12px] text-[#9C9A94]">
                        {String(idx + 1).padStart(2, '0')}
                      </span>
                    </div>

                    <h3 className="font-serif text-[21px] font-medium leading-snug text-[#F4F3EF]">
                      {agent.name}
                    </h3>
                    <p className="mt-3 text-[14px] leading-relaxed text-[#9C9A94]">
                      {agent.desc}
                    </p>
                  </div>

                  <p className="mt-6 border-t border-[#262624] pt-3.5 font-mono text-[11.5px] text-[#7E7C77]">
                    {agent.node}
                  </p>
                </article>
              );
            })}
          </motion.div>
        </div>
      </div>
    </section>
  );
}
