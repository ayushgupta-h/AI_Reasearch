import React from 'react';

interface RouteFallbackProps {
  label?: string;
}

/**
 * Stable layout skeleton displayed while lazy-loaded routes resolve.
 * Announces busy state cleanly and avoids layout shift.
 */
export function RouteFallback({ label = 'Loading view…' }: RouteFallbackProps) {
  return (
    <div
      role="status"
      aria-busy="true"
      aria-live="polite"
      className="mx-auto w-full max-w-6xl animate-pulse space-y-5 px-6 py-8"
    >
      <span className="sr-only">{label}</span>
      <div className="flex items-center justify-between">
        <div className="h-7 w-56 rounded-lg bg-[#1A1A1A]" />
        <div className="h-9 w-32 rounded-lg bg-[#1A1A1A]" />
      </div>
      <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
        <div className="h-28 rounded-2xl border border-[#222222] bg-[#111111]" />
        <div className="h-28 rounded-2xl border border-[#222222] bg-[#111111]" />
        <div className="h-28 rounded-2xl border border-[#222222] bg-[#111111]" />
      </div>
      <div className="h-64 rounded-2xl border border-[#222222] bg-[#111111]" />
    </div>
  );
}

export default RouteFallback;
