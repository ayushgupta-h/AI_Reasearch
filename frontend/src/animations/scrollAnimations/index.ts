/**
 * Reusable GSAP ScrollTrigger animation builders for scroll-driven storytelling.
 * Strictly animates GPU-composited properties (`transform`, `opacity`, `strokeDashoffset`).
 */

import gsap from 'gsap';
import { ScrollTrigger } from 'gsap/ScrollTrigger';

gsap.registerPlugin(ScrollTrigger);

export const SILK_EASE = 'power3.out';
export const CRED_SPRING_EASE = 'back.out(1.4)';

/** Staggered entrance for cards, list items, or editorial lines */
export function createStaggerReveal(
  targets: gsap.TweenTarget,
  trigger: gsap.DOMTarget,
  options?: {
    y?: number;
    x?: number;
    stagger?: number;
    duration?: number;
    start?: string;
    scrub?: boolean | number;
  }
) {
  const {
    y = 32,
    x = 0,
    stagger = 0.09,
    duration = 0.85,
    start = 'top 82%',
    scrub = false,
  } = options ?? {};

  return gsap.fromTo(
    targets,
    { opacity: 0, y, x, force3D: true },
    {
      opacity: 1,
      y: 0,
      x: 0,
      duration,
      stagger,
      ease: SILK_EASE,
      force3D: true,
      scrollTrigger: {
        trigger,
        start,
        end: scrub ? 'bottom 65%' : undefined,
        scrub,
        toggleActions: scrub ? undefined : 'play none none reverse',
      },
    }
  );
}

/** Multi-speed parallax motion tied directly to scroll progress */
export function createParallaxLayer(
  target: gsap.TweenTarget,
  trigger: gsap.DOMTarget,
  yPercentRange: [number, number],
  scrub = 0.7
) {
  return gsap.fromTo(
    target,
    { yPercent: yPercentRange[0], force3D: true },
    {
      yPercent: yPercentRange[1],
      ease: 'none',
      force3D: true,
      scrollTrigger: {
        trigger,
        start: 'top bottom',
        end: 'bottom top',
        scrub,
      },
    }
  );
}

/** Scrubbed SVG path draw animation (`strokeDashoffset` from full length -> 0) */
export function createSvgPathDraw(
  paths: SVGPathElement[],
  trigger: gsap.DOMTarget,
  options?: { start?: string; end?: string; scrub?: number; stagger?: number }
) {
  const { start = 'top 72%', end = 'center 42%', scrub = 0.8, stagger = 0.14 } = options ?? {};

  paths.forEach((path) => {
    const length = path.getTotalLength();
    gsap.set(path, {
      strokeDasharray: length,
      strokeDashoffset: length,
    });
  });

  return gsap.to(paths, {
    strokeDashoffset: 0,
    ease: 'none',
    stagger,
    scrollTrigger: {
      trigger,
      start,
      end,
      scrub,
    },
  });
}

/** Pinned horizontal scroll gallery driven smoothly by vertical scroll */
export function createHorizontalScrollTrack(
  container: HTMLElement,
  track: HTMLElement,
  options?: {
    scrub?: number;
    endMultiplier?: number;
    direction?: 'ltr' | 'rtl';
    progressBar?: HTMLElement | null;
  }
) {
  const {
    scrub = 0.9,
    endMultiplier = 1,
    direction = 'rtl',
    progressBar = null,
  } = options ?? {};

  const getScrollDistance = () =>
    Math.max(0, track.scrollWidth - container.clientWidth + 96);

  if (progressBar) {
    gsap.set(progressBar, { scaleX: 0, force3D: true });
  }

  // For LTR: start cards off-screen left, animate to natural position (x: 0)
  // For RTL: start at natural position (01 first), animate smoothly leftward through 11
  const st = ScrollTrigger.create({
    trigger: container,
    pin: true,
    scrub,
    start: 'top top',
    end: () => `+=${Math.max(600, getScrollDistance() * endMultiplier)}`,
    invalidateOnRefresh: true,
    anticipatePin: 1,
    onRefresh(self) {
      const dist = getScrollDistance();
      const progress = self.progress ?? 0;
      if (direction === 'ltr') {
        gsap.set(track, { x: -dist * (1 - progress), force3D: true });
      } else {
        gsap.set(track, { x: -dist * progress, force3D: true });
      }
      if (progressBar) {
        gsap.set(progressBar, { scaleX: progress, force3D: true });
      }
    },
    onUpdate(self) {
      const dist = getScrollDistance();
      if (direction === 'ltr') {
        gsap.set(track, { x: -dist * (1 - self.progress), force3D: true });
      } else {
        gsap.set(track, { x: -dist * self.progress, force3D: true });
      }
      if (progressBar) {
        gsap.set(progressBar, { scaleX: self.progress, force3D: true });
      }
    },
  });

  // Set initial position
  const initialDist = getScrollDistance();
  if (direction === 'ltr') {
    gsap.set(track, { x: -initialDist, force3D: true });
  } else {
    gsap.set(track, { x: 0, force3D: true });
  }

  return st;
}
