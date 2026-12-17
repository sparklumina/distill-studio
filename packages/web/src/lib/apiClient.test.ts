import { describe, expect, it, vi } from 'vitest';
import { ApiClient, ApiError, cliFor } from './apiClient';

function jsonResponse(body: unknown, status = 200, headers: Record<string, string> = {}) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json', ...headers },
  });
}

function clientWith(fetchImpl: typeof fetch) {
  return new ApiClient({ baseUrl: 'http://127.0.0.1:8427/', fetchImpl });
}

describe('ApiClient', () => {
  it('joins base url and path without duplicate slashes', async () => {
    const fetchImpl = vi.fn().mockResolvedValue(jsonResponse({ ok: true }));
    const client = clientWith(fetchImpl as unknown as typeof fetch);
    await client.get('/api/meta');
    expect(fetchImpl).toHaveBeenCalledWith(
      'http://127.0.0.1:8427/api/meta',
      expect.objectContaining({ method: 'GET' }),
    );
  });

  it('parses the documented error envelope', async () => {
    const fetchImpl = vi.fn().mockResolvedValue(
      jsonResponse(
        {
          error: {
            code: 'invalid_value',
            message: '`step` must be between 1 and 7.',
            hint: 'The wizard has seven steps.',
            field_path: 'step',
            did_you_mean: '3',
          },
        },
        400,
      ),
    );
    const client = clientWith(fetchImpl as unknown as typeof fetch);
    const error = await client.get('/api/wizard').catch((caught: unknown) => caught);
    expect(error).toBeInstanceOf(ApiError);
    const failure = error as ApiError;
    expect(failure.status).toBe(400);
    expect(failure.code).toBe('invalid_value');
    expect(failure.hint).toBe('The wizard has seven steps.');
    expect(failure.fieldPath).toBe('step');
    expect(failure.didYouMean).toBe('3');
    expect(failure.transport).toBe(false);
  });

  it('exposes the active run id of a 409 run_in_progress', async () => {
    const fetchImpl = vi.fn().mockResolvedValue(
      jsonResponse(
        {
          error: { code: 'run_in_progress', message: 'A run is active.', hint: 'Wait for it.' },
          data: { run_id: 'run-20261216-04' },
        },
        409,
      ),
    );
    const client = clientWith(fetchImpl as unknown as typeof fetch);
    const error = (await client.post('/api/runs', {}).catch((caught) => caught)) as ApiError;
    expect(error.conflictRunId).toBe('run-20261216-04');
    expect(error.conflictSha).toBeNull();
  });

  it('exposes the disk sha of a 409 config_changed', async () => {
    const fetchImpl = vi.fn().mockResolvedValue(
      jsonResponse(
        {
          error: { code: 'config_changed', message: 'Configuration changed.' },
          data: { sha: 'f'.repeat(64) },
        },
        409,
      ),
    );
    const client = clientWith(fetchImpl as unknown as typeof fetch);
    const error = (await client.post('/api/config/raw', {}).catch((caught) => caught)) as ApiError;
    expect(error.conflictSha).toBe('f'.repeat(64));
    expect(error.conflictRunId).toBeNull();
  });

  it('keeps the request id for support messages', async () => {
    const fetchImpl = vi.fn().mockResolvedValue(
      jsonResponse({ error: { code: 'internal_error', message: 'boom' } }, 500, {
        'X-Request-Id': 'req-abc',
      }),
    );
    const client = clientWith(fetchImpl as unknown as typeof fetch);
    const error = (await client.get('/api/x').catch((caught) => caught)) as ApiError;
    expect(error.requestId).toBe('req-abc');
  });

  it('reports a transport failure when fetch rejects', async () => {
    const fetchImpl = vi.fn().mockRejectedValue(new Error('connection refused'));
    const client = clientWith(fetchImpl as unknown as typeof fetch);
    const error = (await client.get('/api/meta').catch((caught) => caught)) as ApiError;
    expect(error.transport).toBe(true);
    expect(error.code).toBe('network_error');
    expect(cliFor(error.code)).toBe('distill-studio status --json');
  });

  it('aborts a request and maps it to the aborted code', async () => {
    const fetchImpl = vi.fn().mockImplementation((_url: string, init: RequestInit) => {
      return new Promise((_resolve, reject) => {
        init.signal?.addEventListener('abort', () => reject(new Error('aborted')));
      });
    });
    const client = clientWith(fetchImpl as unknown as typeof fetch);
    const controller = new AbortController();
    const pending = client.get('/api/runs', { signal: controller.signal });
    controller.abort();
    const error = (await pending.catch((caught) => caught)) as ApiError;
    expect(error.code).toBe('aborted');
  });

  it('times out long requests', async () => {
    const fetchImpl = vi.fn().mockImplementation((_url: string, init: RequestInit) => {
      return new Promise((_resolve, reject) => {
        init.signal?.addEventListener('abort', () => reject(new Error('aborted')));
      });
    });
    const client = clientWith(fetchImpl as unknown as typeof fetch);
    const error = (await client
      .get('/api/meta', { timeoutMs: 5 })
      .catch((caught) => caught)) as ApiError;
    expect(error.code).toBe('timeout');
  });

  it('sends a bearer token only when one is supplied', async () => {
    const fetchImpl = vi.fn().mockImplementation(() => Promise.resolve(jsonResponse({ ok: true })));
    const client = clientWith(fetchImpl as unknown as typeof fetch);
    await client.get('/api/meta', { token: 'token-value' });
    const headers = (fetchImpl.mock.calls[0][1] as RequestInit).headers as Record<string, string>;
    expect(headers.Authorization).toBe('Bearer token-value');
    await client.get('/api/meta');
    const plain = (fetchImpl.mock.calls[1][1] as RequestInit).headers as Record<string, string>;
    expect(plain.Authorization).toBeUndefined();
  });

  it('exposes the rollback pointer of a failed gateway switch', async () => {
    const sha = 'b'.repeat(64);
    const fetchImpl = vi.fn().mockResolvedValue(
      jsonResponse(
        {
          error: { code: 'engine_failed', message: '预热失败。', hint: '检查显存。' },
          rolled_back: true,
          previous: { model: 'demo-model-v1', sha, ckpt_path: 'work/runs/run-1/ckpt' },
        },
        500,
      ),
    );
    const client = clientWith(fetchImpl as unknown as typeof fetch);
    const error = (await client
      .post('/api/inference/lines/demo/switch', { candidate: 'ckpt-1' })
      .catch((caught) => caught)) as ApiError;
    expect(error.rolledBack).toBe(true);
    expect(error.previous).toEqual({
      model: 'demo-model-v1',
      sha,
      ckpt_path: 'work/runs/run-1/ckpt',
    });
    expect(error.hint).toBe('检查显存。');
  });

  it('defaults to no rollback when the server did not report one', async () => {
    const fetchImpl = vi
      .fn()
      .mockResolvedValue(
        jsonResponse({ error: { code: 'line_unavailable', message: '暂不可用。' } }, 503),
      );
    const client = clientWith(fetchImpl as unknown as typeof fetch);
    const error = (await client
      .post('/api/inference/lines/demo/switch', { candidate: 'ckpt-1' })
      .catch((caught) => caught)) as ApiError;
    expect(error.rolledBack).toBe(false);
    expect(error.previous).toBeNull();
  });
});
