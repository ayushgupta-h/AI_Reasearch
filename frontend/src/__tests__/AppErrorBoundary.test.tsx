import React from 'react';
import { describe, expect, it, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { AppErrorBoundary } from '../components/AppErrorBoundary';

function ExplodingChild({ control }: { control: { shouldThrow: boolean } }) {
  if (control.shouldThrow) {
    throw new Error('Synthetic UI crash');
  }
  return <div>Recovered view</div>;
}

describe('AppErrorBoundary', () => {
  it('renders accessible alert fallback and recovers on retry', () => {
    const spy = vi.spyOn(console, 'error').mockImplementation(() => {});
    const control = { shouldThrow: true };

    render(
      <AppErrorBoundary fallbackTitle="Workspace Error">
        <ExplodingChild control={control} />
      </AppErrorBoundary>
    );

    const alert = screen.getByRole('alert');
    expect(alert).toBeInTheDocument();
    expect(screen.getByText('Workspace Error')).toBeInTheDocument();
    expect(screen.getByText('Synthetic UI crash')).toBeInTheDocument();

    control.shouldThrow = false;
    fireEvent.click(screen.getByRole('button', { name: /try again/i }));
    expect(screen.getByText('Recovered view')).toBeInTheDocument();

    spy.mockRestore();
  });
});
