/**
 * Pinned Split-Screen Story Timeline (Document Analyzer Section).
 * Scrubs through 3 discrete verification stages while keeping the left preview anchored,
 * animating a live scan line, highlighted extracted claims, and an SVG grounding score arc.
 */

import gsap from 'gsap';
import { ScrollTrigger } from 'gsap/ScrollTrigger';

gsap.registerPlugin(ScrollTrigger);

export function buildPinnedAnalyzerTimeline(
  root: HTMLElement,
  onStageChange: (stageIndex: number) => void
) {
  const scanBeam = root.querySelector('[data-scan-beam]');
  const scoreRing = root.querySelector<SVGCircleElement>('[data-score-ring]');
  const highlightLines = root.querySelectorAll('[data-doc-highlight]');
  const stageCards = root.querySelectorAll('[data-analyzer-stage]');

  if (scoreRing) {
    const r = Number(scoreRing.getAttribute('r') || 42);
    const circ = 2 * Math.PI * r;
    gsap.set(scoreRing, { strokeDasharray: circ, strokeDashoffset: circ });
  }

  const tl = gsap.timeline({
    scrollTrigger: {
      trigger: root,
      pin: true,
      start: 'top top',
      end: '+=1400',
      scrub: 0.8,
      anticipatePin: 1,
      invalidateOnRefresh: true,
      onUpdate: (self) => {
        const p = self.progress;
        if (p < 0.33) onStageChange(0);
        else if (p < 0.67) onStageChange(1);
        else onStageChange(2);
      },
    },
  });

  // Stage 1: Scan beam sweeps down the uploaded PDF preview
  if (scanBeam) {
    tl.fromTo(
      scanBeam,
      { yPercent: 0, opacity: 0.9 },
      { yPercent: 520, opacity: 1, duration: 1, ease: 'none' },
      0
    );
  }

  // Stage 2: Highlighted claim blocks illuminate inside the sticky document
  if (highlightLines.length) {
    tl.fromTo(
      highlightLines,
      { opacity: 0.25, x: -6 },
      { opacity: 1, x: 0, stagger: 0.22, duration: 0.6, ease: 'power2.out' },
      0.25
    );
  }

  // Stage 3: Grounding score ring fills smoothly to 96%
  if (scoreRing) {
    const r = Number(scoreRing.getAttribute('r') || 42);
    const circ = 2 * Math.PI * r;
    tl.to(
      scoreRing,
      { strokeDashoffset: circ * (1 - 0.96), duration: 1.1, ease: 'power2.inOut' },
      0.35
    );
  }

  // Right-hand stage card subtle vertical parallax cue
  if (stageCards.length) {
    tl.fromTo(
      stageCards,
      { opacity: 0.45 },
      { opacity: 1, stagger: 0.35, duration: 0.45 },
      0
    );
  }

  return tl;
}
