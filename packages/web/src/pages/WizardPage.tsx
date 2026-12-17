import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { useApp } from '../app/context';
import { AsyncPanel, derivePanelState, toPanelError } from '../components/domain/AsyncPanel';
import { ConclusionCard } from '../components/domain/ConclusionCard';
import { CopyButton } from '../components/domain/CopyButton';
import { DoctorList } from '../components/domain/DoctorList';
import { GateTable } from '../components/domain/GateTable';
import { LogTail } from '../components/domain/LogTail';
import { LossChart } from '../components/domain/LossChart';
import { PipelineStages } from '../components/domain/PipelineStages';
import { StepProgress } from '../components/domain/StepProgress';
import { Badge } from '../components/ui/Badge';
import { Banner } from '../components/ui/Banner';
import { Button } from '../components/ui/Button';
import { Card, CardHead } from '../components/ui/Card';
import { ConfirmDialog } from '../components/ui/Dialog';
import { Checkbox, Field, Input, RadioCard, Select, Textarea } from '../components/ui/Field';
import { PageHeader } from '../components/ui/PageHeader';
import { Skeleton } from '../components/ui/Skeleton';
import { useToast } from '../components/ui/Toast';
import { Icon } from '../components/ui/icons';
import { ApiError } from '../lib/apiClient';
import { formatBytes, formatCount, formatDuration, shortSha } from '../lib/format';
import { listOf } from '../lib/normalise';
import { parseShellWords } from '../lib/shellWords';
import { verdictLabel } from '../lib/statusMap';
import type {
  CommandCheckResult,
  DataValidatePayload,
  DataVersionCreated,
  DoctorPayload,
  DownloadGuide,
  EvalDetail,
  GeneratePreview,
  GenerateServiceResult,
  PresetSummary,
  ProviderCheckResult,
  ProviderSummary,
  ReportLite,
  RunDetail,
  RunLogs,
  WizardPayload,
} from '../lib/types';
import { useAsync, usePolling } from '../lib/usePolling';
import { intParam, useUrlState } from '../lib/useUrlState';

const STEPS = [
  { id: 'template', label: '模板与模型', shortLabel: '模板' },
  { id: 'prepare', label: '环境准备', shortLabel: '准备' },
  { id: 'data', label: '导入数据', shortLabel: '数据' },
  { id: 'doctor', label: '环境自检', shortLabel: '自检' },
  { id: 'service', label: '服务配置', shortLabel: '服务' },
  { id: 'train', label: '首次训练', shortLabel: '训练' },
  { id: 'integrate', label: '推理接入', shortLabel: '接入' },
] as const;

const TERMINAL = new Set(['succeeded', 'failed', 'cancelled', 'canceled']);

interface LineDraft {
  name: string;
  mode: string;
  model_name: string;
  base_url: string;
  api_key_env: string;
  ckpt_root: string;
  gpu: string;
}

interface WizardDraft extends Record<string, unknown> {
  template_id?: string;
  preset_id?: string;
  custom_model_path?: string;
  data_source_type?: string;
  data_dir?: string;
  data_content?: string;
  data_upload_id?: string;
  data_version?: string;
  data_version_name?: string;
  line?: Partial<LineDraft>;
  service_generated?: boolean;
  keys_fingerprints?: Record<string, string>;
  run_id?: string;
  training_command?: string;
  done?: boolean;
}

function numberSummary(summary: Record<string, number>, key: string): number {
  const value = summary[key];
  return typeof value === 'number' ? value : 0;
}

function validateLine(line: LineDraft): Record<string, string> {
  const errors: Record<string, string> = {};
  if (!/^[a-z0-9_-]+$/.test(line.name)) {
    errors.name = '只能使用小写字母、数字、下划线和连字符。';
  }
  if (line.model_name.trim() === '') errors.model_name = '模型名不能为空。';
  if (line.base_url.trim() !== '' && !/^https?:\/\/[^\s]+$/.test(line.base_url.trim())) {
    errors.base_url = '只接受 http(s) 地址。';
  }
  if (line.mode === 'openai_proxy' && line.base_url.trim() === '') {
    errors.base_url = '代理模式必须填写上游 base_url。';
  }
  if (line.api_key_env.trim() !== '' && !/^[A-Za-z_][A-Za-z0-9_]*$/.test(line.api_key_env.trim())) {
    errors.api_key_env = '只接受环境变量名（字母、数字、下划线，且不能以数字开头）。';
  }
  if (line.gpu.trim() !== '' && !/^\d+$/.test(line.gpu.trim())) {
    errors.gpu = 'GPU 编号必须是非负整数。';
  }
  return errors;
}

function linePayload(line: LineDraft): Record<string, unknown> {
  const payload: Record<string, unknown> = {
    name: line.name.trim(),
    mode: line.mode,
    model_name: line.model_name.trim(),
  };
  if (line.base_url.trim() !== '') payload.base_url = line.base_url.trim();
  if (line.api_key_env.trim() !== '') payload.api_key_env = line.api_key_env.trim();
  if (line.ckpt_root.trim() !== '') payload.ckpt_root = line.ckpt_root.trim();
  if (line.gpu.trim() !== '') payload.gpu = Number(line.gpu.trim());
  return payload;
}

function defaultLine(line: Partial<LineDraft> | undefined, fallbackModel: string): LineDraft {
  return {
    name: line?.name ?? 'default',
    mode: line?.mode ?? 'mock',
    model_name: line?.model_name ?? fallbackModel,
    base_url: line?.base_url ?? '',
    api_key_env: line?.api_key_env ?? '',
    ckpt_root: line?.ckpt_root ?? '',
    gpu: line?.gpu ?? '',
  };
}

