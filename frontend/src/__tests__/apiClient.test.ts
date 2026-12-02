import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError, api, apiError, getAccessToken, streamUrl } from '../api/client';

describe('api/client', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
  });

  it('extracts access token from quest_active_session', () => {
    localStorage.setItem('quest_active_session', JSON.stringify({ access_token: 'tok-123' }));
    expect(getAccessToken()).toBe('tok-123');
  });

  it('falls back to Supabase auth token storage keys', () => {
    localStorage.setItem(
      'sb-demo-auth-token',
      JSON.stringify({ currentSession: { access_token: 'sb-tok-456' } })
    );
    expect(getAccessToken()).toBe('sb-tok-456');
  });

  it('injects Authorization Bearer header and returns JSON', async () => {
    localStorage.setItem('quest_active_session', JSON.stringify({ access_token: 'bearer-xyz' }));
    const fetchSpy = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ ok: true }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      })
    );
    vi.stubGlobal('fetch', fetchSpy);

    const res = await api.get<{ ok: boolean }>('/projects');
    expect(res.data).toEqual({ ok: true });
    expect(fetchSpy).toHaveBeenCalledTimes(1);
    const [, init] = fetchSpy.mock.calls[0];
    const headers = init.headers as Headers;
    expect(headers.get('Authorization')).toBe('Bearer bearer-xyz');
  });

  it('maps non-2xx JSON payloads into ApiError', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ detail: 'Unauthorized token', error_code: 'authentication_required' }), {
          status: 401,
          headers: { 'Content-Type': 'application/json' },
        })
      )
    );

    await expect(api.get('/sessions')).rejects.toThrow(ApiError);
    expect(apiError(new ApiError({ detail: 'Denied' }, 403))).toBe('Denied');
    expect(apiError('plain string')).toBe('plain string');
  });

  it('builds streamUrl with session id', () => {
    expect(streamUrl('abc123')).toMatch(/\/research\/abc123\/events$/);
  });
});
