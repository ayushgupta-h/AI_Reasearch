/**
 * ProactivSpotlight — Triple angled (-45deg) top-left radial ambient light beams.
 */

import React from 'react';
import { cn } from '@/lib/utils';

interface ProactivSpotlightProps {
  className?: string;
  subtle?: boolean;
}

export function ProactivSpotlight({ className, subtle = false }: ProactivSpotlightProps) {
  const op = subtle ? 0.65 : 1;

  return (
    <div
      aria-hidden="true"
      className={cn(
        'pointer-events-none absolute inset-0 z-0 overflow-hidden',
        className
      )}
      style={{ opacity: op }}
    >
      <div
        className="absolute top-0 left-0"
        style={{
          transform: 'translateY(-350px) rotate(-45deg)',
          width: '520px',
          height: '1280px',
          background:
            'radial-gradient(68.54% 68.72% at 55.02% 31.46%, hsla(0, 0%, 88%, 0.08) 0, hsla(0, 0%, 55%, 0.025) 50%, hsla(0, 0%, 45%, 0) 80%)',
        }}
      />
      <div
        className="absolute top-0 left-0 origin-top-left"
        style={{
          transform: 'rotate(-45deg) translate(5%, -50%)',
          width: '220px',
          height: '1280px',
          background:
            'radial-gradient(50% 50% at 50% 50%, rgba(6, 182, 212, 0.07) 0, hsla(0, 0%, 45%, 0.02) 72%, transparent 100%)',
        }}
      />
      <div
        className="absolute top-0 left-0 origin-top-left rounded-[20px]"
        style={{
          transform: 'rotate(-45deg) translate(-180%, -70%)',
          width: '220px',
          height: '1280px',
          background:
            'radial-gradient(50% 50% at 50% 50%, hsla(0, 0%, 85%, 0.04) 0, hsla(0, 0%, 45%, 0.015) 80%, transparent 100%)',
        }}
      />
    </div>
  );
}