export function WizardPage() {
  const { api, meta, metaError } = useApp();
  const { get, set } = useUrlState();
  const toast = useToast();

  const wizardState = useAsync(
    (signal) => api.get<WizardPayload>('/api/wizard', { signal }),
    [api],
  );
  const wizard = wizardState.data;

  const requestedStep = intParam(get('step'), 0);
  const step =
    requestedStep >= 1 && requestedStep <= 7 ? requestedStep : (wizard?.current_step ?? 1);

  useEffect(() => {
    if (step !== requestedStep) set({ step });
  }, [step, requestedStep, set]);

  const [draft, setDraft] = useState<WizardDraft>({});
  const [hydrated, setHydrated] = useState(false);
  const [completed, setCompleted] = useState<number[]>([]);
  const [skipped, setSkipped] = useState<number[]>([]);
  const [saveState, setSaveState] = useState<'idle' | 'saving' | 'saved' | 'error'>('idle');
  const [saveError, setSaveError] = useState<unknown>(null);
  const lastSavedRef = useRef<string | null>(null);
  const skippedRef = useRef<number[]>([]);
  skippedRef.current = skipped;

  useEffect(() => {
    if (!wizard || hydrated) return;
    // Wait for `/api/meta` so template and preset defaults are real ids; the
    // effect re-runs when meta arrives. A failed load still hydrates from the
    // server draft alone.
    if (meta === null && metaError === null) return;
    const incoming = wizard.draft as WizardDraft;
    const allTemplates = meta?.templates ?? [];
    const presets = meta?.presets ?? [];
    const firstTemplate = allTemplates.find((item) => item.available) ?? allTemplates[0];
    const firstPreset = presets[0];
    const initial: WizardDraft = {
      template_id: incoming.template_id ?? firstTemplate?.id,
      preset_id: incoming.preset_id ?? firstPreset?.id,
      ...incoming,
    };
    setDraft(initial);
    setCompleted(wizard.completed_steps);
    setSkipped(wizard.skipped_steps);
    lastSavedRef.current = JSON.stringify({ step, draft: initial });
    setHydrated(true);
  }, [wizard, hydrated, meta, metaError, step]);

  useEffect(() => {
    if (!hydrated) return;
    const key = JSON.stringify({ step, draft, skipped });
    if (key === lastSavedRef.current) return;
    setSaveState('saving');
    const timer = window.setTimeout(() => {
      api
        .put<WizardPayload>('/api/wizard', { step, draft, skipped_steps: skipped })
        .then((payload) => {
          lastSavedRef.current = JSON.stringify({ step, draft: payload.draft, skipped });
          setSaveState('saved');
          setSaveError(null);
          setCompleted(payload.completed_steps);
        })
        .catch((caught: unknown) => {
          setSaveState('error');
          setSaveError(caught);
        });
    }, 600);
    return () => window.clearTimeout(timer);
  }, [api, step, draft, skipped, hydrated]);

  const patchDraft = (patch: Partial<WizardDraft>) =>
    setDraft((current) => ({ ...current, ...patch }));

  const goStep = (next: number) => {
    const target = Math.max(1, Math.min(7, next));
    if (target > step) {
      setCompleted((current) =>
        current.includes(step) ? current : [...current, step].sort((a, b) => a - b),
      );
    }
    set({ step: target });
  };

  const skipStep = async (targetStep: number) => {
    const next = Math.min(7, targetStep + 1);
    const nextSkipped = [...new Set([...skipped, targetStep])].sort((a, b) => a - b);
    setSkipped(nextSkipped);
    setCompleted((current) => current.filter((value) => value !== targetStep));
    try {
      const payload = await api.put<WizardPayload>('/api/wizard', {
        skip_step: targetStep,
        step: next,
        draft,
      });
      setCompleted(payload.completed_steps);
      setSkipped(payload.skipped_steps);
      if (targetStep === 7) await finishWizard();
      else set({ step: next });
    } catch (caught) {
      toast.push(toPanelError(caught)?.message ?? '跳过步骤失败。', 'error');
    }
  };

  const metaTemplates = meta?.templates ?? [];
  const metaPresets = meta?.presets ?? [];
  const selectedPreset = metaPresets.find((item) => item.id === draft.preset_id) ?? null;
  const fallbackModel = selectedPreset?.id ?? meta?.project.name ?? 'default';
  const line = defaultLine(draft.line, fallbackModel);
  const lineErrors = validateLine(line);
  const setLine = (patch: Partial<LineDraft>) => patchDraft({ line: { ...line, ...patch } });

  const [lineCheckError, setLineCheckError] = useState<Record<string, string>>({});

  // ---------------------------------------------------------------- step 2
  const guideState = useAsync(
    (signal) =>
      draft.preset_id
        ? api.get<DownloadGuide>(
            `/api/models/presets/${encodeURIComponent(draft.preset_id)}/download-guide`,
            { signal },
          )
        : Promise.resolve(null),
    [api, draft.preset_id, step],
    { enabled: step === 2 && Boolean(draft.preset_id) },
  );

  // ---------------------------------------------------------------- step 3
  const [dataValidation, setDataValidation] = useState<DataValidatePayload | null>(null);
  const [dataValidating, setDataValidating] = useState(false);
  const [dataError, setDataError] = useState<unknown>(null);
  const [freezing, setFreezing] = useState(false);
  const [includeWarnings, setIncludeWarnings] = useState(false);
  const [importPassingOnly, setImportPassingOnly] = useState(false);

  const dataSourceType = draft.data_source_type ?? 'template';
  const dataName = draft.data_version_name ?? `${draft.template_id ?? 'data'}-v1`;

  const resetDataValidation = () => {
    setDataValidation(null);
    setDataError(null);
  };

  const sourceSpec = (): Record<string, unknown> => {
    if (dataSourceType === 'dir') return { type: 'dir', dir: draft.data_dir ?? '' };
    if (dataSourceType === 'content') return { type: 'upload', content: draft.data_content ?? '' };
    return { type: 'template', template_id: draft.template_id ?? '' };
  };

  const validateData = async () => {
    setDataValidating(true);
    setDataError(null);
    try {
      const result = await api.post<DataValidatePayload>('/api/data/validate', {
        source: sourceSpec(),
      });
      setDataValidation(result);
      if (result.upload_id) patchDraft({ data_upload_id: result.upload_id });
    } catch (caught) {
      setDataError(caught);
    } finally {
      setDataValidating(false);
    }
  };

  const freezeData = async () => {
    if (!dataValidation) return;
    setFreezing(true);
    setDataError(null);
    try {
      const source = dataValidation.upload_id
        ? { type: 'upload', upload_id: dataValidation.upload_id }
        : sourceSpec();
      const result = await api.post<DataVersionCreated>('/api/data/versions', {
        name: dataName.trim(),
        source,
        include_warnings: includeWarnings,
        ignore_errors: importPassingOnly,
        ignore_errors_ack: importPassingOnly,
      });
      patchDraft({
        data_version: result.id,
        data_version_name: result.name ?? dataName.trim(),
        data_upload_id: undefined,
      });
      toast.push(`数据版本 ${result.name ?? result.id} 已生成。`, 'success');
      setCompleted((current) =>
        current.includes(3) ? current : [...current, 3].sort((a, b) => a - b),
      );
      set({ step: 4 });
    } catch (caught) {
      setDataError(caught);
    } finally {
      setFreezing(false);
    }
  };

  // ---------------------------------------------------------------- step 4
  const doctorState = useAsync(
    (signal) => api.get<DoctorPayload>('/api/doctor', { signal }),
    [api, step],
    { enabled: step === 4 || step === 6 },
  );
  const doctor = doctorState.data;
  const gpuItem = doctor?.items.find((item) => /gpu/i.test(item.id));
  const gpuReady = gpuItem?.status === 'ok';
  const gpuIsApple = /mps|apple gpu/i.test(`${gpuItem?.detail ?? ''} ${gpuItem?.fix ?? ''}`);
  const noGpu = Boolean(
    doctor?.items.some(
      (item) => /gpu/i.test(item.id) && item.status !== 'ok' && item.status !== 'skip',
    ),
  );
  const sftLabel = gpuReady
    ? gpuIsApple
      ? 'sft（Apple MPS，较慢）'
      : 'sft（本机 GPU 可用）'
    : 'sft（需要 GPU 与基座模型）';

  // ---------------------------------------------------------------- step 5
  const previewState = useAsync(
    (signal) => api.get<GeneratePreview>('/api/config/generate-preview', { signal }),
    [api, step],
    { enabled: step === 5 },
  );
  const preview = previewState.data;
  const [decisions, setDecisions] = useState<Record<string, string>>({});
  const [generating, setGenerating] = useState(false);
  const [generateError, setGenerateError] = useState<unknown>(null);
  const [serviceResult, setServiceResult] = useState<GenerateServiceResult | null>(null);
  const [keysAck, setKeysAck] = useState(false);

  useEffect(() => {
    if (!preview) return;
    setDecisions((current) => {
      const next = { ...current };
      for (const file of preview.files) {
        if (file.conflict && !next[file.path]) next[file.path] = 'keep';
      }
      return next;
    });
  }, [preview]);

  const oneTimeKeys = Object.entries(serviceResult?.keys ?? {}).filter(([, value]) =>
    Boolean(value.value),
  );
  const generatedFingerprints = Object.fromEntries(
    Object.entries(serviceResult?.keys ?? {})
      .filter(([, value]) => typeof value.fingerprint === 'string')
      .map(([name, value]) => [name, value.fingerprint as string]),
  );
  const generatedOk = serviceResult !== null && serviceResult.config_valid !== false;
  const serviceReady =
    draft.service_generated === true || wizard?.has_service_config === true || generatedOk;
  const canLeaveService = serviceReady && (oneTimeKeys.length === 0 || keysAck);

  const generateService = async () => {
    if (Object.keys(lineErrors).length > 0) {
      setLineCheckError(lineErrors);
      return;
    }
    setGenerating(true);
    setGenerateError(null);
    setServiceResult(null);
    setKeysAck(false);
    try {
      // Conflict files default to `keep` so a quick click can never overwrite
      // a file the user has not explicitly decided about.
      const effectiveDecisions: Record<string, string> = { ...decisions };
      for (const file of preview?.files ?? []) {
        if (file.conflict && !effectiveDecisions[file.path]) effectiveDecisions[file.path] = 'keep';
      }
      const result = await api.post<GenerateServiceResult>('/api/config/generate-service', {
        line: linePayload(line),
        decide: effectiveDecisions,
      });
      setServiceResult(result);
      patchDraft({
        service_generated: result.config_valid !== false,
        keys_fingerprints: {
          ...(draft.keys_fingerprints ?? {}),
          ...Object.fromEntries(
            Object.entries(result.keys ?? {})
              .filter(([, value]) => typeof value.fingerprint === 'string')
              .map(([name, value]) => [name, value.fingerprint as string]),
          ),
        },
        line,
      });
      if (result.config_valid === false) {
        toast.push('服务配置已写入，但校验未通过；请检查错误。', 'error');
      } else {
        toast.push('服务配置已写入。', 'success');
      }
    } catch (caught) {
      setGenerateError(caught);
    } finally {
      setGenerating(false);
    }
  };

  // ---------------------------------------------------------------- step 6
  const runId = typeof draft.run_id === 'string' ? draft.run_id : null;
  const [creatingRun, setCreatingRun] = useState(false);
  const [runError, setRunError] = useState<unknown>(null);
  const [activeConflict, setActiveConflict] = useState<string | null>(null);
  const [retryStage, setRetryStage] = useState<string | null>(null);
  const [retrying, setRetrying] = useState(false);

  const detailState = usePolling(
    (signal) =>
      runId
        ? api.get<RunDetail>(`/api/runs/${encodeURIComponent(runId)}`, { signal })
        : Promise.resolve(null),
    { intervalMs: 1000, enabled: step === 6 && Boolean(runId) },
  );
  const runDetail = detailState.data;
  const terminal = runDetail ? TERMINAL.has(runDetail.status) : false;

  const logsState = usePolling(
    (signal) =>
      runId
        ? api.get<RunLogs>(`/api/runs/${encodeURIComponent(runId)}/logs?tail=200`, { signal })
        : Promise.resolve(null),
    { intervalMs: 1000, enabled: step === 6 && Boolean(runId) && !terminal },
  );

  const evalState = useAsync(
    (signal) =>
      runId && terminal
        ? api.get<EvalDetail>(`/api/eval/runs/${encodeURIComponent(runId)}`, { signal })
        : Promise.resolve(null),
    [api, runId, terminal],
    { enabled: Boolean(runId && terminal) },
  );
  const evalDetail = evalState.data;

  const reportsState = useAsync(
    (signal) => (terminal ? api.get<unknown>('/api/reports', { signal }) : Promise.resolve(null)),
    [api, terminal],
    { enabled: terminal },
  );
  const report = listOf<ReportLite>(reportsState.data, 'reports').find(
    (item) => item.run_id === runId,
  );

  const [adapter, setAdapter] = useState('mock');

  const createRun = async () => {
    setCreatingRun(true);
    setRunError(null);
    setActiveConflict(null);
    try {
      const body: Record<string, unknown> = { adapter };
      if (draft.data_version) body.data_version = draft.data_version;
      if (draft.preset_id) body.preset = draft.preset_id;
      const result = await api.post<{ id: string }>('/api/runs', body);
      patchDraft({ run_id: result.id });
      toast.push(`训练运行 ${result.id} 已启动。`, 'success');
    } catch (caught) {
      setRunError(caught);
      if (caught instanceof ApiError && caught.conflictRunId)
        setActiveConflict(caught.conflictRunId);
    } finally {
      setCreatingRun(false);
    }
  };

  const submitRetry = async () => {
    if (!runId || !retryStage) return;
    setRetrying(true);
    try {
      await api.post(
        `/api/runs/${encodeURIComponent(runId)}/stages/${encodeURIComponent(retryStage)}/run`,
        {},
      );
      toast.push('已提交阶段重试。', 'success');
      setRetryStage(null);
      detailState.refetch();
      logsState.refetch();
    } catch (caught) {
      toast.push(toPanelError(caught)?.message ?? '阶段重试失败。', 'error');
    } finally {
      setRetrying(false);
    }
  };

  // ---------------------------------------------------------------- step 7
  const providersState = useAsync(
    (signal) =>
      step === 7 ? api.get<unknown>('/api/providers', { signal }) : Promise.resolve(null),
    [api, step],
    { enabled: step === 7 },
  );
  const providers = listOf<ProviderSummary>(providersState.data, 'providers');
  const [providerCheck, setProviderCheck] = useState<ProviderCheckResult | null>(null);
  const [providerBusy, setProviderBusy] = useState<string | null>(null);
  const [providerError, setProviderError] = useState<unknown>(null);
  const [commandText, setCommandText] = useState(() => draft.training_command ?? '');
  const [commandResult, setCommandResult] = useState<CommandCheckResult | null>(null);
  const [commandBusy, setCommandBusy] = useState(false);
  const [commandError, setCommandError] = useState<string | null>(null);
  const [appendOpen, setAppendOpen] = useState(false);
  const [appending, setAppending] = useState(false);
  const [appendResult, setAppendResult] = useState<GenerateServiceResult | null>(null);
  const [appendError, setAppendError] = useState<unknown>(null);
  const [finished, setFinished] = useState(false);

  const checkProvider = async (body: Record<string, unknown>, key: string) => {
    setProviderBusy(key);
    setProviderError(null);
    setProviderCheck(null);
    try {
      setProviderCheck(await api.post<ProviderCheckResult>('/api/providers/check', body));
    } catch (caught) {
      setProviderError(caught);
    } finally {
      setProviderBusy(null);
    }
  };

  const checkCommand = async () => {
    const words = parseShellWords(commandText.trim());
    if (words === null) {
      setCommandError('命令里的引号没有闭合。');
      return;
    }
    if (words.length === 0) {
      setCommandError('命令不能为空。');
      return;
    }
    setCommandError(null);
    setCommandBusy(true);
    setCommandResult(null);
    try {
      const result = await api.post<CommandCheckResult>('/api/wizard/command-check', {
        command: words,
      });
      setCommandResult(result);
      patchDraft({ training_command: commandText });
    } catch (caught) {
      setCommandError(toPanelError(caught)?.message ?? '命令检查失败。');
    } finally {
      setCommandBusy(false);
    }
  };

  const appendLine = async () => {
    if (Object.keys(lineErrors).length > 0) {
      setLineCheckError(lineErrors);
      return;
    }
    setAppending(true);
    setAppendError(null);
    setAppendResult(null);
    try {
      const previewPayload = await api.get<GeneratePreview>('/api/config/generate-preview');
      const decide: Record<string, string> = {};
      for (const file of previewPayload.files) {
        if (file.kind === 'yaml') decide[file.path] = file.exists ? 'overwrite_backup' : 'keep';
        else if (file.exists) decide[file.path] = 'keep';
        else decide[file.path] = 'skip';
      }
      const result = await api.post<GenerateServiceResult>('/api/config/generate-service', {
        line: linePayload(line),
        decide,
      });
      setAppendResult(result);
      patchDraft({ line });
      setAppendOpen(false);
      toast.push('推理线已追加，配置文件已备份后写回。', 'success');
    } catch (caught) {
      setAppendError(caught);
      setAppendOpen(false);
    } finally {
      setAppending(false);
    }
  };

  const finishWizard = async () => {
    try {
      await api.put<WizardPayload>('/api/wizard', {
        step: 7,
        draft: { ...draft, done: true },
        done: true,
      });
      setFinished(true);
      toast.push('向导已完成。', 'success');
    } catch (caught) {
      toast.push(toPanelError(caught)?.message ?? '保存完成状态失败。', 'error');
    }
  };

  // ---------------------------------------------------------------- render
  const saveLabel =
    saveState === 'saving'
      ? '正在保存草稿…'
      : saveState === 'saved'
        ? '草稿已保存'
        : saveState === 'error'
          ? '草稿保存失败'
          : '';

  const nextDisabledReason = (() => {
    if (step === 1) {
      if (!draft.template_id) return '先选择一个模板';
      if (!draft.preset_id && !(draft.custom_model_path ?? '').trim())
        return '选择预设或填写模型路径';
      if (
        (draft.custom_model_path ?? '').trim() &&
        /\s/.test((draft.custom_model_path ?? '').trim())
      ) {
        return '模型路径不能包含空白';
      }
      return null;
    }
    if (step === 3) return draft.data_version ? null : '先校验并生成数据版本';
    if (step === 5) return canLeaveService ? null : '先生成服务配置并通过校验';
    if (step === 6) return terminal ? null : '训练结束后再继续';
    return null;
  })();

  const doctorPanel = derivePanelState({
    loading: doctorState.loading,
    error: doctorState.error,
    data: doctor,
    stale: Boolean(doctor) && Boolean(doctorState.error),
  });
  const runPanel = derivePanelState({
    loading: detailState.loading,
    error: detailState.error,
    data: runDetail,
    stale: Boolean(runDetail) && Boolean(detailState.error),
  });

  return (
    <>
      <PageHeader
        eyebrow="起步"
        title="设置向导"
        sub={
          <>
            七步完成从模板到可试用模型线；每一步的草稿都会保存。
            <span className="ds-small ds-muted" aria-live="polite">
              {saveLabel}
            </span>
          </>
        }
        actions={
          <Button
            variant="ghost"
            icon="refresh"
            onClick={() => {
              wizardState.reload();
              setHydrated(false);
            }}
          >
            重新读取草稿
          </Button>
        }
      />

      <AsyncPanel
        state={derivePanelState({
          loading: wizardState.loading,
          error: wizardState.error,
          data: wizard,
          stale: Boolean(wizard) && Boolean(wizardState.error),
        })}
        label="向导草稿"
        error={wizardState.error}
        onRetry={wizardState.reload}
        staleAt={wizardState.updatedAt}
        skeleton="rows"
      >
        <div className="ds-stack" style={{ gap: 18 }}>
          <StepProgress
            steps={STEPS.map((item) => ({
              id: item.id,
              label: item.label,
              shortLabel: item.shortLabel,
            }))}
            current={step}
            completed={completed}
            skipped={skipped}
            onNavigate={goStep}
          />

          {saveError ? (
            <Banner tone="fail" title="草稿保存失败" live="alert">
              <span className="ds-small">{toPanelError(saveError)?.message}</span>
              <div className="ds-tiny ds-muted">修改仍保留在本页；稍后会自动重试。</div>
            </Banner>
          ) : null}

          {finished ? (
            <Card>
              <CardHead title="向导已完成" />
              <p className="ds-small">训练与评测结果可以在概览查看，服务配置可在运维页继续调整。</p>
              <div className="ds-row">
                <Link className="ds-btn" data-variant="primary" to="/">
                  打开概览
                </Link>
                <Link className="ds-btn" data-variant="secondary" to="/playground">
                  去试跑
                </Link>
                <Link className="ds-btn" data-variant="ghost" to="/ops">
                  检查配置
                </Link>
              </div>
            </Card>
          ) : null}

          {!finished && step === 1 ? (
            <Card>
              <CardHead title="选择模板与模型" sub="模板决定数据结构，预设决定基座模型。" />
              <div className="ds-form-grid">
                <Field
                  label="自定义模型路径"
                  htmlFor="ds-wz-model-path"
                  hint="可选；覆盖预设的 base_model。不能包含空白。"
                  error={
                    (draft.custom_model_path ?? '').trim() &&
                    /\s/.test((draft.custom_model_path ?? '').trim())
                      ? '路径不能包含空白。'
                      : null
                  }
                >
                  <Input
                    id="ds-wz-model-path"
                    value={draft.custom_model_path ?? ''}
                    spellCheck={false}
                    onChange={(event) => patchDraft({ custom_model_path: event.target.value })}
                    placeholder="留空使用预设"
                  />
                </Field>
              </div>

              <h3 className="ds-small" style={{ marginTop: 16 }}>
                模板
              </h3>
              {metaTemplates.length === 0 ? (
                <div className="ds-empty ds-small">服务端没有返回模板目录。</div>
              ) : (
                <div className="ds-card-radio-grid" role="radiogroup" aria-label="项目模板">
                  {metaTemplates.map((template, index) => (
                    <RadioCard
                      key={template.id}
                      checked={draft.template_id === template.id}
                      disabled={!template.available}
                      title={
                        <span className="ds-row">
                          {template.name}
                          {template.recommended ? <Badge tone="accent">推荐</Badge> : null}
                          {!template.available ? <Badge tone="idle">不可用</Badge> : null}
                        </span>
                      }
                      description={template.description}
                      meta={
                        template.summary
                          ? Object.entries(template.summary)
                              .slice(0, 4)
                              .map(([key, value]) => `${key}: ${String(value)}`)
                              .join(' · ')
                          : undefined
                      }
                      tabIndex={
                        draft.template_id === template.id || (!draft.template_id && index === 0)
                          ? 0
                          : -1
                      }
                      onSelect={() => {
                        patchDraft({ template_id: template.id });
                        resetDataValidation();
                      }}
                    />
                  ))}
                </div>
              )}

              <h3 className="ds-small" style={{ marginTop: 18 }}>
                模型预设
              </h3>
              {metaPresets.length === 0 ? (
                <div className="ds-empty ds-small">服务端没有返回预设目录。</div>
              ) : (
                <div className="ds-card-radio-grid" role="radiogroup" aria-label="模型预设">
                  {metaPresets.map((preset: PresetSummary, index) => (
                    <RadioCard
                      key={preset.id}
                      checked={draft.preset_id === preset.id}
                      title={
                        <span className="ds-row">
                          {preset.display_name ?? preset.id}
                          {preset.present ? <Badge tone="pass">已就绪</Badge> : null}
                          {preset.license_verified ? (
                            <Badge tone="neutral">许可已核实</Badge>
                          ) : (
                            <Badge tone="warn">许可待核实</Badge>
                          )}
                        </span>
                      }
                      description={preset.recommended_for}
                      meta={
                        [
                          preset.params_b ? `${preset.params_b}B` : null,
                          preset.license
                            ? `许可 ${preset.license_display || preset.license}`
                            : null,
                        ]
                          .filter(Boolean)
                          .join(' · ') || undefined
                      }
                      tabIndex={
                        draft.preset_id === preset.id || (!draft.preset_id && index === 0) ? 0 : -1
                      }
                      onSelect={() => patchDraft({ preset_id: preset.id })}
                    />
                  ))}
                </div>
              )}
            </Card>
          ) : null}

          {!finished && step === 2 ? (
            <Card>
              <CardHead
                title="环境准备"
                sub="只读检查：这里不会下载权重，只展示命令。"
                actions={
                  <Button variant="secondary" size="sm" onClick={() => guideState.reload()}>
                    刷新
                  </Button>
                }
              />
              {!(draft.custom_model_path ?? '').trim() && !draft.preset_id ? (
                <Banner tone="warn" title="尚未选择模型">
                  回到上一步选择预设，或填写自定义模型路径。
                </Banner>
              ) : null}
              {(draft.custom_model_path ?? '').trim() ? (
                <Banner tone="info" title="使用自定义模型路径" live="off">
                  <code translate="no">{draft.custom_model_path}</code>
                  <div className="ds-small ds-muted">下载与许可由该路径的提供方决定。</div>
                </Banner>
              ) : null}

              {draft.preset_id ? (
                <AsyncPanel
                  state={derivePanelState({
                    loading: guideState.loading,
                    error: guideState.error,
                    data: guideState.data,
                    stale: Boolean(guideState.data) && Boolean(guideState.error),
                  })}
                  label="模型下载指引"
                  error={guideState.error}
                  onRetry={guideState.reload}
                  staleAt={guideState.updatedAt}
                  skeleton="rows"
                >
                  {guideState.data ? (
                    <div className="ds-stack" style={{ gap: 12 }}>
                      <div className="ds-row">
                        <Badge tone={guideState.data.present ? 'pass' : 'idle'}>
                          {guideState.data.present
                            ? '权重已就绪'
                            : guideState.data.partial
                              ? '权重不完整'
                              : '权重未下载'}
                        </Badge>
                        {guideState.data.license_verified ? (
                          <Badge tone="neutral">许可已核实</Badge>
                        ) : (
                          <Badge tone="warn">许可待核实</Badge>
                        )}
                        {guideState.data.disk_free_bytes !== null &&
                        guideState.data.disk_free_bytes !== undefined ? (
                          <span className="ds-small ds-muted">
                            可用空间 {formatBytes(guideState.data.disk_free_bytes)}
                          </span>
                        ) : null}
                      </div>
                      {guideState.data.license ? (
                        <div className="ds-small ds-muted">
                          许可 {guideState.data.license_display || guideState.data.license}
                        </div>
                      ) : null}
                      {guideState.data.target_dir ? (
                        <div className="ds-small">
                          目标目录：<code translate="no">{guideState.data.target_dir}</code>
                        </div>
                      ) : null}
                      <div className="ds-stack" style={{ gap: 8 }}>
                        {Object.entries(guideState.data.commands ?? {})
                          .filter(([, command]) => command.trim() !== '')
                          .map(([key, command]) => (
                            <div className="ds-row" key={key} style={{ alignItems: 'flex-start' }}>
                              <Badge tone="neutral" mono>
                                {key}
                              </Badge>
                              <code className="ds-codeblock" translate="no" style={{ flex: 1 }}>
                                {command}
                              </code>
                              <CopyButton value={command} label="复制命令" />
                            </div>
                          ))}
                      </div>
                      {!guideState.data.present ? (
                        <p className="ds-small ds-muted">
                          准备好权重后刷新即可；mock 适配器不需要真实权重也能跑通流程。
                        </p>
                      ) : null}
                    </div>
                  ) : null}
                </AsyncPanel>
              ) : null}
            </Card>
          ) : null}

          {!finished && step === 3 ? (
            <Card>
              <CardHead title="导入数据" sub="先校验，再生成不可变的数据版本。" />
              <div className="ds-form-grid">
                <Field label="数据来源" htmlFor="ds-wz-data-source">
                  <Select
                    id="ds-wz-data-source"
                    value={dataSourceType}
                    onChange={(event) => {
                      patchDraft({
                        data_source_type: event.target.value,
                        data_upload_id: undefined,
                      });
                      resetDataValidation();
                    }}
                  >
                    <option value="template">模板数据</option>
                    <option value="dir">本地目录</option>
                    <option value="content">粘贴 JSONL</option>
                  </Select>
                </Field>
                <Field label="版本名称" htmlFor="ds-wz-data-name">
                  <Input
                    id="ds-wz-data-name"
                    value={dataName}
                    onChange={(event) => patchDraft({ data_version_name: event.target.value })}
                  />
                </Field>
                {dataSourceType === 'dir' ? (
                  <Field label="目录" htmlFor="ds-wz-data-dir" hint="相对项目目录或绝对路径。">
                    <Input
                      id="ds-wz-data-dir"
                      value={draft.data_dir ?? ''}
                      spellCheck={false}
                      onChange={(event) => {
                        patchDraft({ data_dir: event.target.value, data_upload_id: undefined });
                        resetDataValidation();
                      }}
                    />
                  </Field>
                ) : null}
              </div>
              {dataSourceType === 'template' ? (
                <p className="ds-small ds-muted">
                  使用模板 <code translate="no">{draft.template_id ?? '未选择'}</code> 的种子数据。
                </p>
              ) : null}
              {dataSourceType === 'content' ? (
                <Field label="JSONL 内容" htmlFor="ds-wz-data-content" hint="每行一个 JSON 对象。">
                  <Textarea
                    id="ds-wz-data-content"
                    rows={8}
                    value={draft.data_content ?? ''}
                    spellCheck={false}
                    className="ds-raw-editor"
                    onChange={(event) => {
                      patchDraft({ data_content: event.target.value, data_upload_id: undefined });
                      resetDataValidation();
                    }}
                    placeholder='{"messages":[{"role":"user","content":"..."}]}'
                  />
                </Field>
              ) : null}

              <div className="ds-row" style={{ marginTop: 12 }}>
                <Button
                  variant="secondary"
                  loading={dataValidating}
                  onClick={() => void validateData()}
                >
                  校验数据
                </Button>
                {dataValidation ? (
                  <Badge tone={dataValidation.valid ? 'pass' : 'fail'}>
                    {dataValidation.valid ? '校验通过' : '存在错误'}
                  </Badge>
                ) : null}
              </div>

              {dataError ? (
                <Banner tone="fail" title="数据处理失败" live="alert">
                  <div className="ds-small">{toPanelError(dataError)?.message}</div>
                  {toPanelError(dataError)?.hint ? (
                    <div className="ds-tiny ds-muted">{toPanelError(dataError)?.hint}</div>
                  ) : null}
                </Banner>
              ) : null}

              {dataValidation ? (
                <div className="ds-stack" style={{ gap: 12, marginTop: 12 }}>
                  <div className="ds-chips">
                    {Object.entries(dataValidation.summary).map(([key, value]) => (
                      <Badge key={key} tone="neutral">
                        {key} · {formatCount(typeof value === 'number' ? value : Number(value))}
                      </Badge>
                    ))}
                  </div>
                  {dataValidation.issues.length > 0 ? (
                    <div className="ds-table-wrap" role="region" tabIndex={0} aria-label="数据问题">
                      <table className="ds-table">
                        <thead>
                          <tr>
                            <th>行</th>
                            <th>类型</th>
                            <th>说明</th>
                          </tr>
                        </thead>
                        <tbody>
                          {dataValidation.issues.slice(0, 50).map((issue, index) => (
                            <tr key={index}>
                              <td>{issue.row ?? '—'}</td>
                              <td>
                                <code translate="no">{issue.code ?? issue.severity ?? '—'}</code>
                              </td>
                              <td data-wrap="true">{issue.message ?? '—'}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  ) : (
                    <p className="ds-small ds-muted">没有发现问题。</p>
                  )}
                  {dataValidation.preview.length > 0 ? (
                    <details className="ds-cfg-group">
                      <summary>预览前 {Math.min(3, dataValidation.preview.length)} 条</summary>
                      <pre className="ds-codeblock" translate="no">
                        {dataValidation.preview
                          .slice(0, 3)
                          .map((item) => JSON.stringify(item))
                          .join('\n')}
                      </pre>
                    </details>
                  ) : null}

                  <div className="ds-stack" style={{ gap: 6 }}>
                    <Checkbox
                      checked={includeWarnings}
                      onChange={setIncludeWarnings}
                      id="ds-wz-include-warnings"
                    >
                      包含警告行
                    </Checkbox>
                    {numberSummary(dataValidation.summary, 'errors') > 0 ? (
                      <Checkbox
                        checked={importPassingOnly}
                        onChange={setImportPassingOnly}
                        id="ds-wz-ignore-errors"
                      >
                        仅导入通过项（丢弃错误行）
                      </Checkbox>
                    ) : null}
                  </div>

                  <div className="ds-row">
                    <Button
                      variant="primary"
                      loading={freezing}
                      disabled={
                        !dataValidation ||
                        (numberSummary(dataValidation.summary, 'errors') > 0 &&
                          !importPassingOnly) ||
                        dataName.trim() === ''
                      }
                      disabledReason={
                        numberSummary(dataValidation.summary, 'errors') > 0 && !importPassingOnly
                          ? '有错误行；勾选“仅导入通过项”或先修正数据'
                          : dataName.trim() === ''
                            ? '版本名称不能为空'
                            : '先校验数据'
                      }
                      onClick={() => void freezeData()}
                    >
                      确认并生成数据版本
                    </Button>
                  </div>
                </div>
              ) : null}

              {draft.data_version ? (
                <Banner tone="pass" title="已有数据版本">
                  <code translate="no">{draft.data_version_name ?? draft.data_version}</code>
                  <span className="ds-small ds-muted">（{shortSha(draft.data_version, 12)}）</span>
                </Banner>
              ) : null}
            </Card>
          ) : null}

          {!finished && step === 4 ? (
            <Card>
              <CardHead
                title="环境自检"
                sub="修复命令只供复制，不会在本页执行。"
                actions={
                  <Button
                    variant="secondary"
                    size="sm"
                    loading={doctorState.loading}
                    onClick={doctorState.reload}
                  >
                    重新自检
                  </Button>
                }
              />
              {noGpu ? (
                <Banner tone="info" title="未检测到可用 GPU" live="off">
                  仍可使用 mock 适配器跑通训练、评测与报告流程。
                </Banner>
              ) : null}
              <AsyncPanel
                state={doctorPanel}
                label="环境自检结果"
                error={doctorState.error}
                onRetry={doctorState.reload}
                staleAt={doctorState.updatedAt}
                skeleton="rows"
              >
                {doctor ? (
                  <>
                    <div className="ds-chips" style={{ marginBottom: 10 }}>
                      {(['ok', 'warn', 'fail', 'skip'] as const).map((key) => (
                        <Badge
                          key={key}
                          tone={
                            key === 'ok'
                              ? 'pass'
                              : key === 'warn'
                                ? 'warn'
                                : key === 'fail'
                                  ? 'fail'
                                  : 'idle'
                          }
                        >
                          {key} · {doctor.summary[key] ?? 0}
                        </Badge>
                      ))}
                    </div>
                    <DoctorList items={doctor.items} />
                  </>
                ) : null}
              </AsyncPanel>
            </Card>
          ) : null}

          {!finished && step === 5 ? (
            <div className="ds-stack" style={{ gap: 16 }}>
              <Card>
                <CardHead
                  title="服务配置"
                  sub="写入 inference/service 段、密钥文件与启动脚本。"
                  actions={
                    <Button variant="secondary" size="sm" onClick={previewState.reload}>
                      刷新预览
                    </Button>
                  }
                />
                <AsyncPanel
                  state={derivePanelState({
                    loading: previewState.loading,
                    error: previewState.error,
                    data: preview,
                    stale: Boolean(preview) && Boolean(previewState.error),
                  })}
                  label="生成预览"
                  error={previewState.error}
                  onRetry={previewState.reload}
                  staleAt={previewState.updatedAt}
                  skeleton="rows"
                >
                  {preview ? (
                    <div className="ds-stack" style={{ gap: 10 }}>
                      <div className="ds-small ds-muted">
                        Studio 端口 {preview.summary.studio_port ?? '—'} · 网关端口{' '}
                        {preview.summary.gateway_port ?? '—'}
                      </div>
                      <div
                        className="ds-table-wrap"
                        role="region"
                        tabIndex={0}
                        aria-label="将写入的文件"
                      >
                        <table className="ds-table">
                          <thead>
                            <tr>
                              <th>文件</th>
                              <th>类型</th>
                              <th>处理方式</th>
                            </tr>
                          </thead>
                          <tbody>
                            {preview.files.map((file) => (
                              <tr key={file.path}>
                                <td>
                                  <code translate="no">{file.path}</code>
                                  {file.sections ? (
                                    <div className="ds-tiny ds-muted">
                                      {file.sections.join(' · ')}
                                    </div>
                                  ) : null}
                                </td>
                                <td>{file.kind}</td>
                                <td>
                                  {file.conflict ? (
                                    <Select
                                      aria-label={`${file.path} 冲突处理`}
                                      value={decisions[file.path] ?? 'keep'}
                                      onChange={(event) =>
                                        setDecisions({
                                          ...decisions,
                                          [file.path]: event.target.value,
                                        })
                                      }
                                    >
                                      <option value="keep">保留现有</option>
                                      <option value="overwrite_backup">覆盖并备份</option>
                                      <option value="skip">跳过</option>
                                    </Select>
                                  ) : (
                                    <Badge tone="pass">创建</Badge>
                                  )}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                      <p className="ds-tiny ds-muted">
                        服务端只返回文件清单，不返回生成后的正文，因此这里不显示逐行
                        diff；回写时会在运维页的配置视图中看到实际文件。
                      </p>
                    </div>
                  ) : null}
                </AsyncPanel>
              </Card>

              <Card>
                <CardHead title="推理服务线" sub="写入后由 Studio 服务端代理访问网关。" />
                <LineFields
                  line={line}
                  errors={{ ...lineErrors, ...lineCheckError }}
                  onChange={setLine}
                />
                <div className="ds-row" style={{ marginTop: 12 }}>
                  <Button
                    variant="primary"
                    loading={generating}
                    disabled={Object.keys(lineErrors).length > 0}
                    disabledReason="先修正模型线字段"
                    onClick={() => {
                      setLineCheckError({});
                      void generateService();
                    }}
                  >
                    生成服务配置
                  </Button>
                  {draft.keys_fingerprints ? (
                    <span className="ds-small ds-muted">
                      已记录密钥指纹 {Object.keys(draft.keys_fingerprints).length} 个
                    </span>
                  ) : null}
                </div>

                {generateError ? (
                  <Banner tone="fail" title="生成服务配置失败" live="alert">
                    <div className="ds-small">{toPanelError(generateError)?.message}</div>
                    {toPanelError(generateError)?.hint ? (
                      <div className="ds-tiny ds-muted">{toPanelError(generateError)?.hint}</div>
                    ) : null}
                  </Banner>
                ) : null}

                {serviceResult ? (
                  <div className="ds-stack" style={{ gap: 10, marginTop: 12 }}>
                    <div className="ds-row" style={{ flexWrap: 'wrap' }}>
                      <Badge tone={serviceResult.config_valid === false ? 'fail' : 'pass'}>
                        {serviceResult.config_valid === false ? '配置未通过校验' : '配置已写入'}
                      </Badge>
                      {serviceResult.files.map((file) => (
                        <Badge
                          key={file.path}
                          tone={file.action === 'failed' ? 'fail' : 'neutral'}
                          mono
                        >
                          {file.path} · {file.action}
                        </Badge>
                      ))}
                    </div>
                    {serviceResult.errors && serviceResult.errors.length > 0 ? (
                      <ul className="ds-issue-list">
                        {serviceResult.errors.map((issue, index) => (
                          <li className="ds-issue" data-tone="fail" key={index}>
                            <span className="ds-small">{issue.message}</span>
                          </li>
                        ))}
                      </ul>
                    ) : null}
                    {oneTimeKeys.length > 0 ? (
                      <Banner tone="warn" title="一次性密钥：只显示这一次" live="alert">
                        <div className="ds-stack" style={{ gap: 6 }}>
                          {oneTimeKeys.map(([name, key]) => (
                            <div className="ds-row" key={name} style={{ flexWrap: 'wrap' }}>
                              <Badge tone="neutral" mono>
                                {name}
                              </Badge>
                              <code className="ds-codeblock" translate="no" style={{ flex: 1 }}>
                                {key.value}
                              </code>
                              <CopyButton value={key.value ?? ''} label={`复制 ${name} 密钥`} />
                              <span className="ds-tiny ds-muted">指纹 {key.fingerprint}</span>
                            </div>
                          ))}
                        </div>
                        <Checkbox checked={keysAck} onChange={setKeysAck} id="ds-wz-saved-keys">
                          我已保存这两把密钥，之后无法再次查看
                        </Checkbox>
                      </Banner>
                    ) : (
                      <Banner tone="info" title="密钥保留在服务端" live="off">
                        已存在的密钥没有回传；只记录了指纹
                        {Object.keys(generatedFingerprints).length > 0
                          ? `（${Object.entries(generatedFingerprints)
                              .map(([name, value]) => `${name}: ${value}`)
                              .join('，')}）`
                          : ''}
                        。
                      </Banner>
                    )}
                  </div>
                ) : null}

                {wizard?.keys_generated && !serviceResult ? (
                  <Banner tone="info" title="密钥已生成，不可再次查看" live="off">
                    <span className="ds-small">
                      浏览器不会保存密钥正文；需要重置时，请在密钥文件上使用备份。
                    </span>
                  </Banner>
                ) : null}
              </Card>
            </div>
          ) : null}

          {!finished && step === 6 ? (
            <div className="ds-stack" style={{ gap: 16 }}>
              <Card>
                <CardHead title="首次训练" sub="使用玩具数据与 mock 适配器也能验证整条流水线。" />
                <div className="ds-form-grid">
                  <Field label="数据版本" htmlFor="ds-wz-run-data">
                    <Input
                      id="ds-wz-run-data"
                      value={draft.data_version_name ?? draft.data_version ?? ''}
                      readOnly
                      placeholder="尚未生成"
                    />
                  </Field>
                  <Field label="训练适配器" htmlFor="ds-wz-run-adapter">
                    <Select
                      id="ds-wz-run-adapter"
                      value={adapter}
                      onChange={(event) => setAdapter(event.target.value)}
                    >
                      <option value="mock">mock（无需 GPU）</option>
                      <option value="sft">{sftLabel}</option>
                    </Select>
                  </Field>
                </div>
                <div className="ds-row" style={{ marginTop: 8 }}>
                  <Button
                    variant="primary"
                    icon="play"
                    loading={creatingRun}
                    disabled={!draft.data_version}
                    disabledReason="先在第 3 步生成数据版本"
                    onClick={() => void createRun()}
                  >
                    {runId ? '重新启动一轮训练' : '开始训练'}
                  </Button>
                  {runId ? (
                    <Link
                      className="ds-btn"
                      data-variant="secondary"
                      data-size="sm"
                      to={`/train?run=${encodeURIComponent(runId)}`}
                    >
                      在训练页打开
                    </Link>
                  ) : null}
                </div>
                {runError ? (
                  <Banner tone="fail" title="启动训练失败" live="alert">
                    <div className="ds-small">{toPanelError(runError)?.message}</div>
                    {activeConflict ? (
                      <div className="ds-row" style={{ marginTop: 8 }}>
                        <span className="ds-small ds-muted">已有运行中的 run。</span>
                        <Button
                          variant="secondary"
                          size="sm"
                          onClick={() => {
                            patchDraft({ run_id: activeConflict });
                            setActiveConflict(null);
                            setRunError(null);
                          }}
                        >
                          查看进行中的 run
                        </Button>
                        <Link
                          className="ds-btn"
                          data-variant="ghost"
                          data-size="sm"
                          to={`/train?run=${encodeURIComponent(activeConflict)}`}
                        >
                          去训练页
                        </Link>
                      </div>
                    ) : null}
                  </Banner>
                ) : null}
              </Card>

              {runId ? (
                <Card>
                  <CardHead
                    title="运行进度"
                    sub={
                      <span className="ds-row">
                        <code translate="no">{runId}</code>
                        {runDetail ? (
                          <>
                            <Badge tone={runDetail.verdict ? 'neutral' : 'idle'}>
                              {runDetail.verdict
                                ? verdictLabel(runDetail.verdict)
                                : runDetail.status}
                            </Badge>
                            <span>{formatDuration(runDetail.duration_s)}</span>
                          </>
                        ) : null}
                      </span>
                    }
                    actions={
                      <Button
                        variant="ghost"
                        size="sm"
                        icon="refresh"
                        onClick={detailState.refetch}
                      >
                        刷新
                      </Button>
                    }
                  />
                  <AsyncPanel
                    state={runPanel}
                    label="运行详情"
                    error={detailState.error}
                    onRetry={detailState.refetch}
                    staleAt={detailState.updatedAt}
                    skeleton="rows"
                  >
                    {runDetail ? (
                      <div className="ds-stack" style={{ gap: 12 }}>
                        <PipelineStages
                          stages={runDetail.stages}
                          layout="horizontal"
                          onRetry={(stage) => setRetryStage(stage)}
                        />
                        {runDetail.error?.message ? (
                          <Banner tone="fail" title="运行失败" live="alert">
                            <span className="ds-small">{runDetail.error.message}</span>
                          </Banner>
                        ) : null}
                        {runDetail.train ? (
                          <LossChart
                            loss={runDetail.train.loss}
                            downsampled={runDetail.train.downsampled}
                            totalSteps={runDetail.train.total_steps}
                          />
                        ) : null}
                        <div className="ds-row ds-small ds-muted">
                          {runDetail.train?.final_loss !== null &&
                          runDetail.train?.final_loss !== undefined ? (
                            <span>最终 loss {runDetail.train.final_loss}</span>
                          ) : null}
                          {runDetail.data_version ? (
                            <span>数据 {runDetail.data_version.name}</span>
                          ) : null}
                          {runDetail.training.preset ? (
                            <span>预设 {runDetail.training.preset}</span>
                          ) : null}
                        </div>
                      </div>
                    ) : null}
                  </AsyncPanel>

                  <LogTail
                    lines={logsState.data?.lines ?? []}
                    label="训练日志"
                    loading={logsState.loading}
                    onRefresh={logsState.refetch}
                    emptyText="日志将在阶段开始后出现。"
                  />
                </Card>
              ) : null}

              {terminal && evalDetail ? (
                <Card>
                  <CardHead title="评测与门禁" />
                  <ConclusionCard
                    identity={{
                      runId: runId ?? '',
                      preset: runDetail?.training.preset,
                      dataVersion: runDetail?.data_version?.name,
                      createdAt: runDetail?.finished_at,
                    }}
                    verdict={evalDetail.verdict}
                    verdictReason={evalDetail.verdict_reason}
                    baseline={
                      evalDetail.baseline_run_id ? { runId: evalDetail.baseline_run_id } : null
                    }
                    deltaPp={evalDetail.delta_pp}
                    comparable={evalDetail.comparable}
                    primaryAction={{ label: '去 Playground 试跑', href: '/playground' }}
                    secondaryAction={
                      report
                        ? {
                            label: '查看报告',
                            href: `/reports?id=${encodeURIComponent(report.id)}`,
                          }
                        : runDetail?.links?.report
                          ? { label: '查看报告', href: runDetail.links.report }
                          : null
                    }
                  />
                  <div style={{ marginTop: 12 }}>
                    <GateTable gates={evalDetail.gates} comparable={evalDetail.comparable} />
                  </div>
                </Card>
              ) : null}
              {terminal && !evalDetail ? (
                <Banner tone="info" title="评测结果尚未就绪" live="off">
                  <span className="ds-small">
                    运行已结束，但还没有可读取的评测；稍后可在评测页查看。
                  </span>
                </Banner>
              ) : null}
            </div>
          ) : null}

          {!finished && step === 7 ? (
            <div className="ds-stack" style={{ gap: 16 }}>
              <Card>
                <CardHead title="追加推理线（可选）" sub="写入前会备份现有 distill.yaml。" />
                <LineFields
                  line={line}
                  errors={{ ...lineErrors, ...lineCheckError }}
                  onChange={setLine}
                />
                <div className="ds-row" style={{ marginTop: 12 }}>
                  <Button
                    variant="secondary"
                    disabled={Object.keys(lineErrors).length > 0 || !(wizard?.has_keys ?? false)}
                    disabledReason={
                      !(wizard?.has_keys ?? false)
                        ? '先在第 5 步生成服务配置与密钥'
                        : '先修正模型线字段'
                    }
                    onClick={() => {
                      setLineCheckError({});
                      setAppendOpen(true);
                    }}
                  >
                    追加并写回配置
                  </Button>
                  <span className="ds-small ds-muted">
                    不改变密钥文件；仅重写服务段并保留备份。
                  </span>
                </div>
                {appendError ? (
                  <Banner tone="fail" title="追加推理线失败" live="alert">
                    <span className="ds-small">{toPanelError(appendError)?.message}</span>
                  </Banner>
                ) : null}
                {appendResult ? (
                  <div className="ds-chips" style={{ marginTop: 10 }}>
                    {appendResult.files.map((file) => (
                      <Badge
                        key={file.path}
                        tone={file.action === 'failed' ? 'fail' : 'neutral'}
                        mono
                      >
                        {file.path} · {file.action}
                      </Badge>
                    ))}
                  </div>
                ) : null}
              </Card>

              <Card>
                <CardHead title="上游服务探测" sub="只请求探测端点，不发送任何训练数据。" />
                {providersState.loading ? <Skeleton shape="line" /> : null}
                {providers.length > 0 ? (
                  <div className="ds-stack" style={{ gap: 8 }}>
                    {providers.map((provider) => (
                      <div className="ds-row" key={provider.name} style={{ flexWrap: 'wrap' }}>
                        <span style={{ minWidth: 120 }}>{provider.name}</span>
                        <Badge tone={provider.key_present ? 'pass' : 'idle'}>
                          {provider.key_present ? '密钥已配置' : '密钥未配置'}
                        </Badge>
                        <code className="ds-tiny" translate="no">
                          {provider.base_url ?? '—'}
                        </code>
                        <Button
                          variant="ghost"
                          size="sm"
                          loading={providerBusy === provider.name}
                          onClick={() => void checkProvider({ name: provider.name }, provider.name)}
                        >
                          检查
                        </Button>
                      </div>
                    ))}
                  </div>
                ) : (
                  <p className="ds-small ds-muted">没有配置上游 provider；可跳过。</p>
                )}
                <div className="ds-row" style={{ marginTop: 10 }}>
                  <Button
                    variant="secondary"
                    size="sm"
                    disabled={line.base_url.trim() === ''}
                    disabledReason="先填写 base_url"
                    loading={providerBusy === 'form'}
                    onClick={() =>
                      void checkProvider(
                        {
                          base_url: line.base_url.trim(),
                          model: line.model_name.trim(),
                          ...(line.api_key_env.trim()
                            ? { api_key_env: line.api_key_env.trim() }
                            : {}),
                        },
                        'form',
                      )
                    }
                  >
                    探测当前 base_url
                  </Button>
                </div>
                {providerError ? (
                  <Banner tone="fail" title="探测请求失败" live="alert">
                    <span className="ds-small">{toPanelError(providerError)?.message}</span>
                  </Banner>
                ) : null}
                {providerCheck ? (
                  <Banner
                    tone={
                      providerCheck.reachable ? (providerCheck.error ? 'warn' : 'pass') : 'fail'
                    }
                    title={providerCheck.reachable ? '端点可达' : '端点不可达'}
                    live="status"
                  >
                    <div className="ds-small">
                      {providerCheck.latency_ms !== undefined
                        ? `${providerCheck.latency_ms} ms · `
                        : ''}
                      密钥{providerCheck.key_present ? '已配置' : '未配置'}
                      {providerCheck.model_echo ? ` · 返回模型 ${providerCheck.model_echo}` : ''}
                    </div>
                    {providerCheck.error ? (
                      <div className="ds-tiny ds-muted">
                        {providerCheck.error.message} {providerCheck.error.hint}
                      </div>
                    ) : null}
                  </Banner>
                ) : null}
              </Card>

              <Card>
                <CardHead
                  title="训练命令模板检查"
                  sub="在临时目录中执行一次，校验 metrics 与检查点；不会改动项目。"
                />
                <Field
                  label="命令模板"
                  htmlFor="ds-wz-command"
                  hint="支持 {dataset} {manifest} {base_model} {out} {params} 占位符。"
                >
                  <Textarea
                    id="ds-wz-command"
                    rows={3}
                    className="ds-raw-editor"
                    spellCheck={false}
                    value={commandText}
                    onChange={(event) => setCommandText(event.target.value)}
                    placeholder="python3 train.py --dataset {dataset} --out {out}"
                  />
                </Field>
                <div className="ds-row" style={{ marginTop: 8 }}>
                  <Button
                    variant="secondary"
                    loading={commandBusy}
                    onClick={() => void checkCommand()}
                  >
                    检查命令
                  </Button>
                  <span className="ds-small ds-muted">
                    命令由 Studio 服务端在隔离临时目录中执行。
                  </span>
                </div>
                {commandError ? (
                  <Banner tone="fail" title="命令检查失败" live="alert">
                    <span className="ds-small">{commandError}</span>
                  </Banner>
                ) : null}
                {commandResult ? (
                  <div className="ds-stack" style={{ gap: 8, marginTop: 10 }}>
                    <div className="ds-row" style={{ flexWrap: 'wrap' }}>
                      <Badge tone={commandResult.exit_code === 0 ? 'pass' : 'fail'}>
                        退出码 {commandResult.exit_code}
                      </Badge>
                      {Object.entries(commandResult.checks).map(([key, value]) => (
                        <Badge key={key} tone={value === 'ok' ? 'pass' : 'warn'}>
                          {key} · {value}
                        </Badge>
                      ))}
                    </div>
                    <div className="ds-small ds-muted">argv</div>
                    <pre className="ds-codeblock" translate="no">
                      {commandResult.argv.join('\n')}
                    </pre>
                    {commandResult.log_tail ? (
                      <pre className="ds-codeblock" translate="no">
                        {commandResult.log_tail}
                      </pre>
                    ) : null}
                  </div>
                ) : null}
              </Card>

              <Card>
                <CardHead title="完成设置" />
                <p className="ds-small ds-muted">
                  完成后可在概览、训练、评测、报告与 Playground 之间继续操作；向导草稿仍会保留。
                </p>
                <div className="ds-row">
                  <Button variant="primary" icon="check" onClick={() => void finishWizard()}>
                    完成向导
                  </Button>
                  <Button variant="ghost" onClick={() => void finishWizard()}>
                    跳过推理线并完成
                  </Button>
                </div>
              </Card>
            </div>
          ) : null}

          {!finished && step < 7 ? (
            <div className="ds-row" style={{ justifyContent: 'space-between', flexWrap: 'wrap' }}>
              <div className="ds-row">
                <Button
                  variant="secondary"
                  icon="arrowLeft"
                  disabled={step === 1}
                  disabledReason="已经是第一步"
                  onClick={() => goStep(step - 1)}
                >
                  上一步
                </Button>
                <Button variant="ghost" disabled={step === 7} onClick={() => void skipStep(step)}>
                  跳过此步
                </Button>
              </div>
              <Button
                variant="primary"
                disabled={Boolean(nextDisabledReason)}
                disabledReason={nextDisabledReason ?? undefined}
                onClick={() => {
                  if (step === 3) {
                    resetDataValidation();
                  }
                  goStep(step + 1);
                }}
              >
                下一步
                <Icon name="arrowRight" size={14} />
              </Button>
            </div>
          ) : null}
        </div>
      </AsyncPanel>

      <ConfirmDialog
        open={appendOpen}
        title="追加推理线并写回配置"
        description="将重写 distill.yaml 的服务相关段落，覆盖前会创建时间戳备份。密钥文件与脚本保持不变。"
        confirmLabel="确认写回"
        busy={appending}
        onCancel={() => setAppendOpen(false)}
        onConfirm={() => void appendLine()}
      >
        <div className="ds-small ds-muted">
          模型线 <code translate="no">{line.name}</code> · 模式 {line.mode} · 模型{' '}
          <code translate="no">{line.model_name}</code>
        </div>
      </ConfirmDialog>

      <ConfirmDialog
        open={retryStage !== null}
        title={`重试阶段 ${retryStage ?? ''}`}
        description="只会重新运行这个阶段；前置阶段未完成时服务端会拒绝。"
        confirmLabel="重试"
        busy={retrying}
        onCancel={() => setRetryStage(null)}
        onConfirm={() => void submitRetry()}
      />
    </>
  );
}

function LineFields({
  line,
  errors,
  onChange,
}: {
  line: LineDraft;
  errors: Record<string, string>;
  onChange: (patch: Partial<LineDraft>) => void;
}) {
  return (
    <div className="ds-form-grid">
      <Field
        label="线名称"
        htmlFor="ds-wz-line-name"
        hint="小写字母、数字、下划线、连字符。"
        error={errors.name}
      >
        <Input
          id="ds-wz-line-name"
          value={line.name}
          spellCheck={false}
          aria-invalid={errors.name ? true : undefined}
          onChange={(event) => onChange({ name: event.target.value })}
        />
      </Field>
      <Field label="模式" htmlFor="ds-wz-line-mode">
        <Select
          id="ds-wz-line-mode"
          value={line.mode}
          onChange={(event) => onChange({ mode: event.target.value })}
        >
          <option value="mock">mock</option>
          <option value="vllm">vllm</option>
          <option value="openai_proxy">openai_proxy</option>
        </Select>
      </Field>
      <Field label="模型名" htmlFor="ds-wz-line-model" error={errors.model_name}>
        <Input
          id="ds-wz-line-model"
          value={line.model_name}
          spellCheck={false}
          aria-invalid={errors.model_name ? true : undefined}
          onChange={(event) => onChange({ model_name: event.target.value })}
        />
      </Field>
      <Field
        label="上游 base_url"
        htmlFor="ds-wz-line-base"
        hint="openai_proxy 必填；只接受 http(s)。"
        error={errors.base_url}
      >
        <Input
          id="ds-wz-line-base"
          value={line.base_url}
          spellCheck={false}
          aria-invalid={errors.base_url ? true : undefined}
          onChange={(event) => onChange({ base_url: event.target.value })}
          placeholder="https://example.com/v1"
        />
      </Field>
      <Field
        label="api_key_env"
        htmlFor="ds-wz-line-env"
        hint="只写环境变量名，不写密钥本身。"
        error={errors.api_key_env}
      >
        <Input
          id="ds-wz-line-env"
          value={line.api_key_env}
          spellCheck={false}
          aria-invalid={errors.api_key_env ? true : undefined}
          onChange={(event) => onChange({ api_key_env: event.target.value })}
          placeholder="PROVIDER_API_KEY"
        />
      </Field>
      <Field label="检查点目录" htmlFor="ds-wz-line-ckpt" hint="可选；留空使用项目默认。">
        <Input
          id="ds-wz-line-ckpt"
          value={line.ckpt_root}
          spellCheck={false}
          onChange={(event) => onChange({ ckpt_root: event.target.value })}
        />
      </Field>
      <Field
        label="GPU 编号"
        htmlFor="ds-wz-line-gpu"
        hint="可选；仅本机 vllm 使用。"
        error={errors.gpu}
      >
        <Input
          id="ds-wz-line-gpu"
          value={line.gpu}
          inputMode="numeric"
          aria-invalid={errors.gpu ? true : undefined}
          onChange={(event) => onChange({ gpu: event.target.value })}
          placeholder="0"
        />
      </Field>
    </div>
  );
}
