// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { AppProvider } from '../app/context';
import { ToastProvider } from '../components/ui/Toast';
import { OpsPage } from './OpsPage';
import {
  TEST_CONFIG,
  LocationProbe,
  currentLocation,
  fetchCount,
  jsonResponse,
  mockFetch,
} from '../test/helpers';

const META = {
  project: { name: 'demo-project' },
  stages: [],
  model_lines: [],
  wizard: { status: 'not_started', completed_steps: [], skipped_steps: [] },
};

const RAW = ['project:', '  name: demo-project', 'inference:', '  lines: []', ''].join('\n');

function configPayload(overrides: Record<string, unknown> = {}) {
  return {
    path: 'distill.yaml',
    sha: 'sha-current',
    exists: true,
    valid: true,
    errors: [],
    warnings: [],
    raw: RAW,
    parsed: {},
    fields: [],
    ...overrides,
  };
}

function renderOps(path = '/ops?tab=advanced') {
  return render(
    <AppProvider config={TEST_CONFIG}>
      <ToastProvider>
        <MemoryRouter initialEntries={[path]}>
          <OpsPage />
          <LocationProbe />
        </MemoryRouter>
      </ToastProvider>
    </AppProvider>,
  );
}

beforeEach(() => {
  mockFetch({
    'GET /api/meta': META,
    'GET /api/config': configPayload(),
    'POST /api/config/validate': { valid: true, errors: [], warnings: [] },
  });
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('OpsPage config editor', () => {
  it('starts with saving disabled and validates after edits', async () => {
    renderOps();
    const box = await screen.findByLabelText('原始配置文本');
    await waitFor(() => expect((box as HTMLTextAreaElement).value).toContain('demo-project'));
    const save = screen.getByRole('button', { name: '保存并写回' });
    expect(save).toHaveProperty('disabled', true);
    expect(save.getAttribute('title')).toBe('没有修改');

    fireEvent.change(box, { target: { value: `${RAW}extra: 1\n` } });
    await waitFor(() =>
      expect(fetch).toHaveBeenCalledWith(
        expect.stringContaining('/api/config/validate'),
        expect.objectContaining({ method: 'POST' }),
      ),
    );
    await waitFor(() => expect(screen.getByText('校验通过')).toBeTruthy());
    expect(screen.getByRole('button', { name: '保存并写回' })).toHaveProperty('disabled', false);
  });

  it('keeps saving disabled when validation reports errors', async () => {
    mockFetch({
      'GET /api/meta': META,
      'GET /api/config': configPayload(),
      'POST /api/config/validate': {
        valid: false,
        warnings: [],
        errors: [
          {
            code: 'unknown_key',
            message: '未知字段 model_nmae。',
            field_path: 'inference.lines.0.model_nmae',
            did_you_mean: 'inference.lines.0.model_name',
          },
        ],
      },
    });
    renderOps();
    const box = await screen.findByLabelText('原始配置文本');
    fireEvent.change(box, { target: { value: `${RAW}  # edited\n` } });
    await waitFor(() => expect(screen.getByText(/1 个错误/)).toBeTruthy());
    expect(screen.getByRole('button', { name: '保存并写回' })).toHaveProperty('disabled', true);
  });

  it('applies an unambiguous typo fix into the editor', async () => {
    mockFetch({
      'GET /api/meta': META,
      'GET /api/config': configPayload(),
      'POST /api/config/validate': {
        valid: false,
        warnings: [],
        errors: [
          {
            code: 'unknown_key',
            message: '未知字段 modle_name。',
            field_path: 'modle_name',
            did_you_mean: 'model_name',
          },
        ],
      },
    });
    renderOps();
    const box = (await screen.findByLabelText('原始配置文本')) as HTMLTextAreaElement;
    fireEvent.change(box, { target: { value: 'modle_name: demo\n' } });
    await waitFor(() => expect(screen.getByText(/1 个错误/)).toBeTruthy());
    const apply = await screen.findByRole('button', { name: '一键应用' });
    fireEvent.click(apply);
    await waitFor(() => expect(box.value).toBe('model_name: demo\n'));
  });

  it('blocks saving and offers a reload when the file changed underneath (409)', async () => {
    mockFetch({
      'GET /api/meta': META,
      'GET /api/config': configPayload(),
      'POST /api/config/validate': { valid: true, errors: [], warnings: [] },
      'POST /api/config/raw': {
        status: 409,
        body: {
          error: { code: 'config_changed', message: 'The file changed on disk.' },
          data: { sha: 'sha-new' },
        },
      },
    });
    renderOps();
    const box = await screen.findByLabelText('原始配置文本');
    fireEvent.change(box, { target: { value: `${RAW}# changed\n` } });
    await waitFor(() =>
      expect(screen.getByRole('button', { name: '保存并写回' })).toHaveProperty('disabled', false),
    );
    fireEvent.click(screen.getByRole('button', { name: '保存并写回' }));
    fireEvent.click(await screen.findByRole('button', { name: '确认保存' }));

    await screen.findByText('配置文件已被外部修改，请先重新加载');
    expect(screen.getByRole('button', { name: '重新加载' })).toBeTruthy();
    const body = JSON.parse(
      String(
        (fetch as unknown as { mock: { calls: unknown[][] } }).mock.calls.find((call) =>
          String(call[0]).includes('/api/config/raw'),
        )?.[1] &&
          (
            (fetch as unknown as { mock: { calls: unknown[][] } }).mock.calls.find((call) =>
              String(call[0]).includes('/api/config/raw'),
            )?.[1] as RequestInit
          ).body,
      ),
    );
    expect(body.expected_sha).toBe('sha-current');
  });

  it('renders validation errors returned by the server on a 400 write', async () => {
    mockFetch({
      'GET /api/meta': META,
      'GET /api/config': configPayload(),
      'POST /api/config/validate': { valid: true, errors: [], warnings: [] },
      'POST /api/config/raw': {
        status: 400,
        body: {
          error: { code: 'invalid_config', message: '配置无效。' },
          errors: [
            { code: 'bad_value', message: 'step 必须在 1 到 7 之间。', field_path: 'steps' },
          ],
        },
      },
    });
    renderOps();
    const box = await screen.findByLabelText('原始配置文本');
    fireEvent.change(box, { target: { value: `${RAW}# changed\n` } });
    await waitFor(() =>
      expect(screen.getByRole('button', { name: '保存并写回' })).toHaveProperty('disabled', false),
    );
    fireEvent.click(screen.getByRole('button', { name: '保存并写回' }));
    fireEvent.click(await screen.findByRole('button', { name: '确认保存' }));
    expect((await screen.findAllByText('step 必须在 1 到 7 之间。')).length).toBeGreaterThan(0);
  });

  it('saves with the sha read at load time and shows the server message', async () => {
    mockFetch({
      'GET /api/meta': META,
      'GET /api/config': configPayload(),
      'POST /api/config/validate': { valid: true, errors: [], warnings: [] },
      'POST /api/config/raw': {
        ok: true,
        sha: 'sha-next',
        valid: true,
        reload_required: true,
        message: '已写回并创建备份。',
      },
    });
    renderOps();
    const box = await screen.findByLabelText('原始配置文本');
    fireEvent.change(box, { target: { value: `${RAW}# changed\n` } });
    await waitFor(() =>
      expect(screen.getByRole('button', { name: '保存并写回' })).toHaveProperty('disabled', false),
    );
    fireEvent.click(screen.getByRole('button', { name: '保存并写回' }));
    await screen.findByRole('group', { name: '配置修改对比' });
    fireEvent.click(screen.getByRole('button', { name: '确认保存' }));
    expect((await screen.findAllByText('已写回并创建备份。')).length).toBeGreaterThan(0);
  });

  it('validates on Ctrl+S without opening the save dialog', async () => {
    renderOps();
    const box = await screen.findByLabelText('原始配置文本');
    const before = (fetch as unknown as { mock: { calls: unknown[][] } }).mock.calls.length;
    const shortcut = new KeyboardEvent('keydown', {
      key: 's',
      metaKey: true,
      cancelable: true,
      bubbles: true,
    });
    document.dispatchEvent(shortcut);
    expect(shortcut.defaultPrevented).toBe(true);
    await waitFor(() =>
      expect(
        (fetch as unknown as { mock: { calls: unknown[][] } }).mock.calls.length,
      ).toBeGreaterThan(before),
    );
    expect(screen.queryByRole('button', { name: '确认保存' })).toBeNull();
    expect(box).toBeTruthy();
  });

  it('shows an advanced-editor warning and line numbers', async () => {
    renderOps();
    const box = (await screen.findByLabelText('原始配置文本')) as HTMLTextAreaElement;
    expect(screen.getByText('高级编辑：改动会原样写回配置文件')).toBeTruthy();

    const gutter = document.querySelector('.ds-raw-gutter') as HTMLElement;
    expect(gutter.getAttribute('aria-hidden')).toBe('true');
    await waitFor(() => expect(box.value).toContain('demo-project'));
    expect(gutter.textContent).toBe('1\n2\n3\n4\n5');

    fireEvent.change(box, { target: { value: 'a\nb\n' } });
    expect(gutter.textContent).toBe('1\n2\n3');
  });

  it('asks before leaving with an unsaved draft and keeps it on cancel', async () => {
    renderOps();
    const box = (await screen.findByLabelText('原始配置文本')) as HTMLTextAreaElement;
    fireEvent.change(box, { target: { value: `${RAW}# draft\n` } });
    const link = screen.getByRole('link', { name: /用向导重新生成/ });

    fireEvent.click(link);
    expect(await screen.findByText('有未保存的修改')).toBeTruthy();
    expect(currentLocation()).toBe('/ops?tab=advanced');

    fireEvent.click(screen.getByRole('button', { name: '继续编辑' }));
    await waitFor(() => expect(screen.queryByText('有未保存的修改')).toBeNull());
    expect(box.value).toBe(`${RAW}# draft\n`);

    fireEvent.click(link);
    fireEvent.click(await screen.findByRole('button', { name: '放弃修改并离开' }));
    await waitFor(() => expect(currentLocation()).toBe('/wizard'));
  });

  it('blocks a browser unload only while the draft differs from disk', async () => {
    renderOps();
    const box = (await screen.findByLabelText('原始配置文本')) as HTMLTextAreaElement;

    const clean = new Event('beforeunload', { cancelable: true });
    window.dispatchEvent(clean);
    expect(clean.defaultPrevented).toBe(false);

    fireEvent.change(box, { target: { value: `${RAW}# draft\n` } });
    const dirtyEvent = new Event('beforeunload', { cancelable: true });
    window.dispatchEvent(dirtyEvent);
    expect(dirtyEvent.defaultPrevented).toBe(true);
  });

  it('offers to reload the gateway line after a save that needs it', async () => {
    mockFetch({
      'GET /api/meta': META,
      'GET /api/config': configPayload({
        parsed: { inference: { lines: [{ name: 'default' }] } },
      }),
      'POST /api/config/validate': { valid: true, errors: [], warnings: [] },
      'POST /api/config/raw': {
        ok: true,
        sha: 'sha-next',
        valid: true,
        reload_required: true,
        message: '已写回并创建备份。',
      },
      'POST /api/inference/lines/default/reload': {},
    });
    renderOps();
    const box = await screen.findByLabelText('原始配置文本');
    fireEvent.change(box, { target: { value: `${RAW}# changed\n` } });
    await waitFor(() =>
      expect(screen.getByRole('button', { name: '保存并写回' })).toHaveProperty('disabled', false),
    );
    fireEvent.click(screen.getByRole('button', { name: '保存并写回' }));
    fireEvent.click(await screen.findByRole('button', { name: '确认保存' }));

    expect(await screen.findByText('配置已写回，需要重载网关')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '重载 default 线' }));
    await waitFor(() => expect(fetchCount('POST /api/inference/lines/default/reload')).toBe(1));
    expect(await screen.findByText('已提交 default 线的重载请求。')).toBeTruthy();
  });
});

