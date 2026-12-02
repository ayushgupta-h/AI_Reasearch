/**
 * LandingNavbar — Warm editorial floating header with scroll-spy active underline
 * and ultra-smooth Framer Motion drawer & hover transitions.
 */

import React, { useEffect, useRef, useState } from 'react';
import { AnimatePresence, motion } from 'framer-motion';
import { MotionButton } from '@/components/animations/MotionButton';

interface LandingNavbarProps {
  isAuthenticated: boolean;
  onEnterWorkspace: () => void;
  onNavigateSection: (selector: string) => void;
}

const NAV_ITEMS = [
  { id: '#discovery', label: 'Agents' },
  { id: '#how-it-works', label: 'How it works' },
  { id: '#analyzer', label: 'Documents' },
  { id: '#showcase', label: 'Showcase' },
  { id: '#studio', label: 'Synthesis' },
  { id: '#rigor', label: 'Rigor' },
];

export function LandingNavbar({
  isAuthenticated,
  onEnterWorkspace,
  onNavigateSection,
}: LandingNavbarProps) {
  const [hidden, setHidden] = useState(false);
  const [scrolled, setScrolled] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const [activeSection, setActiveSection] = useState<string>('');
  const lastY = useRef(0);

  useEffect(() => {
    const onScroll = () => {
      const y = window.scrollY;
      setScrolled(y > 24);
      if (y < 140) {
        setActiveSection('');
      }
      if (y > 160 && y > lastY.current + 6 && !menuOpen) {
        setHidden(true);
      } else if (y < lastY.current - 4 || y <= 110) {
        setHidden(false);
      }
      lastY.current = y;
    };
    window.addEventListener('scroll', onScroll, { passive: true });
    return () => window.removeEventListener('scroll', onScroll);
  }, [menuOpen]);

  useEffect(() => {
    if (typeof window === 'undefined' || !('IntersectionObserver' in window)) return;
    const elements = NAV_ITEMS.map((item) => document.querySelector<HTMLElement>(item.id)).filter(
      (el): el is HTMLElement => Boolean(el)
    );
    if (!elements.length) return;

    const observer = new IntersectionObserver(
      (entries) => {
        const visible = entries
          .filter((entry) => entry.isIntersecting)
          .sort((a, b) => b.intersectionRatio - a.intersectionRatio)[0];
        if (visible?.target?.id) {
          setActiveSection(`#${visible.target.id}`);
        }
      },
      { rootMargin: '-32% 0px -52% 0px', threshold: [0.05, 0.25, 0.5] }
    );

    elements.forEach((el) => observer.observe(el));
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    document.body.style.overflow = menuOpen ? 'hidden' : '';
    return () => {
      document.body.style.overflow = '';
    };
  }, [menuOpen]);

  const handleLink = (id: string) => {
    setMenuOpen(false);
    setActiveSection(id === '#top' ? '' : id);
    onNavigateSection(id);
  };

  return (
    <>
      <header
        className={`fixed top-0 left-0 right-0 z-50 transition-transform duration-500 ease-[cubic-bezier(0.22,1,0.36,1)] ${
          hidden ? '-translate-y-full' : 'translate-y-0'
        }`}
      >
        <div
          className={`relative mx-auto flex items-center justify-between px-6 transition-all duration-500 ease-[cubic-bezier(0.22,1,0.36,1)] md:px-12 ${
            scrolled
              ? 'mt-3 max-w-6xl rounded-xl border border-[#262624] bg-[#0F0F0E]/90 py-2.5 backdrop-blur-xl'
              : 'max-w-7xl bg-gradient-to-b from-[#0F0F0E]/85 via-[#0F0F0E]/35 to-transparent py-4'
          }`}
        >
          <button
            type="button"
            onClick={() => handleLink('#top')}
            className="flex cursor-pointer items-center gap-2.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#D97706]/60"
          >
            <span className="grid h-7 w-7 place-items-center rounded-sm bg-[#F4F3EF] font-serif text-sm font-bold text-[#0F0F0E]">
              Q
            </span>
            <span className="font-sans text-[13px] font-semibold tracking-[0.14em] text-[#F4F3EF]">
              QUEST
            </span>
          </button>

          <nav aria-label="Primary" className="hidden items-center gap-6 lg:flex">
            {NAV_ITEMS.map((item) => {
              const active = activeSection === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => handleLink(item.id)}
                  className={`relative cursor-pointer py-1.5 font-sans text-[13px] font-medium transition-colors duration-200 ${
                    active ? 'text-[#F4F3EF]' : 'text-[#9C9A94] hover:text-[#F4F3EF]'
                  }`}
                >
                  {item.label}
                  {active && (
                    <motion.span
                      layoutId="landing-nav-active"
                      transition={{ type: 'spring', stiffness: 320, damping: 32 }}
                      className="absolute inset-x-0 -bottom-0.5 h-[1.5px] rounded-full bg-[#D97706]"
                    />
                  )}
                </button>
              );
            })}
          </nav>

          <div className="flex items-center gap-3">
            <div className="hidden md:block">
              <MotionButton
                variant="primary"
                showArrow={false}
                onClick={onEnterWorkspace}
                className="px-4 py-2 text-[13px]"
              >
                {isAuthenticated ? 'Open workspace' : 'Start a research run'}
              </MotionButton>
            </div>

            <button
              type="button"
              aria-label={menuOpen ? 'Close navigation menu' : 'Open navigation menu'}
              aria-expanded={menuOpen}
              onClick={() => setMenuOpen((v) => !v)}
              className={`cred-hamburger flex h-10 w-10 cursor-pointer flex-col items-center justify-center gap-[5px] rounded-lg border border-[#262624] bg-[#171716]/90 transition-colors hover:border-[#3A3A37] lg:hidden ${
                menuOpen ? 'open' : ''
              }`}
            >
              <span className="cred-hamburger-bar" />
              <span className="cred-hamburger-bar" />
              <span className="cred-hamburger-bar" />
            </button>
          </div>
        </div>
      </header>

      <AnimatePresence>
        {menuOpen && (
          <motion.div
            initial={{ y: '-100%', opacity: 0.4 }}
            animate={{ y: 0, opacity: 1 }}
            exit={{ y: '-100%', opacity: 0 }}
            transition={{ duration: 0.36, ease: [0.22, 1, 0.36, 1] }}
            className="fixed inset-0 z-40 flex flex-col justify-between bg-[#0F0F0E]/98 px-8 pt-28 pb-12 backdrop-blur-xl lg:hidden"
          >
            <nav className="flex flex-col gap-4">
              {NAV_ITEMS.map((item) => {
                const active = activeSection === item.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => handleLink(item.id)}
                    className={`border-b border-[#262624] pb-4 text-left font-serif text-2xl transition-colors ${
                      active ? 'text-[#F4F3EF]' : 'text-[#9C9A94] hover:text-[#F4F3EF]'
                    }`}
                  >
                    {item.label}
                  </button>
                );
              })}
            </nav>

            <MotionButton
              variant="primary"
              onClick={() => {
                setMenuOpen(false);
                onEnterWorkspace();
              }}
              className="w-full"
            >
              {isAuthenticated ? 'Open workspace' : 'Start a research run'}
            </MotionButton>
          </motion.div>
        )}
      </AnimatePresence>
    </>
  );
}
