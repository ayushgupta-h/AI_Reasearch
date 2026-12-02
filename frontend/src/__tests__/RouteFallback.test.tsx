import React from 'react';
import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { RouteFallback } from '../components/RouteFallback';

describe('RouteFallback', () => {
  it('announces loading state accessibly', () => {
    render(<RouteFallback label="Loading projects workspace…" />);
    const status = screen.getByRole('status');
    expect(status).toHaveAttribute('aria-busy', 'true');
    expect(screen.getByText('Loading projects workspace…')).toBeInTheDocument();
  });
});
