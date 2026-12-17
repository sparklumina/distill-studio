// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { AppProvider } from '../app/context';
import { ToastProvider } from '../components/ui/Toast';
import { WizardPage } from './WizardPage';
import { META, TEST_CONFIG, jsonResponse, mockFetch } from '../test/helpers';

const WIZARD = {
  status: 'in_progress',
  current_step: 1,
  draft: {},
  completed_steps: [],
  skipped_steps: [],
  generated_files: [],
  keys_generated: false,
  has_service_config: false,
  has_keys: false,
};

function renderWizard(path = '/wizard?step=1') {
  return render(
    <AppProvider config={TEST_CONFIG}>
      <ToastProvider>
        <MemoryRouter initialEntries={[path]}>
          <WizardPage />
        </MemoryRouter>
      </ToastProvider>
    </AppProvider>,
  );
}

function putBodies() {
  const calls = (fetch as unknown as { mock: { calls: unknown[][] } }).mock.calls;
  return calls
    .filter(
      (call) =>
        String(call[0]).endsWith('/api/wizard') && (call[1] as RequestInit)?.method === 'PUT',
    )
    .map((call) => JSON.parse(String((call[1] as RequestInit).body)));
}

beforeEach(() => {
  mockFetch({
    'GET /api/meta': META,
    'GET /api/wizard': WIZARD,
    'PUT /api/wizard': WIZARD,
    'GET /api/models/presets/base-0.8b/download-guide': {
      id: 'base-0.8b',
      present: false,
      partial: false,
      target_dir: 'models/base-0.8b',
      disk_free_bytes: 10_000_000_000,
      license: 'Apache-2.0',
      license_verified: true,
      commands: { hf_cli: 'huggingface-cli download base-0.8b' },
    },
    'GET /api/doctor': {
      summary: { ok: 1, warn: 1, fail: 0, skip: 0 },
      items: [{ id: 'gpu', status: 'warn', detail: '未检测到 GPU' }],
    },
  });
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('WizardPage', () => {
  it('hydrates the draft, including defaults from meta', async () => {
    renderWizard();
    expect(await screen.findByText('意图识别示例')).toBeTruthy();
    expect(screen.getByText('Base 0.8B')).toBeTruthy();
    const next = screen.getByRole('button', { name: /下一步/ });
    await waitFor(() => expect(next).toHaveProperty('disabled', false), { timeout: 3000 });
    await waitFor(
      () => expect(putBodies().some((body) => body.draft?.template_id === 'toy-nlu')).toBe(true),
      { timeout: 3000 },
    );
  });

  it('persists the visited step and completed marks when moving forward', async () => {
    renderWizard();
    await screen.findByText('意图识别示例');
    const next = screen.getByRole('button', { name: /下一步/ });
    await waitFor(() => expect(next).toHaveProperty('disabled', false), { timeout: 3000 });
    fireEvent.click(next);
    expect(await screen.findByText('环境准备', undefined, { timeout: 3000 })).toBeTruthy();
    await waitFor(
      () => {
        const bodies = putBodies();
        expect(
          bodies.some((body) => body.step === 2 && body.draft?.template_id === 'toy-nlu'),
        ).toBe(true);
      },
      { timeout: 3000 },
    );
  });

  it('marks verified preset licences and shows the friendly licence name', async () => {
    const meta = {
      ...META,
      presets: [
        {
          id: 'apache-preset',
          display_name: 'Apache Preset',
          params_b: 0.8,
          license: 'apache-2.0',
          license_verified: true,
          license_display: 'Apache-2.0',
          recommended_for: '边缘默认',
        },
        {
          id: 'lfm-preset',
          display_name: 'LFM Preset',
          params_b: 1.2,
          license: 'other',
          license_name: 'lfm1.0',
          license_verified: true,
          license_display: 'LFM Open License v1.0',
          recommended_for: '低延迟',
        },
        {
          id: 'unverified-preset',
          display_name: 'Unverified Preset',
          license: 'unknown',
          license_verified: false,
          recommended_for: '未来条目',
        },
      ],
    };
    mockFetch({
      'GET /api/meta': meta,
      'GET /api/wizard': WIZARD,
      'PUT /api/wizard': WIZARD,
      'GET /api/doctor': {
        summary: { ok: 0, warn: 0, fail: 0, skip: 0 },
        items: [],
      },
    });

    renderWizard();
    expect(await screen.findByText('Apache Preset')).toBeTruthy();
    expect(screen.getAllByText('许可已核实')).toHaveLength(2);
    expect(screen.getAllByText('许可待核实')).toHaveLength(1);
    expect(screen.getAllByText(/许可 Apache-2\.0/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/许可 LFM Open License v1\.0/).length).toBeGreaterThan(0);
  });

  it('shows download commands as read-only copyable text', async () => {
    renderWizard('/wizard?step=2');
    expect(await screen.findByText(/权重未下载/)).toBeTruthy();
    expect(screen.getByText('huggingface-cli download base-0.8b')).toBeTruthy();
    expect(screen.getByRole('button', { name: '复制命令' })).toBeTruthy();
    expect(screen.getByText('许可已核实')).toBeTruthy();
    expect(screen.getByText(/许可 Apache-2\.0/)).toBeTruthy();
  });

  it('blocks freezing data when validation reports errors until the override is checked', async () => {
    mockFetch({
      'GET /api/meta': META,
      'GET /api/wizard': { ...WIZARD, current_step: 3 },
      'PUT /api/wizard': WIZARD,
      'POST /api/data/validate': {
        valid: false,
        summary: { total: 10, errors: 2, warnings: 1 },
        issues: [
          { row: 4, code: 'missing_field', message: '缺少 label 字段。', severity: 'error' },
        ],
        preview: [],
      },
    });
    renderWizard('/wizard?step=3');
    await screen.findByText('导入数据');
    fireEvent.click(screen.getByRole('button', { name: '校验数据' }));
    expect(await screen.findByText('缺少 label 字段。')).toBeTruthy();
    const freeze = screen.getByRole('button', { name: '确认并生成数据版本' });
    expect(freeze).toHaveProperty('disabled', true);
    fireEvent.click(screen.getByLabelText('仅导入通过项（丢弃错误行）'));
    await waitFor(() =>
      expect(screen.getByRole('button', { name: '确认并生成数据版本' })).toHaveProperty(
        'disabled',
        false,
      ),
    );
  });

  it('freezes a passing dataset and advances to the doctor step', async () => {
    mockFetch({
      'GET /api/meta': META,
      'GET /api/wizard': { ...WIZARD, current_step: 3 },
      'PUT /api/wizard': WIZARD,
      'POST /api/data/validate': {
        valid: true,
        summary: { total: 10, errors: 0, warnings: 0 },
        issues: [],
        preview: [{ input: 'hello' }],
        upload_id: 'upload-1',
      },
      'POST /api/data/versions': {
        id: 'dv-1',
        name: 'toy-nlu-v1',
        sha: 'b'.repeat(64),
        created_at: '2026-12-16T00:00:00Z',
        source: { type: 'template' },
        counts: {},
      },
      'GET /api/doctor': { summary: { ok: 1 }, items: [{ id: 'gpu', status: 'warn' }] },
    });
    renderWizard('/wizard?step=3');
    await screen.findByText('导入数据');
    fireEvent.click(screen.getByRole('button', { name: '校验数据' }));
    await screen.findByText('校验通过');
    fireEvent.click(screen.getByRole('button', { name: '确认并生成数据版本' }));
    await waitFor(() => expect(screen.getByText('环境自检')).toBeTruthy());
    const versions = (fetch as unknown as { mock: { calls: unknown[][] } }).mock.calls.filter(
      (call) => String(call[0]).endsWith('/api/data/versions'),
    );
    const body = JSON.parse(String((versions[0][1] as RequestInit).body));
    expect(body).toMatchObject({ source: { type: 'upload', upload_id: 'upload-1' } });
    expect(body.ignore_errors).toBe(false);
  });

  it('requires acknowledging one-time keys before the service step can advance', async () => {
    mockFetch({
      'GET /api/meta': META,
      'GET /api/wizard': { ...WIZARD, current_step: 5 },
      'PUT /api/wizard': WIZARD,
      'GET /api/config/generate-preview': {
        files: [
          {
            path: 'distill.yaml',
            kind: 'yaml',
            exists: true,
            conflict: true,
            sections: ['inference'],
          },
          { path: 'secrets/keys.env', kind: 'env', exists: false, conflict: false },
        ],
        summary: { line_name: 'default', mode: 'mock', studio_port: 8427, gateway_port: 8440 },
      },
      'POST /api/config/generate-service': {
        files: [{ path: 'distill.yaml', action: 'overwrite_backup' }],
        keys_shown_once: true,
        keys: {
          infer: { value: 'infer-key-value', fingerprint: 'fpr-infer' },
          admin: { value: 'admin-key-value', fingerprint: 'fpr-admin' },
        },
        config_valid: true,
      },
    });
    renderWizard('/wizard?step=5');
    expect(await screen.findByText('distill.yaml')).toBeTruthy();
    expect(screen.getByRole('button', { name: /下一步/ })).toHaveProperty('disabled', true);

    fireEvent.click(screen.getByRole('button', { name: '生成服务配置' }));
    expect(await screen.findByText('infer-key-value')).toBeTruthy();
    expect(screen.getByText('admin-key-value')).toBeTruthy();
    expect(screen.getByRole('button', { name: /下一步/ })).toHaveProperty('disabled', true);

    fireEvent.click(screen.getByLabelText('我已保存这两把密钥，之后无法再次查看'));
    await waitFor(() =>
      expect(screen.getByRole('button', { name: /下一步/ })).toHaveProperty('disabled', false),
    );

    const body = JSON.parse(
      String(
        (
          (fetch as unknown as { mock: { calls: unknown[][] } }).mock.calls.find((call) =>
            String(call[0]).endsWith('/api/config/generate-service'),
          )?.[1] as RequestInit
        ).body,
      ),
    );
    expect(body.decide).toMatchObject({ 'distill.yaml': 'keep' });
    expect(body.line).toMatchObject({ name: 'default', mode: 'mock' });
    expect(typeof body.line.model_name).toBe('string');
    expect(body.line.model_name.length).toBeGreaterThan(0);
  });

  it('surfaces a running conflict with a link to the active run', async () => {
    mockFetch({
      'GET /api/meta': META,
      'GET /api/wizard': { ...WIZARD, current_step: 6, draft: { data_version: 'dv-1' } },
      'PUT /api/wizard': WIZARD,
      'GET /api/doctor': { summary: { ok: 1 }, items: [{ id: 'gpu', status: 'warn' }] },
      'POST /api/runs': {
        status: 409,
        body: {
          error: { code: 'run_in_progress', message: '已经有一个运行中的任务。' },
          data: { run_id: 'run-active' },
        },
      },
    });
    renderWizard('/wizard?step=6');
    await screen.findByText('首次训练');
    const start = screen.getByRole('button', { name: '开始训练' });
    await waitFor(() => expect(start).toHaveProperty('disabled', false), { timeout: 3000 });
    fireEvent.click(start);
    expect(await screen.findByText('已有运行中的 run。')).toBeTruthy();
    expect(screen.getByRole('link', { name: '去训练页' })).toHaveProperty(
      'href',
      expect.stringContaining('run-active'),
    );
  });

  it('labels the sft adapter from the doctor gpu result', async () => {
    mockFetch({
      'GET /api/meta': META,
      'GET /api/wizard': { ...WIZARD, current_step: 6, draft: { data_version: 'dv-1' } },
      'PUT /api/wizard': WIZARD,
      'GET /api/doctor': {
        summary: { ok: 1 },
        items: [
          {
            id: 'gpu',
            status: 'ok',
            detail: 'Apple GPU (MPS): real training available (slow)',
            fix: 'training.adapter: sft',
          },
        ],
      },
    });
    renderWizard('/wizard?step=6');
    await screen.findByText('首次训练');
    expect(await screen.findByRole('option', { name: 'sft（Apple MPS，较慢）' })).toBeTruthy();
    expect(screen.queryByText('未检测到可用 GPU')).toBeNull();
  });

  it('labels the sft adapter for an NVIDIA gpu and warns without one', async () => {
    mockFetch({
      'GET /api/meta': META,
      'GET /api/wizard': { ...WIZARD, current_step: 6, draft: { data_version: 'dv-1' } },
      'PUT /api/wizard': WIZARD,
      'GET /api/doctor': {
        summary: { ok: 1 },
        items: [{ id: 'gpu', status: 'ok', detail: 'NVIDIA GPU: Fake RTX 4090, 24564 MiB' }],
      },
    });
    const first = renderWizard('/wizard?step=6');
    await screen.findByText('首次训练');
    expect(await screen.findByRole('option', { name: 'sft（本机 GPU 可用）' })).toBeTruthy();
    first.unmount();

    mockFetch({
      'GET /api/meta': META,
      'GET /api/wizard': { ...WIZARD, current_step: 6, draft: { data_version: 'dv-1' } },
      'PUT /api/wizard': WIZARD,
      'GET /api/doctor': {
        summary: { warn: 1 },
        items: [{ id: 'gpu', status: 'warn', detail: 'No NVIDIA GPU detected' }],
      },
    });
    renderWizard('/wizard?step=6');
    await screen.findByText('首次训练');
    expect(
      await screen.findByRole('option', { name: 'sft（需要 GPU 与基座模型）' }),
    ).toBeTruthy();
  });

  it('warns about command quote errors before calling the server', async () => {
    mockFetch({
      'GET /api/meta': META,
      'GET /api/wizard': { ...WIZARD, current_step: 7 },
      'PUT /api/wizard': WIZARD,
      'GET /api/providers': { providers: [] },
      'POST /api/wizard/command-check': {
        argv: ['python3', 'train.py'],
        exit_code: 0,
        checks: { metrics_schema: 'ok', ckpt_dir: 'ok' },
      },
    });
    renderWizard('/wizard?step=7');
    const box = await screen.findByLabelText('命令模板');
    fireEvent.change(box, { target: { value: 'python3 "unterminated' } });
    fireEvent.click(screen.getByRole('button', { name: '检查命令' }));
    expect(await screen.findByText('命令里的引号没有闭合。')).toBeTruthy();
    expect(
      (fetch as unknown as { mock: { calls: unknown[][] } }).mock.calls.some((call) =>
        String(call[0]).endsWith('/api/wizard/command-check'),
      ),
    ).toBe(false);

    fireEvent.change(box, { target: { value: 'python3 train.py' } });
    fireEvent.click(screen.getByRole('button', { name: '检查命令' }));
    expect(await screen.findByText('退出码 0')).toBeTruthy();
  });

  it('writes done on finish', async () => {
    mockFetch({
      'GET /api/meta': META,
      'GET /api/wizard': { ...WIZARD, current_step: 7 },
      'PUT /api/wizard': WIZARD,
      'GET /api/providers': { providers: [] },
    });
    renderWizard('/wizard?step=7');
    fireEvent.click(await screen.findByRole('button', { name: '完成向导' }));
    expect(await screen.findByText('向导已完成')).toBeTruthy();
    await waitFor(() => expect(putBodies().some((body) => body.done === true)).toBe(true));
  });
});

describe('WizardPage loading and failure states', () => {
  it('reports a draft load failure and recovers on retry', async () => {
    let failing = true;
    mockFetch({
      'GET /api/meta': META,
      'GET /api/wizard': {
        handler: () =>
          failing
            ? jsonResponse({ error: { code: 'internal_error', message: '读取草稿失败。' } }, 500)
            : jsonResponse(WIZARD),
      },
      'PUT /api/wizard': WIZARD,
    });
    renderWizard('/wizard?step=1');
    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toContain('无法加载向导草稿');
    expect(alert.textContent).toContain('读取草稿失败。');
    expect(screen.queryByText('模板与模型')).toBeNull();

    failing = false;
    fireEvent.click(screen.getByRole('button', { name: '重试' }));
    expect(await screen.findByText('意图识别示例')).toBeTruthy();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('reports a download guide failure without inventing commands', async () => {
    let failing = true;
    mockFetch({
      'GET /api/meta': META,
      'GET /api/wizard': WIZARD,
      'PUT /api/wizard': WIZARD,
      'GET /api/models/presets/base-0.8b/download-guide': {
        handler: () =>
          failing
            ? jsonResponse(
                { error: { code: 'internal_error', message: '读取下载指引失败。' } },
                500,
              )
            : jsonResponse({
                id: 'base-0.8b',
                present: false,
                target_dir: 'models/base-0.8b',
                commands: { hf_cli: 'huggingface-cli download base-0.8b' },
              }),
      },
    });
    renderWizard('/wizard?step=2');
    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toContain('无法加载模型下载指引');
    expect(screen.queryByText(/huggingface-cli/)).toBeNull();

    failing = false;
    fireEvent.click(screen.getByRole('button', { name: '重试' }));
    expect(await screen.findByText('huggingface-cli download base-0.8b')).toBeTruthy();
    expect(screen.queryByRole('alert')).toBeNull();
  });
});
