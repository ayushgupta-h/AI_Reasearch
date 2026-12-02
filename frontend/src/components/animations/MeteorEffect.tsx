/**
 * MeteorEffect — Deterministic CSS-only shooting meteor streaks (zero hydration jitter).
 */

import React from 'react';
import { cn } from '@/lib/utils';

interface MeteorEffectProps {
  count?: number;
  className?: string;
}

const DETERMINISTIC_METEORS = [
  { top: '6%', left: '18%', delay: '0.2s', duration: '4.8s' },
  { top: '14%', left: '48%', delay: '1.6s', duration: '5.6s' },
  { top: '9%', left: '76%', delay: '0.8s', duration: '4.3s' },
  { top: '24%', left: '32%', delay: '2.9s', duration: '6.1s' },
  { top: '18%', left: '88%', delay: '3.4s', duration: '5.2s' },
  { top: '34%', left: '62%', delay: '1.1s', duration: '4.9s' },
  { top: '28%', left: '12%', delay: '4.1s', duration: '5.8s' },
  { top: '42%', left: '80%', delay: '2.2s', duration: '4.6s' },
  { top: '11%', left: '58%', delay: '3.8s', duration: '6.4s' },
  { top: '38%', left: '42%', delay: '0.5s', duration: '5.4s' },
  { top: '21%', left: '68%', delay: '4.6s', duration: '4.7s' },
  { top: '48%', left: '26%', delay: '1.9s', duration: '5.9s' },
];

export function MeteorEffect({ count = 10, className }: MeteorEffectProps) {
  const meteors = DETERMINISTIC_METEORS.slice(0, Math.min(count, DETERMINISTIC_METEORS.length));

  return (
    <div
      aria-hidden="true"
      className={cn('pointer-events-none absolute inset-0 z-10 overflow-hidden', className)}
    >
      {meteors.map((m, i) => (
        <span
          key={i}
          className="proactiv-meteor"
          style={{
            top: m.top,
            left: m.left,
            animationDelay: m.delay,
            animationDuration: m.duration,
          }}
        />
      ))}
    </div>
  );
}
