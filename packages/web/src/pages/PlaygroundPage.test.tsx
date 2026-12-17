// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { AppProvider } from '../app/context';
import type { Breakpoint } from '../app/useContainerBreakpoint';
import { ToastProvider } from '../components/ui/Toast';
import { clearKey, SESSION_KEY, writeKey } from '../lib/keyStore';
import { PlaygroundPage } from './PlaygroundPage';
import {
  TEST_CONFIG,
  LocationProbe,
  currentParams,
  deferred,
  fetchCount,
  jsonResponse,
  mockFetch,
} from '../test/helpers';

const META = {
  project: { name: 'demo-project' },
  stages: [],
  model_lines: [],
  wizard: { status: 'not_started', completed_steps: [], skipped_steps: [] },
  gateway_base: 'http://gateway.test:8440',
};

const LINES = {
  reachable: true,
  lines: [
    {
      name: 'demo-line',
      mode: 'mock',
      status: 'online',
      model_name: 'demo-model',
      model: 'demo-model',
      sha: 'a'.repeat(64),
      defaults: { temperature: 0.0, top_p: 1.0, max_tokens: 256 },
    },
  ],
};

function renderPage(path = '/playground', bp: Breakpoint | null = 'lg') {
  return render(
    <div className="distill-studio-root" data-bp={bp ?? undefined}>
      <AppProvider config={TEST_CONFIG}>
        <ToastProvider>
          <MemoryRouter initialEntries={[path]}>
            <PlaygroundPage />
            <LocationProbe />
          </MemoryRouter>
        </ToastProvider>
      </AppProvider>
    </div>,
  );
}

beforeEach(() => {
  clearKey();
  sessionStorage.clear();
  mockFetch({
    'GET /api/meta': META,
    'GET /api/inference/lines': LINES,
    'POST /api/inference/proxy/v1/chat/completions': {
      choices: [{ message: { role: 'assistant', content: '你好，我是演示模型。' } }],
      meta: {
        ttft_ms: 120,
        total_ms: 480,
        prompt_tokens: 8,
        completion_tokens: 12,
        finish_reason: 'stop',
      },
    },
    'POST /api/inference/proxy/v1/infer': {
      output: 'single-output',
      meta: { ttft_ms: 40, total_ms: 90, prompt_tokens: 4, completion_tokens: 3 },
    },
  });
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  clearKey();
  sessionStorage.clear();
});

