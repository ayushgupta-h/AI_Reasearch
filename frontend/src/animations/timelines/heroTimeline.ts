/**
 * Hero entrance + multi-layer scroll parallax + Proactiv 3D stage un-tilt choreography.
 */

import gsap from 'gsap';
import { ScrollTrigger } from 'gsap/ScrollTrigger';

gsap.registerPlugin(ScrollTrigger);

export function buildHeroTimeline(root: HTMLElement, isReducedMotion: boolean) {
  const heroTilt = root.querySelector('[data-hero-tilt]');

  if (isReducedMotion) {
    gsap.set(root.querySelectorAll('[data-hero-reveal], [data-hero-stage], [data-hero-card]'), {
      opacity: 1,
      y: 0,
      scale: 1,
    });
    if (heroTilt) {
      gsap.set(heroTilt, { rotateX: 0, scale: 1 });
    }
    return;
  }

  // 1. Above-the-fold staggered entrance timeline
  const tl = gsap.timeline({ defaults: { ease: 'power3.out', force3D: true } });

  tl.fromTo(
    root.querySelectorAll('[data-hero-reveal]'),
    { opacity: 0, y: 22 },
    { opacity: 1, y: 0, duration: 0.78, stagger: 0.08 }
  )
    .fromTo(
      root.querySelector('[data-hero-stage]'),
      { opacity: 0, y: 36 },
      { opacity: 1, y: 0, duration: 0.9 },
      '-=0.45'
    )
    .fromTo(
      root.querySelector('[data-hero-card="bottom"]'),
      { opacity: 0, y: 24, scale: 0.97 },
      { opacity: 1, y: 0, scale: 1, duration: 0.72 },
      '-=0.55'
    );

  // 2. Scroll-driven parallax & Proactiv 3D perspective stage un-tilt
  const bgGrid = root.querySelector('[data-hero-grid]');
  const heroCopy = root.querySelector('[data-hero-copy]');
  const heroStage = root.querySelector('[data-hero-stage]');

  if (bgGrid) {
    gsap.to(bgGrid, {
      yPercent: 14,
      ease: 'none',
      scrollTrigger: {
        trigger: root,
        start: 'top top',
        end: 'bottom top',
        scrub: 0.6,
      },
    });
  }

  if (heroCopy) {
    gsap.to(heroCopy, {
      y: -26,
      opacity: 0.45,
      ease: 'none',
      scrollTrigger: {
        trigger: root,
        start: 'top top',
        end: 'bottom top',
        scrub: 0.6,
      },
    });
  }

  if (heroTilt && heroStage) {
    gsap.fromTo(
      heroTilt,
      { rotateX: 16, scale: 0.96, transformPerspective: 1100, force3D: true },
      {
        rotateX: 0,
        scale: 1,
        ease: 'none',
        transformPerspective: 1100,
        force3D: true,
        scrollTrigger: {
          trigger: heroStage,
          start: 'top 72%',
          end: 'center 35%',
          scrub: 0.75,
        },
      }
    );
  }
}
