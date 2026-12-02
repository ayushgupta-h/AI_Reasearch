import React, { Component, type ErrorInfo, type ReactNode } from 'react';
import { AlertTriangle, RefreshCw, Home } from 'lucide-react';

interface AppErrorBoundaryProps {
  children: ReactNode;
  fallbackTitle?: string;
}

interface AppErrorBoundaryState {
  hasError: boolean;
  errorMessage: string;
}

/**
 * Accessible top-level/route error boundary with WCAG-compliant alert
 * announcements and non-destructive recovery actions.
 */
export class AppErrorBoundary extends Component<AppErrorBoundaryProps, AppErrorBoundaryState> {
  constructor(props: AppErrorBoundaryProps) {
    super(props);
    this.state = {
      hasError: false,
      errorMessage: '',
    };
  }

  static getDerivedStateFromError(error: Error): AppErrorBoundaryState {
    return {
      hasError: true,
      errorMessage: error?.message || 'An unexpected rendering error occurred.',
    };
  }

  componentDidCatch(error: Error, errorInfo: ErrorInfo): void {
    console.error('[AppErrorBoundary]', error, errorInfo);
  }

  private handleReset = (): void => {
    this.setState({ hasError: false, errorMessage: '' });
  };

  render(): ReactNode {
    if (!this.state.hasError) {
      return this.props.children;
    }

    return (
      <div
        role="alert"
        aria-live="assertive"
        className="flex min-h-[320px] w-full items-center justify-center p-6"
      >
        <div className="w-full max-w-md rounded-2xl border border-[#2B2B2B] bg-[#0E0E0E] p-6 text-left shadow-xl">
          <div className="mb-4 flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl border border-red-500/30 bg-red-500/10 text-red-400">
              <AlertTriangle className="h-5 w-5" aria-hidden="true" />
            </div>
            <div>
              <h2 className="text-base font-semibold text-white">
                {this.props.fallbackTitle || 'Something went wrong'}
              </h2>
              <p className="text-xs text-[#9E9E9E]">
                The rest of the application remains intact.
              </p>
            </div>
          </div>

          <p className="mb-5 rounded-lg border border-[#242424] bg-[#141414] px-3 py-2 font-mono text-xs text-[#D4D4D4]">
            {this.state.errorMessage}
          </p>

          <div className="flex flex-wrap items-center gap-2.5">
            <button
              type="button"
              onClick={this.handleReset}
              className="inline-flex items-center gap-1.5 rounded-lg bg-white px-3.5 py-2 text-xs font-medium text-black transition-opacity hover:opacity-90 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-white"
            >
              <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
              Try again
            </button>
            <a
              href="#/app/new"
              onClick={this.handleReset}
              className="inline-flex items-center gap-1.5 rounded-lg border border-[#303030] bg-[#161616] px-3.5 py-2 text-xs font-medium text-[#E5E5E5] transition-colors hover:border-[#4A4A4A] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-white"
            >
              <Home className="h-3.5 w-3.5" aria-hidden="true" />
              Return to workspace
            </a>
          </div>
        </div>
      </div>
    );
  }
}

export default AppErrorBoundary;
