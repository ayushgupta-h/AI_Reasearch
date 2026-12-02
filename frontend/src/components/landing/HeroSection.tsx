/**
 * Section 1 — HeroSection (Warm Editorial Dark Hero + Integrated Archival Plate)
 * Unifies the Bodleian archival library plate with Quest's warm charcoal editorial
 * typography, soft atmospheric backdrop, and subtle scroll parallax.
 */

import React, { useRef } from 'react';
import { motion, useReducedMotion, useScroll, useTransform } from 'framer-motion';
import { MotionButton } from '@/components/animations/MotionButton';

interface HeroSectionProps {
  onStartResearch: () => void;
  onExplorePipeline: () => void;
}

const EASE_EDITORIAL = [0.22, 1, 0.36, 1] as const;

export function HeroSection({ onStartResearch, onExplorePipeline }: HeroSectionProps) {
  const sectionRef = useRef<HTMLElement>(null);
  const prefersReduced = useReducedMotion();

  const { scrollYProgress } = useScroll({
    target: sectionRef,
    offset: ['start start', 'end start'],
  });
  const plateParallaxY = useTransform(scrollYProgress, [0, 1], ['0%', '8%']);

  const itemMotion = (delay: number) =>
    prefersReduced
      ? {}
      : {
          initial: { opacity: 0, y: 18 },
          animate: { opacity: 1, y: 0 },
          transition: { duration: 0.65, delay, ease: EASE_EDITORIAL },
        };

  return (
    <section
      ref={sectionRef}
      className="relative flex min-h-[100dvh] items-center overflow-hidden bg-[#0F0F0E] px-6 pt-28 pb-20 md:px-12"
    >
      {/* Subtle full-bleed atmospheric texture unifying the archival ink plate & dark editorial canvas */}
      <div aria-hidden="true" className="pointer-events-none absolute inset-0 overflow-hidden select-none">
        <img
          src="/assets/hero-archive.jpg"
          alt=""
          className="h-full w-full scale-110 object-cover object-center opacity-[0.09] blur-[2px] grayscale contrast-110"
        />
        <div className="absolute inset-0 bg-[radial-gradient(ellipse_at_68%_45%,transparent_12%,#0F0F0E_78%)]" />
        <div className="absolute inset-0 bg-gradient-to-b from-[#0F0F0E]/80 via-[#0F0F0E]/35 to-[#0F0F0E]" />
      </div>

      {/* 12-column asymmetric editorial split */}
      <div className="relative z-10 mx-auto grid w-full max-w-7xl items-center gap-12 lg:grid-cols-12 lg:gap-14">
        {/* Left column — Editorial typography & actions */}
        <div className="text-left lg:col-span-7">
          <motion.div
            {...itemMotion(0)}
            className="mb-5 flex items-center gap-3"
          >
            <span className="h-[1.5px] w-6 shrink-0 bg-[#D97706]" aria-hidden="true" />
            <span className="text-[13px] font-medium text-[#B8B5AD]">
              Primary-source research workspace
            </span>
          </motion.div>

          <motion.h1
            {...itemMotion(0.05)}
            className="max-w-3xl font-serif text-[clamp(2.35rem,4.1vw,3.85rem)] font-medium leading-[1.08] tracking-[-0.025em] text-[#F4F3EF]"
          >
            Deep research, backed by primary sources.
          </motion.h1>

          <motion.p
            {...itemMotion(0.12)}
            className="mt-6 max-w-xl text-[15.5px] leading-[1.7] text-[#A8A59E] sm:text-[17px]"
          >
            Ask a complex question and Quest fans out across web pages, academic databases,
            and your own PDFs—checking every claim against its source before writing a
            single paragraph.
          </motion.p>

          <motion.div
            {...itemMotion(0.2)}
            className="mt-9 flex flex-col items-stretch gap-3 sm:flex-row sm:items-center sm:gap-3.5"
          >
            <MotionButton
              variant="primary"
              onClick={onStartResearch}
              className="w-full px-6 py-3 text-[14px] sm:w-auto"
            >
              Start a research run
            </MotionButton>
            <MotionButton
              variant="secondary"
              showArrow={false}
              onClick={onExplorePipeline}
              className="w-full px-6 py-3 text-[14px] sm:w-auto"
            >
              See how it works
            </MotionButton>
          </motion.div>

          <motion.p
            {...itemMotion(0.28)}
            className="mt-10 max-w-xl border-t border-[#262624] pt-5 text-[13px] tracking-normal text-[#9C9A94]"
          >
            Searches Firecrawl, OpenAlex, PubMed, arXiv, and your uploaded files.
          </motion.p>
        </div>

        {/* Right column — Tall magazine-grade archival plate */}
        <motion.div
          initial={prefersReduced ? undefined : { opacity: 0, y: 24, scale: 0.985 }}
          animate={prefersReduced ? undefined : { opacity: 1, y: 0, scale: 1 }}
          transition={{ duration: 0.8, delay: 0.14, ease: EASE_EDITORIAL }}
          className="lg:col-span-5"
        >
          <figure className="relative mx-auto aspect-[4/5] max-h-[76vh] w-full max-w-[460px] overflow-hidden rounded-2xl border border-[#262624]/90 bg-[#141413] lg:ml-auto lg:mr-0">
            <motion.img
              src="/assets/hero-archive.jpg"
              alt="Archival library volumes, magnifying glass, and Bodleian Library Oxford plate"
              style={prefersReduced ? undefined : { y: plateParallaxY }}
              className="h-full w-full scale-[1.12] object-cover object-[45%_38%] brightness-[0.92] contrast-[1.05] sepia-[0.08] will-change-transform"
            />

            {/* Soft internal edge-dissolve gradients */}
            <div
              aria-hidden="true"
              className="pointer-events-none absolute inset-0 bg-gradient-to-t from-[#0F0F0E]/85 via-[#0F0F0E]/10 to-[#0F0F0E]/20"
            />
            <div
              aria-hidden="true"
              className="pointer-events-none absolute inset-0 bg-gradient-to-r from-[#0F0F0E]/35 via-transparent to-transparent"
            />

            {/* Quiet bottom editorial plate caption */}
            <figcaption className="absolute inset-x-0 bottom-0 flex items-center justify-between gap-4 px-5 py-4 font-mono text-[11px] text-[#C7C5BF]/85">
              <span>Primary-source provenance</span>
              <span>Verified claim by claim</span>
            </figcaption>
          </figure>
        </motion.div>
      </div>

      {/* Bottom fade seam into SourceDiscoverySection */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-x-0 bottom-0 h-24 bg-gradient-to-t from-[#0F0F0E] to-transparent"
      />
    </section>
  );
}
