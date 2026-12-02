/**
 * InfiniteMarquee — GPU-composited infinite horizontal marquee with fade masks & pause-on-hover.
 */

import React from 'react';
import { cn } from '@/lib/utils';

interface InfiniteMarqueeProps {
  items: React.ReactNode[];
  direction?: 'left' | 'right';
  durationSeconds?: number;
  className?: string;
}

export function InfiniteMarquee({
  items,
  direction = 'left',
  durationSeconds = 36,
  className,
}: InfiniteMarqueeProps) {
  return (
    <div
      className={cn(
        'proactiv-marquee-group relative overflow-hidden select-none',
        className
      )}
    >
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-y-0 left-0 z-10 w-16 bg-gradient-to-r from-black to-transparent sm:w-24"
      />
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-y-0 right-0 z-10 w-16 bg-gradient-to-l from-black to-transparent sm:w-24"
      />

      <div
        className={cn(
          'flex w-max items-center gap-4',
          direction === 'left' ? 'proactiv-marquee-left' : 'proactiv-marquee-right'
        )}
        style={{ animationDuration: `${durationSeconds}s` }}
      >
        {items.map((item, idx) => (
          <div key={`a-${idx}`} className="shrink-0">
            {item}
          </div>
        ))}
        {items.map((item, idx) => (
          <div key={`b-${idx}`} className="shrink-0" aria-hidden="true">
            {item}
          </div>
        ))}
      </div>
    </div>
  );
}
