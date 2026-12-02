/**
 * ScrollProgressBar — GPU-composited top progress hairline driven by Framer Motion spring scroll physics.
 */

import React from 'react';
import { motion, useScroll, useSpring } from 'framer-motion';

export function ScrollProgressBar() {
  const { scrollYProgress } = useScroll();
  const scaleX = useSpring(scrollYProgress, {
    stiffness: 180,
    damping: 28,
    restDelta: 0.001,
  });

  return (
    <motion.div
      aria-hidden="true"
      style={{ scaleX }}
      className="pointer-events-none fixed top-0 left-0 right-0 z-[60] h-[2px] origin-left bg-[#D97706] will-change-transform"
    />
  );
}
