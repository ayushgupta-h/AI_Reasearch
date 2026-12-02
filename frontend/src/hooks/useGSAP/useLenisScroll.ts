/**
 * useLenisScroll — Smooth inertia scrolling cleanly integrated with GSAP ScrollTrigger.
 * - Uses gsap.ticker to drive Lenis in lockstep with ScrollTrigger (zero double-RAF jitter).
 * - Provides an ultra-smooth quartic ease-out `scrollTo` helper for navbar and CTA links.
 */

import { useCallback, useEffect, useRef } from 'react';
import Lenis from 'lenis';
import gsap from 'gsap';
import { ScrollTrigger } from 'gsap/ScrollTrigger';

gsap.registerPlugin(ScrollTrigger);

const easeOutQuart = (t: number) => 1 - Math.pow(1 - t, 4);

function animateScrollFallback(targetY: number, durationMs = 1100) {
  const startY = window.scrollY;
  const delta = targetY - startY;
  if (Math.abs(delta) < 1) return;

  const startTime = performance.now();
  const step = (now: number) => {
    const progress = Math.min(1, (now - startTime) / durationMs);
    window.scrollTo(0, Math.round(startY + delta * easeOutQuart(progress)));
    if (progress < 1) {
      window.requestAnimationFrame(step);
    }
  };
  window.requestAnimationFrame(step);
}

export function useLenisScroll() {
  const lenisRef = useRef<Lenis | null>(null);

  useEffect(() => {
    if (typeof window === 'undefined') return;

    const html = document.documentElement;
    html.classList.add('lenis-active');

    const lenis = new Lenis({
      duration: 1.2,
      easing: (t) => Math.min(1, 1.001 - Math.pow(2, -10 * t)),
      orientation: 'vertical',
      gestureOrientation: 'vertical',
      smoothWheel: true,
      wheelMultiplier: 0.95,
      touchMultiplier: 1.5,
    });

    lenisRef.current = lenis;

    const onLenisScroll = () => {
      ScrollTrigger.update();
    };
    lenis.on('scroll', onLenisScroll);

    const tickerFn = (time: number) => {
      lenis.raf(time * 1000);
    };
    gsap.ticker.add(tickerFn);
    gsap.ticker.lagSmoothing(0);

    const refreshTimer = window.setTimeout(() => {
      ScrollTrigger.refresh();
    }, 180);

    return () => {
      window.clearTimeout(refreshTimer);
      gsap.ticker.remove(tickerFn);
      lenis.off('scroll', onLenisScroll);
      lenis.destroy();
      lenisRef.current = null;
      html.classList.remove('lenis-active');
    };
  }, []);

  const scrollTo = useCallback((target: string | number | HTMLElement) => {
    if (typeof window === 'undefined') return;

    const navbarOffset = 76;

    let targetY = 0;
    if (typeof target === 'number') {
      targetY = Math.max(0, target);
    } else if (target === '#top') {
      targetY = 0;
    } else {
      const el = typeof target === 'string' ? document.querySelector<HTMLElement>(target) : target;
      if (!el) return;
      targetY = Math.max(0, Math.round(el.getBoundingClientRect().top + window.scrollY - navbarOffset));
    }

    if (lenisRef.current) {
      lenisRef.current.scrollTo(targetY, {
        duration: 1.35,
        easing: easeOutQuart,
        force: true,
      });
    } else {
      animateScrollFallback(targetY);
    }
  }, []);

  return { lenisRef, scrollTo };
}
