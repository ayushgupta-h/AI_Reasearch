/**
 * Research AI Quest — Server-Sent Events (SSE) Stream Subscriber
 */

import { API_BASE } from '../api/endpoints';
import { tryRefreshAccessToken } from '../api/client';

export interface SSEMessage {
  id?: string;
  event: string;
  message?: string;
  data: Record<string, unknown>;
}

export interface StreamSSEOptions {
  method?: 'GET' | 'POST';
  body?: unknown;
  token?: string | null;
  lastEventId?: string | null;
  signal?: AbortSignal;
  onMessage: (msg: SSEMessage) => void;
}

function buildStreamEndpoint(
  url: string,
  token?: string | null,
  lastEventId?: string | null
): string {
  let endpoint = url.startsWith('http') ? url : `${API_BASE}${url.startsWith('/') ? '' : '/'}${url}`;
  const params = new URLSearchParams();
  if (token) params.set('token', token);
  if (lastEventId) params.set('last_event_id', lastEventId);
  const qs = params.toString();
  if (qs) {
    endpoint += (endpoint.includes('?') ? '&' : '?') + qs;
  }
  return endpoint;
}

async function extractSseErrorMessage(res: Response): Promise<string> {
  try {
    const rawText = await res.text();
    if (rawText) {
      try {
        const parsed = JSON.parse(rawText) as { detail?: unknown; message?: unknown };
        if (typeof parsed?.detail === 'string' && parsed.detail.trim()) {
          return parsed.detail.trim();
        }
        if (Array.isArray(parsed?.detail) && parsed.detail.length > 0) {
          const formatted = parsed.detail
            .map((entry: any) => {
              const loc = Array.isArray(entry?.loc) ? String(entry.loc[entry.loc.length - 1] ?? '') : '';
              const msg = typeof entry?.msg === 'string' ? entry.msg : JSON.stringify(entry);
              return loc ? `${loc}: ${msg}` : msg;
            })
            .filter(Boolean)
            .join('; ');
          if (formatted) return formatted;
        }
        if (typeof parsed?.message === 'string' && parsed.message.trim()) {
          return parsed.message.trim();
        }
      } catch (_) {
        if (rawText.trim()) return rawText.trim().slice(0, 300);
      }
    }
  } catch (_) {}
  return res.statusText || 'Request rejected';
}

export async function streamSSE(url: string, options: StreamSSEOptions): Promise<void> {
  const { token, lastEventId, signal, onMessage, method = 'GET', body } = options;

  const serializedBody = body ? JSON.stringify(body) : undefined;

  const doFetch = (activeToken?: string | null) => {
    const streamEndpoint = buildStreamEndpoint(url, activeToken, lastEventId);
    const headers = new Headers();
    if (activeToken) headers.set('Authorization', `Bearer ${activeToken}`);
    if (lastEventId) headers.set('Last-Event-ID', lastEventId);
    headers.set('Accept', 'text/event-stream');
    if (serializedBody) headers.set('Content-Type', 'application/json');

    return fetch(streamEndpoint, {
      method,
      headers,
      body: serializedBody,
      signal,
    });
  };

  let res = await doFetch(token);

  if (res.status === 401 && token) {
    const refreshedToken = await tryRefreshAccessToken();
    if (refreshedToken) {
      res = await doFetch(refreshedToken);
    }
  }

  if (!res.ok) {
    const detail = await extractSseErrorMessage(res);
    throw new Error(`SSE stream connection failed (${res.status}): ${detail}`);
  }

  const reader = res.body?.getReader();
  if (!reader) throw new Error('Response body stream is not readable.');

  const dispatchBlock = (block: string) => {
    const trimmed = block.trim();
    if (!trimmed || trimmed.startsWith(':')) return; // skip keep-alive comments

    let eventType = 'message';
    let dataText = '';
    let eventId: string | undefined;

    for (const line of block.split('\n')) {
      if (line.startsWith(':')) continue;
      if (line.startsWith('event:')) {
        eventType = line.slice(6).trim();
      } else if (line.startsWith('data:')) {
        dataText += (dataText ? '\n' : '') + line.slice(5).trim();
      } else if (line.startsWith('id:')) {
        eventId = line.slice(3).trim();
      }
    }

    if (dataText) {
      let parsedData: Record<string, unknown> = {};
      try {
        parsedData = JSON.parse(dataText);
      } catch (_) {
        parsedData = { raw: dataText };
      }

      onMessage({
        id: eventId,
        event: eventType,
        data: parsedData,
      });
    }
  };

  const decoder = new TextDecoder();
  let buffer = '';

  while (true) {
    if (signal?.aborted) {
      await reader.cancel();
      break;
    }

    const { done, value } = await reader.read();
    if (done) {
      buffer += decoder.decode().replace(/\r\n/g, '\n');
      if (buffer.trim()) {
        for (const block of buffer.split('\n\n')) {
          dispatchBlock(block);
        }
      }
      break;
    }

    buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, '\n');
    const blocks = buffer.split('\n\n');
    buffer = blocks.pop() || '';

    for (const block of blocks) {
      dispatchBlock(block);
    }
  }
}
