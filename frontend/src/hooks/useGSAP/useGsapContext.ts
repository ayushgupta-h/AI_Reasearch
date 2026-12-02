/**
 * useGsapContext — Scoped GSAP matchMedia hook.
 * Scopes all timelines and ScrollTriggers directly to `scopeRef` via `gsap.matchMedia(scope)`,
 * preventing nested-context measurement glitches and ensuring clean `mm.revert()` on unmount.
 */

import { useEffect, type DependencyList, type RefObject } from 'react';
import gsap from 'gsap';
import { ScrollTrigger } from 'gsap/ScrollTrigger';

gsap.registerPlugin(ScrollTrigger);

export interface GsapSetupArgs {
  mm: gsap.MatchMedia;
  isReducedMotion: boolean;
}

export function useGsapContext(
  scopeRef: RefObject<HTMLElement | null>,
  setup: (args: GsapSetupArgs) => void,
  deps: DependencyList = []
) {
  useEffect(() => {
    const scope = scopeRef.current;
    if (!scope || typeof window === 'undefined') return;

    const isReducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const mm = gsap.matchMedia(scope);

    mm.add('all', () => {
      setup({ mm, isReducedMotion });
    });

    return () => {
      mm.revert();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
}