describe('OpsPage tabs', () => {
  it('normalises an unknown tab to config', async () => {
    mockFetch({
      'GET /api/meta': META,
      'GET /api/config': configPayload({
        fields: [{ path: 'project.name', key: 'name', value: 'demo' }],
      }),
    });
    renderOps('/ops?tab=bogus');
    await waitFor(() =>
      expect(screen.getByRole('tab', { name: '配置' }).getAttribute('aria-selected')).toBe('true'),
    );
  });

  it('shows doctor results when asked', async () => {
    mockFetch({
      'GET /api/meta': META,
      'GET /api/config': configPayload(),
      'GET /api/doctor': {
        summary: { ok: 2, warn: 1, fail: 0, skip: 0 },
        items: [
          { id: 'python', status: 'ok', detail: '3.11' },
          { id: 'gpu', status: 'warn', detail: '未检测到 GPU', fix: '安装驱动或使用 mock 适配器' },
        ],
      },
    });
    renderOps('/ops?tab=doctor');
    expect(await screen.findByText('gpu')).toBeTruthy();
    expect(screen.getByText('安装驱动或使用 mock 适配器')).toBeTruthy();
  });

  it('renders a doctor failure as an error and retries', async () => {
    let failing = true;
    mockFetch({
      'GET /api/meta': META,
      'GET /api/config': configPayload(),
      'GET /api/doctor': {
        handler: () =>
          failing
            ? jsonResponse({ error: { code: 'internal_error', message: '自检失败。' } }, 500)
            : jsonResponse({ summary: { ok: 1 }, items: [{ id: 'python', status: 'ok' }] }),
      },
    });
    renderOps('/ops?tab=doctor');
    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toContain('无法加载环境自检');
    expect(screen.queryByText('自检汇总')).toBeNull();

    failing = false;
    fireEvent.click(screen.getByRole('button', { name: '重试' }));
    expect(await screen.findByText('python')).toBeTruthy();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('says the doctor returned no checks instead of showing an empty list', async () => {
    mockFetch({
      'GET /api/meta': META,
      'GET /api/config': configPayload(),
      'GET /api/doctor': { summary: {}, items: [] },
    });
    renderOps('/ops?tab=doctor');
    expect(await screen.findByText('环境自检没有返回任何检查项。')).toBeTruthy();
    expect(screen.getByText('0 项')).toBeTruthy();
  });

  it('tails the chosen service log and reports an empty target', async () => {
    mockFetch({
      'GET /api/meta': META,
      'GET /api/config': configPayload(),
      'GET /api/service/logs': {
        target: 'studio',
        available: false,
        truncated: false,
        lines: [],
      },
    });
    renderOps('/ops?tab=service');
    expect(await screen.findByText('该目标的日志尚不可用')).toBeTruthy();
    expect(screen.getByText('暂无日志。')).toBeTruthy();
    expect(screen.getAllByText('Studio 服务').length).toBeGreaterThan(0);
    expect(screen.getByRole('log', { name: 'Studio 服务' })).toBeTruthy();
  });

  it('renders a config load failure as an error and recovers on retry', async () => {
    let failing = true;
    mockFetch({
      'GET /api/meta': META,
      'GET /api/config': {
        handler: () =>
          failing
            ? jsonResponse({ error: { code: 'internal_error', message: '读取配置失败。' } }, 500)
            : jsonResponse(configPayload()),
      },
      'POST /api/config/validate': { valid: true, errors: [], warnings: [] },
    });
    renderOps('/ops?tab=config');
    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toContain('无法加载项目配置');
    expect(alert.textContent).toContain('读取配置失败。');
    expect(screen.queryByText('配置字段')).toBeNull();

    failing = false;
    fireEvent.click(screen.getByRole('button', { name: '重试' }));
    expect(await screen.findByText('没有发现错误或警告。')).toBeTruthy();
    expect(screen.queryByRole('alert')).toBeNull();
  });
});

describe('OpsPage operation details', () => {
  it('opens only the four everyday config groups and keeps raw YAML collapsed', async () => {
    mockFetch({
      'GET /api/meta': META,
      'GET /api/config': configPayload({
        fields: [
          { path: 'project.name', key: 'name', value: 'demo' },
          { path: 'training.epochs', key: 'epochs', value: 3 },
          { path: 'paths.work_dir', key: 'work_dir', value: '/tmp/work' },
        ],
      }),
      'POST /api/config/validate': { valid: true, errors: [], warnings: [] },
    });
    renderOps('/ops?tab=config');
    expect(await screen.findByText('配置校验通过')).toBeTruthy();

    const groups = Array.from(document.querySelectorAll('details.ds-cfg-group'));
    const groupOpen = (name: string) =>
      groups
        .find((node) => node.querySelector('summary')?.textContent?.startsWith(name))
        ?.hasAttribute('open');
    expect(groupOpen('project')).toBe(true);
    expect(groupOpen('training')).toBe(true);
    expect(groupOpen('paths')).toBe(false);

    const raw = screen.getByLabelText('原始 YAML');
    expect(raw.closest('details')?.hasAttribute('open')).toBe(false);
  });

  it('shows service status, quick commands and a copy window on the service tab', async () => {
    mockFetch({
      'GET /api/meta': {
        ...META,
        version: '0.0.1',
        gateway_base: 'http://127.0.0.1:8440',
        commands: {
          serve: 'distill-studio serve -c distill.yaml',
          gateway: 'distill-studio gateway -c distill.yaml',
          doctor: 'distill-studio doctor -c distill.yaml',
        },
      },
      'GET /api/config': configPayload(),
      'GET /api/service/logs': {
        target: 'studio',
        available: true,
        truncated: false,
        lines: [{ ts: '2026-12-17T08:00:00Z', text: 'line-one', level: 'info' }],
      },
    });
    renderOps('/ops?tab=service');
    expect(await screen.findByRole('tab', { name: '服务与日志' })).toBeTruthy();
    expect(screen.getByText('服务状态')).toBeTruthy();
    expect(screen.getByText('http://127.0.0.1:8440')).toBeTruthy();
    expect(screen.getByText('distill-studio gateway -c distill.yaml')).toBeTruthy();
    expect((screen.getByLabelText('复制行数') as HTMLSelectElement).value).toBe('100');

    fireEvent.click(await screen.findByRole('button', { name: '暂停跟随' }));
    const resume = screen.getByRole('button', { name: '继续跟随' });
    expect(resume.getAttribute('aria-pressed')).toBe('true');
    expect(screen.getByText(/已暂停跟随/)).toBeTruthy();
  });
});