describe('PlaygroundPage', () => {
  it('disables sending while a sampling parameter is invalid', async () => {
    renderPage();
    await screen.findByRole('option', { name: /demo-line/ });
    const temperature = screen.getByLabelText(/^temperature/);
    fireEvent.change(temperature, { target: { value: '2.5' } });
    expect(temperature.getAttribute('aria-invalid')).toBe('true');
    const send = screen.getByRole('button', { name: '发送' });
    expect(send).toHaveProperty('disabled', true);
    expect(send.getAttribute('title')).toBe('先修正参数错误');
  });

  it('sends with Enter but not while an IME composition is active', async () => {
    renderPage();
    await screen.findByRole('option', { name: /demo-line/ });
    const composer = screen.getByLabelText('发送消息');
    fireEvent.change(composer, { target: { value: '你好' } });

    const composing = new KeyboardEvent('keydown', {
      key: 'Enter',
      bubbles: true,
      cancelable: true,
    });
    Object.defineProperty(composing, 'isComposing', { value: true });
    fireEvent(composer, composing);
    expect(fetch).not.toHaveBeenCalledWith(
      expect.stringContaining('/api/inference/proxy/v1/chat/completions'),
      expect.anything(),
    );

    fireEvent.keyDown(composer, { key: 'Enter' });
    await screen.findByText('你好，我是演示模型。');

    const calls = (fetch as unknown as { mock: { calls: unknown[][] } }).mock.calls;
    const chat = calls.find((call) =>
      String(call[0]).includes('/api/inference/proxy/v1/chat/completions'),
    );
    expect(chat).toBeTruthy();
    expect(String(chat?.[0])).toMatch(/^http:\/\/studio\.test:8427\/api\/inference\/proxy\//);
    const body = JSON.parse(String((chat?.[1] as RequestInit).body));
    expect(body).toMatchObject({
      model: 'demo-model',
      stream: false,
      line: 'demo-line',
      messages: [{ role: 'user', content: '你好' }],
    });
    expect(await screen.findByText('120 ms')).toBeTruthy();
  });

  it('focuses the key field after a 401 and never stores the key in localStorage', async () => {
    mockFetch({
      'GET /api/meta': META,
      'GET /api/inference/lines': LINES,
      'POST /api/inference/proxy/v1/chat/completions': {
        status: 401,
        body: {
          error: {
            code: 'unauthorized',
            message: 'Missing or invalid bearer token.',
            hint: 'Provide an inference-scoped key.',
          },
        },
      },
    });
    renderPage();
    await screen.findByRole('option', { name: /demo-line/ });

    const keyInput = screen.getByLabelText('Bearer 密钥');
    fireEvent.change(keyInput, { target: { value: 'session-only-key' } });
    fireEvent.change(screen.getByLabelText('发送消息'), { target: { value: 'hi' } });
    fireEvent.click(screen.getByRole('button', { name: '发送' }));

    expect(await screen.findByText('需要访问令牌（401）。请输入 infer key。')).toBeTruthy();
    // The server speaks English; the page explains it in local wording too.
    expect(screen.getByText(/还没有填写 infer key/)).toBeTruthy();
    expect(keyInput.getAttribute('aria-invalid')).toBe('true');
    expect(sessionStorage.getItem(SESSION_KEY)).toBe('session-only-key');
    expect(localStorage.getItem(SESSION_KEY)).toBeNull();
    await waitFor(() => expect(document.activeElement).toBe(keyInput));

    const calls = (fetch as unknown as { mock: { calls: unknown[][] } }).mock.calls;
    const chat = calls.find((call) =>
      String(call[0]).includes('/api/inference/proxy/v1/chat/completions'),
    );
    const headers = (chat?.[1] as RequestInit).headers as Record<string, string>;
    expect(headers.Authorization).toBe('Bearer session-only-key');
    // A rejected key is never resent automatically.
    expect(fetchCount('POST /api/inference/proxy/v1/chat/completions')).toBe(1);

    fireEvent.click(screen.getByRole('button', { name: '清除' }));
    expect(sessionStorage.getItem(SESSION_KEY)).toBeNull();
  });

  it('writes the key to sessionStorage as it is typed and clears an empty field', async () => {
    renderPage();
    await screen.findByRole('option', { name: /demo-line/ });
    const keyInput = screen.getByLabelText('Bearer 密钥');

    fireEvent.change(keyInput, { target: { value: 'typed-key' } });
    expect(sessionStorage.getItem(SESSION_KEY)).toBe('typed-key');
    expect(localStorage.getItem(SESSION_KEY)).toBeNull();

    fireEvent.change(keyInput, { target: { value: '' } });
    expect(sessionStorage.getItem(SESSION_KEY)).toBeNull();
  });

  it('keeps the last answer and marks it stale when a later send fails', async () => {
    let calls = 0;
    mockFetch({
      'GET /api/meta': META,
      'GET /api/inference/lines': LINES,
      'POST /api/inference/proxy/v1/chat/completions': {
        handler: () =>
          ++calls === 1
            ? jsonResponse({
                choices: [{ message: { role: 'assistant', content: '第一条回答' } }],
                meta: { total_ms: 120 },
              })
            : jsonResponse({ error: { code: 'internal_error', message: '上游错误。' } }, 500),
      },
    });
    renderPage();
    await screen.findByRole('option', { name: /demo-line/ });

    fireEvent.change(screen.getByLabelText('发送消息'), { target: { value: 'hi' } });
    fireEvent.click(screen.getByRole('button', { name: '发送' }));
    expect(await screen.findByText('第一条回答')).toBeTruthy();

    fireEvent.change(screen.getByLabelText('发送消息'), { target: { value: 'again' } });
    fireEvent.click(screen.getByRole('button', { name: '发送' }));
    expect(await screen.findByText(/上次结果 · \d{2}:\d{2}:\d{2}/)).toBeTruthy();
    // The old answer stays on screen instead of being replaced by the error.
    expect(screen.getByText('第一条回答')).toBeTruthy();
    expect(screen.getByText('最近一次响应')).toBeTruthy();
  });

  const MAPPED_STATUSES: Array<[number, string]> = [
    [403, '密钥权限不足（403）。'],
    [422, '请求参数不合法（422）。'],
    [429, '请求过于频繁（429）。'],
    [502, '推理网关不可达（502）。'],
    [503, '推理上游不可用（503）。'],
    [504, '推理超时（504）。'],
  ];

  it.each(MAPPED_STATUSES)('maps a %i failure to local copy', async (status, title) => {
    mockFetch({
      'GET /api/meta': META,
      'GET /api/inference/lines': LINES,
      'POST /api/inference/proxy/v1/chat/completions': {
        status,
        body: { error: { code: 'gateway_error', message: 'gateway said no' } },
      },
    });
    renderPage();
    await screen.findByRole('option', { name: /demo-line/ });
    fireEvent.change(screen.getByLabelText('发送消息'), { target: { value: 'hi' } });
    fireEvent.click(screen.getByRole('button', { name: '发送' }));

    expect(await screen.findByText(title)).toBeTruthy();
    expect(screen.getByText(/gateway said no/)).toBeTruthy();
    expect(fetchCount('POST /api/inference/proxy/v1/chat/completions')).toBe(1);
  });

  it('omits unset parameters instead of sending empty strings', async () => {
    renderPage();
    await screen.findByRole('option', { name: /demo-line/ });
    fireEvent.change(screen.getByLabelText('发送消息'), { target: { value: 'hi' } });
    fireEvent.click(screen.getByRole('button', { name: '发送' }));
    await screen.findByText('你好，我是演示模型。');
    const calls = (fetch as unknown as { mock: { calls: unknown[][] } }).mock.calls;
    const chat = calls.find((call) =>
      String(call[0]).includes('/api/inference/proxy/v1/chat/completions'),
    );
    const body = JSON.parse(String((chat?.[1] as RequestInit).body));
    expect(body).not.toHaveProperty('temperature');
    expect(body).not.toHaveProperty('top_p');
    expect(body).not.toHaveProperty('max_tokens');
  });

  it('uses the single-turn endpoint and shows its meta', async () => {
    renderPage();
    await screen.findByRole('option', { name: /demo-line/ });
    fireEvent.click(screen.getByRole('button', { name: '单轮' }));
    fireEvent.change(screen.getByLabelText('输入'), { target: { value: 'classify me' } });
    fireEvent.click(screen.getByRole('button', { name: '发送' }));
    await screen.findByText('single-output');
    expect(screen.getByText('40 ms')).toBeTruthy();
  });

  it('rejects a fractional max_tokens before sending', async () => {
    renderPage();
    await screen.findByRole('option', { name: /demo-line/ });
    const maxTokens = screen.getByLabelText(/^max_tokens/);
    fireEvent.change(maxTokens, { target: { value: '1.5' } });

    expect(maxTokens.getAttribute('aria-invalid')).toBe('true');
    expect(screen.getByText('max_tokens必须是整数。')).toBeTruthy();
    const send = screen.getByRole('button', { name: '发送' });
    expect(send).toHaveProperty('disabled', true);
    expect(fetchCount('POST /api/inference/proxy/v1/chat/completions')).toBe(0);
  });

  it('switches the single-turn result between Formatted and Raw', async () => {
    mockFetch({
      'GET /api/meta': META,
      'GET /api/inference/lines': LINES,
      'POST /api/inference/proxy/v1/infer': {
        handler: () =>
          new Response(
            JSON.stringify({ output: 'single-output', meta: { ttft_ms: 40, total_ms: 90 } }),
            {
              status: 200,
              headers: { 'Content-Type': 'application/json', 'X-Request-Id': 'req-single' },
            },
          ),
      },
    });
    const view = renderPage();
    await screen.findByRole('option', { name: /demo-line/ });
    fireEvent.click(screen.getByRole('button', { name: '单轮' }));
    fireEvent.change(screen.getByLabelText('输入'), { target: { value: 'classify me' } });
    fireEvent.click(screen.getByRole('button', { name: '发送' }));

    expect(await screen.findByText('single-output')).toBeTruthy();
    expect(screen.getByText('req-single')).toBeTruthy();
    expect(view.container.querySelector('.ds-codeblock')?.textContent).toBe('single-output');

    fireEvent.click(screen.getByRole('button', { name: 'Raw' }));
    const raw = view.container.querySelector('.ds-codeblock')?.textContent ?? '';
    expect(raw).toContain('"output": "single-output"');
    expect(raw).toContain('"total_ms": 90');

    fireEvent.click(screen.getByRole('button', { name: 'Formatted' }));
    expect(view.container.querySelector('.ds-codeblock')?.textContent).toBe('single-output');
  });

  it('shows every meta row, using — for fields the gateway omitted', async () => {
    mockFetch({
      'GET /api/meta': META,
      'GET /api/inference/lines': LINES,
      'POST /api/inference/proxy/v1/chat/completions': {
        body: {
          choices: [{ message: { role: 'assistant', content: 'ok' } }],
          meta: { total_ms: 50 },
        },
      },
    });
    renderPage();
    await screen.findByRole('option', { name: /demo-line/ });
    fireEvent.change(screen.getByLabelText('发送消息'), { target: { value: 'hi' } });
    fireEvent.click(screen.getByRole('button', { name: '发送' }));

    expect(await screen.findByText('ok')).toBeTruthy();
    expect(screen.getByText('总耗时')).toBeTruthy();
    expect(screen.getByText('50 ms')).toBeTruthy();
    // model, sha, ttft, tokens, finish reason and the request id are unknown.
    expect(screen.getAllByText('—').length).toBeGreaterThanOrEqual(3);
  });

  it('labels parameter defaults and restores them from the line config', async () => {
    renderPage();
    await screen.findByRole('option', { name: /demo-line/ });
    expect(screen.getByText('默认 0.0')).toBeTruthy();
    expect(screen.getByText('默认 1.0')).toBeTruthy();
    expect(screen.getByText('默认 256')).toBeTruthy();

    fireEvent.change(screen.getByLabelText(/^max_tokens/), { target: { value: '12' } });
    fireEvent.click(screen.getByRole('button', { name: '恢复默认' }));
    expect((screen.getByLabelText(/^temperature/) as HTMLInputElement).value).toBe('0.0');
    expect((screen.getByLabelText(/^top_p/) as HTMLInputElement).value).toBe('1.0');
    expect((screen.getByLabelText(/^max_tokens/) as HTMLInputElement).value).toBe('256');
  });

  it('keeps the parameters in a sticky side panel when the shell is lg', async () => {
    const view = renderPage('/playground', 'lg');
    await screen.findByRole('option', { name: /demo-line/ });
    expect(view.container.querySelector('.ds-pg-params')).toBeTruthy();
    expect(view.container.querySelector('.ds-pg-layout')).toBeTruthy();
    expect(screen.queryByRole('button', { name: '参数' })).toBeNull();
  });

  it('follows the root container breakpoint, not the inner content width', async () => {
    // A wide viewport whose shell is narrower than 1024 must still collapse.
    const original = window.innerWidth;
    Object.defineProperty(window, 'innerWidth', { configurable: true, value: 1280 });
    try {
      const view = renderPage('/playground', 'md');
      const toggle = await screen.findByRole('button', { name: '参数' });
      expect(view.container.querySelector('.ds-pg-params')).toBeNull();
      expect(toggle).toBeTruthy();
    } finally {
      Object.defineProperty(window, 'innerWidth', { configurable: true, value: original });
    }
  });

  it('keeps two columns when the shell is lg even if the inner content is narrow', async () => {
    const original = window.innerWidth;
    Object.defineProperty(window, 'innerWidth', { configurable: true, value: 900 });
    try {
      const view = renderPage('/playground', 'lg');
      await screen.findByRole('option', { name: /demo-line/ });
      expect(view.container.querySelector('.ds-pg-params')).toBeTruthy();
      expect(screen.queryByRole('button', { name: '参数' })).toBeNull();
    } finally {
      Object.defineProperty(window, 'innerWidth', { configurable: true, value: original });
    }
  });

  it('reacts when the shell root updates data-bp', async () => {
    const view = renderPage('/playground', 'md');
    await screen.findByRole('button', { name: '参数' });
    const root = view.container.querySelector('.distill-studio-root') as HTMLElement;

    root.dataset.bp = 'lg';
    await waitFor(() => expect(view.container.querySelector('.ds-pg-params')).toBeTruthy());
    expect(screen.queryByRole('button', { name: '参数' })).toBeNull();
  });

  it('moves the parameters into a drawer below the lg shell breakpoint', async () => {
    const view = renderPage('/playground', 'md');
    const toggle = await screen.findByRole('button', { name: '参数' });
    expect(view.container.querySelector('.ds-pg-params')).toBeNull();

    toggle.focus();
    fireEvent.click(toggle);
    const dialog = await screen.findByRole('dialog', { name: '参数' });
    expect(dialog.textContent).toContain('请求参数；修改后下次发送生效。');
    expect(within(dialog).getByRole('option', { name: /demo-line/ })).toBeTruthy();
    fireEvent.change(within(dialog).getByLabelText(/^temperature/), {
      target: { value: '0.2' },
    });

    fireEvent.keyDown(document, { key: 'Escape' });
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    // The drawer is modal: Escape closes it and focus returns to the toggle.
    await waitFor(() => expect(document.activeElement).toBe(toggle));
    expect(screen.queryByLabelText(/^temperature/)).toBeNull();
  });
});

describe('Playground key storage', () => {
  it('restores a session key into the field', async () => {
    writeKey('restored-key');
    renderPage();
    await screen.findByRole('option', { name: /demo-line/ });
    expect((screen.getByLabelText('Bearer 密钥') as HTMLInputElement).value).toBe('restored-key');
  });

  it('keeps the gateway host derived from the API host', async () => {
    renderPage();
    await screen.findByRole('option', { name: /demo-line/ });
    expect(screen.getByText('http://gateway.test:8440')).toBeTruthy();
  });
});

describe('PlaygroundPage line states', () => {
  it('shows a busy panel while the lines load, then the picker', async () => {
    const held = deferred<Response>();
    mockFetch({
      'GET /api/meta': META,
      'GET /api/inference/lines': { handler: () => held.promise },
    });
    const view = renderPage();
    expect(view.container.querySelector('[aria-busy="true"]')).toBeTruthy();
    expect(screen.getAllByRole('status').some((node) => node.textContent === '模型线加载中…')).toBe(
      true,
    );

    held.resolve(jsonResponse(LINES));
    expect(await screen.findByRole('option', { name: /demo-line/ })).toBeTruthy();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('reports a line failure and retries instead of pretending there are no lines', async () => {
    let failing = true;
    mockFetch({
      'GET /api/meta': META,
      'GET /api/inference/lines': {
        handler: () =>
          failing
            ? jsonResponse({ error: { code: 'internal_error', message: '读取模型线失败。' } }, 500)
            : jsonResponse(LINES),
      },
    });
    renderPage();
    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toContain('无法加载模型线');
    expect(screen.queryByText('没有可用模型线')).toBeNull();

    failing = false;
    fireEvent.click(screen.getByRole('button', { name: '重试' }));
    expect(await screen.findByRole('option', { name: /demo-line/ })).toBeTruthy();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('disables sending when the config has no usable line', async () => {
    mockFetch({
      'GET /api/meta': META,
      'GET /api/inference/lines': { reachable: true, lines: [] },
    });
    renderPage();
    expect(await screen.findByText('没有可用模型线')).toBeTruthy();
    fireEvent.change(screen.getByLabelText('发送消息'), { target: { value: 'hi' } });
    const send = screen.getByRole('button', { name: '发送' });
    expect(send).toHaveProperty('disabled', true);
    expect(send.getAttribute('title')).toBe('没有可用的模型 id');
  });
});

describe('PlaygroundPage conversation and line controls', () => {
  const TWO_LINES = {
    reachable: true,
    lines: [
      LINES.lines[0],
      {
        name: 'alt-line',
        mode: 'mock',
        status: 'online',
        model_name: 'alt-model',
        model: 'alt-model',
        sha: 'b'.repeat(64),
        defaults: { temperature: 0.5, top_p: 0.9, max_tokens: 128 },
      },
    ],
  };

  it('reads and writes mode and line in the URL', async () => {
    renderPage('/playground?mode=single&line=demo-line');
    const single = await screen.findByRole('button', { name: '单轮' });
    expect(single.getAttribute('aria-pressed')).toBe('true');
    expect((screen.getByLabelText('模型线') as HTMLSelectElement).value).toBe('demo-line');

    fireEvent.click(screen.getByRole('button', { name: '对话' }));
    await waitFor(() => expect(currentParams().get('mode')).toBeNull());
    fireEvent.click(screen.getByRole('button', { name: '单轮' }));
    await waitFor(() => expect(currentParams().get('mode')).toBe('single'));
  });

  it('confirms a line switch and restores that line defaults', async () => {
    mockFetch({ 'GET /api/meta': META, 'GET /api/inference/lines': TWO_LINES });
    renderPage('/playground?line=demo-line');
    const select = (await screen.findByLabelText('模型线')) as HTMLSelectElement;
    await waitFor(() => expect(select.value).toBe('demo-line'));

    fireEvent.change(select, { target: { value: 'alt-line' } });
    expect(await screen.findByText('切换模型线')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '切换' }));

    await waitFor(() => expect(currentParams().get('line')).toBe('alt-line'));
    expect(select.value).toBe('alt-line');
    expect((screen.getByLabelText(/^temperature/) as HTMLInputElement).value).toBe('0.5');
  });

  it('starts a new conversation only after confirmation', async () => {
    renderPage();
    const composer = await screen.findByLabelText('发送消息');
    fireEvent.change(composer, { target: { value: 'hi' } });
    fireEvent.click(screen.getByRole('button', { name: '新对话' }));
    expect(await screen.findByRole('dialog', { name: '开始新对话' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '取消' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect((screen.getByLabelText('发送消息') as HTMLTextAreaElement).value).toBe('hi');
  });

  it('fills the composer from a sample prompt', async () => {
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: '概括这段文本' }));
    expect((screen.getByLabelText('发送消息') as HTMLTextAreaElement).value).toBe('概括这段文本');
  });
});
