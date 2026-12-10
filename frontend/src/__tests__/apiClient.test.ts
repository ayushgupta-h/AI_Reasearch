import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError, api, apiError, getAccessToken, streamUrl } from '../api/client';
import { streamSSE } from '../lib/sse';
import { supabase } from '../lib/supabase';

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

  it('refreshes expired session once on 401 when refresh_token exists', async () => {
    localStorage.setItem(
      'quest_active_session',
      JSON.stringify({ access_token: 'old-tok', refresh_token: 'ref-123' })
    );

    const refreshSpy = vi.spyOn(supabase.auth, 'refreshSession').mockResolvedValue({
      data: {
        session: { access_token: 'fresh-tok', refresh_token: 'ref-456' } as any,
        user: null,
      },
      error: null,
    });

    const fetchSpy = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ detail: 'Expired' }), {
          status: 401,
          headers: { 'Content-Type': 'application/json' },
        })
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ items: ['ok'] }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        })
      );
    vi.stubGlobal('fetch', fetchSpy);

    const res = await api.get<{ items: string[] }>('/sessions');
    expect(res.data).toEqual({ items: ['ok'] });
    expect(refreshSpy).toHaveBeenCalledTimes(1);
    expect(fetchSpy).toHaveBeenCalledTimes(2);
    const [, retryInit] = fetchSpy.mock.calls[1];
    expect((retryInit.headers as Headers).get('Authorization')).toBe('Bearer fresh-tok');
    expect(getAccessToken()).toBe('fresh-tok');
  });

  it('extracts readable FastAPI 422 validation messages in streamSSE errors', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            detail: [
              {
                loc: ['body', 'topic'],
                msg: 'String should have at most 4000 characters',
              },
            ],
          }),
          {
            status: 422,
            statusText: '',
            headers: { 'Content-Type': 'application/json' },
          }
        )
      )
    );

    await expect(
      streamSSE('/research', {
        method: 'POST',
        body: { topic: 'x' },
        onMessage: () => {},
      })
    ).rejects.toThrow('SSE stream connection failed (422): topic: String should have at most 4000 characters');
  });
});
