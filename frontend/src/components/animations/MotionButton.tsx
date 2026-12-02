/**
 * MotionButton — Tactile Framer Motion CTA button in the Warm Editorial Dark palette.
 */

import React from 'react';
import { motion } from 'framer-motion';
import { ArrowRight } from 'lucide-react';
import { cn } from '@/lib/utils';

interface MotionButtonProps {
  children: React.ReactNode;
  onClick?: () => void;
  variant?: 'primary' | 'secondary';
  showArrow?: boolean;
  className?: string;
  type?: 'button' | 'submit';
}

export function MotionButton({
  children,
  onClick,
  variant = 'primary',
  showArrow = true,
  className,
  type = 'button',
}: MotionButtonProps) {
  return (
    <motion.button
      type={type}
      onClick={onClick}
      whileHover={{ y: -1 }}
      whileTap={{ scale: 0.985 }}
      transition={{ duration: 0.2, ease: [0.22, 1, 0.36, 1] }}
      className={cn(
        'group inline-flex cursor-pointer items-center justify-center gap-2.5 rounded-lg font-sans text-[13.5px] font-medium tracking-normal transition-colors duration-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#D97706]/60',
        variant === 'primary'
          ? 'border border-[#F4F3EF] bg-[#F4F3EF] px-5 py-2.5 text-[#0F0F0E] hover:border-[#E4E2DA] hover:bg-[#E4E2DA]'
          : 'border border-[#262624] bg-transparent px-5 py-2.5 text-[#F4F3EF] hover:border-[#4A4945] hover:bg-[#171716]',
        className
      )}
    >
      <span>{children}</span>
      {showArrow && <ArrowRight className="cred-arrow h-4 w-4" strokeWidth={1.5} />}
    </motion.button>
  );
}
