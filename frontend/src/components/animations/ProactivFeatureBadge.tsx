/**
 * ProactivFeatureBadge — 3D-tilted section icon pedestal with cyan luminous bottom hairline.
 */

import React from 'react';
import { cn } from '@/lib/utils';

interface ProactivFeatureBadgeProps {
  icon: React.ComponentType<{ className?: string }>;
  className?: string;
}

export function ProactivFeatureBadge({ icon: Icon, className }: ProactivFeatureBadgeProps) {
  return (
    <div
      className={cn('[perspective:400px] [transform-style:preserve-3d]', className)}
      aria-hidden="true"
    >
      <div
        className="relative mx-auto h-12 w-12 rounded-md bg-gradient-to-b from-neutral-700 to-neutral-950 p-[3px]"
        style={{ transform: 'rotateX(25deg)', transformOrigin: 'center' }}
      >
        <div className="relative z-20 flex h-full w-full items-center justify-center overflow-hidden rounded-[5px] bg-[#0B0B0B]">
          <Icon className="h-5 w-5 text-cyan-400" />
        </div>
        <div className="absolute inset-x-0 bottom-0 z-30 mx-auto h-3 w-full rounded-full bg-neutral-600/45 blur-md" />
        <div className="absolute inset-x-0 bottom-0 z-30 mx-auto h-px w-[65%] bg-gradient-to-r from-transparent via-cyan-400 to-transparent" />
        <div className="absolute inset-x-0 bottom-0 z-30 mx-auto h-[6px] w-[65%] bg-gradient-to-r from-transparent via-cyan-500/70 to-transparent blur-sm" />
      </div>
    </div>
  );
}
