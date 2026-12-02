/**
 * Research AI Quest — Landing Page Orchestrator
 * Warm Editorial Dark layout combining ultra-smooth Lenis navigation,
 * Framer Motion pinned horizontal discovery, consolidated walkthrough,
 * document analyzer, product showcase, and rigor proof points.
 */

import React from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../providers/Auth';
import { useLenisScroll } from '@/hooks/useGSAP/useLenisScroll';
import { ScrollProgressBar } from '@/components/animations/ScrollProgressBar';
import { LandingNavbar } from '@/components/landing/LandingNavbar';
import { HeroSection } from '@/components/landing/HeroSection';
import { SourceDiscoverySection } from '@/components/landing/SourceDiscoverySection';
import { HowItWorksSection } from '@/components/landing/HowItWorksSection';
import { DocumentAnalyzerSection } from '@/components/landing/DocumentAnalyzerSection';
import { ProductShowcaseSection } from '@/components/landing/ProductShowcaseSection';
import { SynthesisAndFollowUpSection } from '@/components/landing/SynthesisAndFollowUpSection';
import { FinalCtaSection } from '@/components/landing/FinalCtaSection';

export function LandingPage() {
  const navigate = useNavigate();
  const { user } = useAuth();
  const { scrollTo } = useLenisScroll();

  const enterWorkspace = () => navigate('/app/new');

  return (
    <div
      id="top"
      className="min-h-screen bg-[#0F0F0E] text-[#F4F3EF] selection:bg-[#D97706]/25 selection:text-[#F4F3EF]"
    >
      <ScrollProgressBar />

      <LandingNavbar
        isAuthenticated={Boolean(user)}
        onEnterWorkspace={enterWorkspace}
        onNavigateSection={(selector) => scrollTo(selector === '#top' ? 0 : selector)}
      />

      <main>
        <HeroSection
          onStartResearch={enterWorkspace}
          onExplorePipeline={() => scrollTo('#how-it-works')}
        />
        <SourceDiscoverySection />
        <HowItWorksSection />
        <DocumentAnalyzerSection />
        <ProductShowcaseSection onLaunchWorkspace={enterWorkspace} />
        <SynthesisAndFollowUpSection />
        <FinalCtaSection
          onLaunchWorkspace={enterWorkspace}
          onScrollTop={() => scrollTo(0)}
        />
      </main>
    </div>
  );
}
