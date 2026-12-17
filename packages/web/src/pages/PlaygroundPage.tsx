import { useEffect, useMemo, useRef, useState } from 'react';
import type { KeyboardEvent } from 'react';
import { Link } from 'react-router-dom';
import { useApp, useGatewayBase } from '../app/context';
import { useRootBreakpoint } from '../app/useContainerBreakpoint';
import { AsyncPanel, derivePanelState, toPanelError } from '../components/domain/AsyncPanel';
import { StatusDot } from '../components/domain/StatusDot';
import { CopyButton } from '../components/domain/CopyButton';
import { Badge } from '../components/ui/Badge';
import { Banner } from '../components/ui/Banner';
import { Button, IconButton } from '../components/ui/Button';
import { Card, CardHead } from '../components/ui/Card';
import { Drawer, ConfirmDialog } from '../components/ui/Dialog';
import { Field, Input, Textarea } from '../components/ui/Field';
import { PageHeader } from '../components/ui/PageHeader';
import { SegmentedControl } from '../components/ui/Tabs';
import { Icon } from '../components/ui/icons';
import { ApiClient, ApiError } from '../lib/apiClient';
import { EMPTY_VALUE, NOT_RECORDED, formatClock, formatCount, shortSha } from '../lib/format';
import { clearKey, readKey, writeKey } from '../lib/keyStore';
import { gatewayLabel, gatewayTone } from '../lib/statusMap';
import type {
  GatewayChatMessage,
  GatewayChatResponse,
  GatewayInferResponse,
  GatewayMeta,
  InferenceLine,
  InferenceLinesPayload,
} from '../lib/types';
import { usePolling } from '../lib/usePolling';
import { useUrlState } from '../lib/useUrlState';

type Mode = 'chat' | 'single';

/** Neutral starter prompts; they only fill the composer. */
const SAMPLE_PROMPTS = ['概括这段文本', '把这句话改写得更简洁', '给这段内容起一个标题'];

/** Studio-server passthrough routes; mirrors `inference_proxy.PROXY_PREFIX`. */
const PROXY_PATH = '/api/inference/proxy';

interface ChatTurn {
  role: 'user' | 'assistant';
  content: string;
}

interface NumberField {
  raw: string;
  error: string | null;
}

const EMPTY_NUMBERS = {
  temperature: { raw: '', error: null } as NumberField,
  topP: { raw: '', error: null } as NumberField,
  maxTokens: { raw: '', error: null } as NumberField,
};

function parseNumber(
  field: NumberField,
  min: number,
  max: number | null,
  label: string,
  integer = false,
): number | undefined {
  if (field.raw.trim() === '') return undefined;
  const value = Number(field.raw);
  if (!Number.isFinite(value)) throw new Error(`${label}必须是数字。`);
  if (integer && !Number.isInteger(value)) throw new Error(`${label}必须是整数。`);
  if (value < min) throw new Error(`${label}不能小于 ${min}。`);
  if (max !== null && value > max) throw new Error(`${label}不能大于 ${max}。`);
  return value;
}

function numberError(
  field: NumberField,
  min: number,
  max: number | null,
  label: string,
  integer = false,
): string | null {
  try {
    parseNumber(field, min, max, label, integer);
    return null;
  } catch (error) {
    return error instanceof Error ? error.message : '数值不合法。';
  }
}

function numericDefault(value: unknown, fallback: number): number {
  return typeof value === 'number' && Number.isFinite(value) ? value : fallback;
}

function defaultText(value: number, integer = false): string {
  return integer ? String(value) : value.toFixed(1);
}

function metaRows(
  meta: GatewayMeta | undefined,
  requestId?: string | null,
): Array<[string, string]> {
  if (!meta) return [];
  const millis = (value: number | null | undefined) =>
    value === null || value === undefined ? EMPTY_VALUE : `${value.toFixed(0)} ms`;
  return [
    ['模型线', meta.line ?? EMPTY_VALUE],
    ['模型', meta.model ?? EMPTY_VALUE],
    ['sha', meta.sha ? shortSha(meta.sha, 20) : EMPTY_VALUE],
    ['首字耗时', millis(meta.ttft_ms)],
    ['总耗时', millis(meta.total_ms)],
    ['prompt tokens', formatCount(meta.prompt_tokens)],
    ['completion tokens', formatCount(meta.completion_tokens)],
    ['结束原因', meta.finish_reason ?? EMPTY_VALUE],
    ['X-Request-Id', requestId ?? EMPTY_VALUE],
  ];
}

interface StatusCopy {
  title: string;
  hint: string;
}

/**
 * Gateway failures keep their server message; this table adds the local
 * title and next step the design dictionary asks for (PG-08).
 */
const STATUS_COPY: Record<number, StatusCopy> = {
  401: {
    title: '需要访问令牌（401）。请输入 infer key。',
    hint: '在「推理密钥」中填写 inference 范围的密钥后重试。',
  },
  403: {
    title: '密钥权限不足（403）。',
    hint: '该密钥缺少 inference scope；请换用 inference 范围的密钥。',
  },
  422: {
    title: '请求参数不合法（422）。',
    hint: '检查 temperature、top_p 与 max_tokens 的取值范围后重试。',
  },
  429: {
    title: '请求过于频繁（429）。',
    hint: '稍等片刻再重试；也可以降低发送频率。',
  },
  502: {
    title: '推理网关不可达（502）。',
    hint: '启动蒸馏网关 distill-studio gateway 后重试。',
  },
  503: {
    title: '推理上游不可用（503）。',
    hint: '上游模型服务暂不可用；稍后重试或查看服务日志。',
  },
  504: {
    title: '推理超时（504）。',
    hint: '本次请求超时，可以重试；长对话可调小 max_tokens。',
  },
};

export function statusCopy(status: number | null | undefined): StatusCopy | null {
  if (status === null || status === undefined) return null;
  return STATUS_COPY[status] ?? null;
}

/**
 * The gateway speaks English in its error envelopes (`missing API key`,
 * `unknown API key`); translate those into the same local guidance instead of
 * leaving the user with the raw text.
 */
export function authHint(message: string): string | null {
  const text = message.toLowerCase();
  if (text.includes('missing') || text.includes('required') || text.includes('not provided')) {
    return '还没有填写 infer key：在「推理密钥」里粘贴 inference 范围的密钥后重试。';
  }
  if (
    text.includes('unknown') ||
    text.includes('invalid') ||
    text.includes('incorrect') ||
    text.includes('unauthorized')
  ) {
    return '服务端不识别这个密钥：确认它是 inference 范围的 key，且没有多余空格或引号。';
  }
  return null;
}

export function PlaygroundPage() {
  const { api, config } = useApp();
  const gatewayBase = useGatewayBase();
  const { get, set } = useUrlState();
  const layoutRef = useRef<HTMLDivElement>(null);
  // Follow the shell's root container breakpoint (`data-bp`), not this page's
  // inner content width: at shell `lg` the params stay beside the request even
  // when the main column itself is narrower than 1024.
  const shellBreakpoint = useRootBreakpoint(layoutRef);
  const narrow = shellBreakpoint !== null && shellBreakpoint !== 'lg';
  const linesState = usePolling(
    (signal) => api.get<InferenceLinesPayload>('/api/inference/lines', { signal }),
    { intervalMs: 10_000 },
  );
  const lines = linesState.data?.lines ?? [];

  const [mode, setMode] = useState<Mode>(() => (get('mode') === 'single' ? 'single' : 'chat'));
  const [paramsOpen, setParamsOpen] = useState(false);
  const [lineSwitchTarget, setLineSwitchTarget] = useState<string | null>(null);
  const [clearOpen, setClearOpen] = useState(false);
  const [key, setKey] = useState(() => readKey() ?? '');
  const [showKey, setShowKey] = useState(false);
  const keyRef = useRef<HTMLInputElement>(null);

  const modelOptions = useMemo(
    () =>
      lines
        .filter((line) => line.model_name || line.model)
        .map((line) => ({
          line,
          model: line.model_name ?? line.model ?? '',
          label: `${line.name} · ${line.model_name ?? line.model}`,
        })),
    [lines],
  );
  const [lineName, setLineName] = useState(() => get('line') ?? '');
  const selectedLine: InferenceLine | null =
    modelOptions.find((option) => option.line.name === lineName)?.line ??
    modelOptions[0]?.line ??
    null;
  const selectedModel = selectedLine?.model_name ?? selectedLine?.model ?? '';
  const lineDefaults = selectedLine?.defaults ?? {};
  const defaultTemperature = numericDefault(lineDefaults.temperature, 0);
  const defaultTopP = numericDefault(lineDefaults.top_p, 1);
  const defaultMaxTokens = numericDefault(lineDefaults.max_tokens, 256);

  const [systemPrompt, setSystemPrompt] = useState('');
  const [numbers, setNumbers] = useState(EMPTY_NUMBERS);

  const [turns, setTurns] = useState<ChatTurn[]>([]);
  const [draft, setDraft] = useState('');
  const [chatMeta, setChatMeta] = useState<GatewayMeta | null>(null);
  const [chatRequestId, setChatRequestId] = useState<string | null>(null);

  const [singleInput, setSingleInput] = useState('');
  const [singleOutput, setSingleOutput] = useState<string | null>(null);
  const [singleResponse, setSingleResponse] = useState<GatewayInferResponse | null>(null);
  const [singleMeta, setSingleMeta] = useState<GatewayMeta | null>(null);
  const [singleRequestId, setSingleRequestId] = useState<string | null>(null);
  const [singleTab, setSingleTab] = useState<'formatted' | 'raw'>('formatted');

  const [loading, setLoading] = useState(false);
  const [stopped, setStopped] = useState(false);
  const [requestError, setRequestError] = useState<unknown>(null);
  const [localError, setLocalError] = useState<string | null>(null);
  const [keyError, setKeyError] = useState<string | null>(null);
  /** Clock time of the last successful response, kept when a retry fails. */
  const [lastSuccessAt, setLastSuccessAt] = useState<string | null>(null);
  const [resultStale, setResultStale] = useState(false);
  const abortRef = useRef<AbortController | null>(null);

  const requestFailure = toPanelError(requestError);
  const status = requestError instanceof ApiError ? requestError.status : null;
  const copy = statusCopy(status);
  const authFailure = status === 401;
  const authGuidance = authFailure
    ? (authHint(requestFailure?.message ?? '') ?? copy?.hint ?? null)
    : null;
  const numberErrors = {
    temperature: numberError(numbers.temperature, 0, 2, 'temperature'),
    topP: numberError(numbers.topP, 0, 1, 'top_p'),
    maxTokens: numberError(numbers.maxTokens, 1, 8192, 'max_tokens', true),
  };
  const hasNumberError = Object.values(numberErrors).some((value) => value !== null);

  const persistKey = () => {
    if (key.trim() === '') clearKey();
    else writeKey(key.trim());
  };

  const samplingPayload = () => {
    const payload: Record<string, number> = {};
    const temperature = parseNumber(numbers.temperature, 0, 2, 'temperature');
    const topP = parseNumber(numbers.topP, 0, 1, 'top_p');
    const maxTokens = parseNumber(numbers.maxTokens, 1, 8192, 'max_tokens', true);
    if (temperature !== undefined) payload.temperature = temperature;
    if (topP !== undefined) payload.top_p = topP;
    if (maxTokens !== undefined) payload.max_tokens = maxTokens;
    return payload;
  };

  const request = async <T,>(
    path: string,
    body: Record<string, unknown>,
  ): Promise<{ data: T; requestId: string | null }> => {
    // Same-origin: the Studio server forwards to the gateway, so the browser
    // never makes a cross-origin request and needs no gateway CORS entry.
    const client = new ApiClient({
      baseUrl: config.apiBase,
      token: key.trim() === '' ? null : key.trim(),
      timeoutMs: 120_000,
    });
    const controller = new AbortController();
    abortRef.current = controller;
    return client.requestDetailed<T>(`${PROXY_PATH}${path}`, {
      method: 'POST',
      body,
      signal: controller.signal,
      timeoutMs: 120_000,
    });
  };

  const stop = () => {
    abortRef.current?.abort();
  };

  const fail = (caught: unknown) => {
    if (caught instanceof ApiError && caught.code === 'aborted') {
      setStopped(true);
      return;
    }
    setRequestError(caught);
    if (caught instanceof ApiError && caught.status === 401) {
      setKeyError('需要 infer key：粘贴 inference 范围的密钥后重试。');
      window.setTimeout(() => keyRef.current?.focus(), 0);
    }
    // A failed retry never erases the last good answer; it marks it as old.
    if (lastSuccessAt !== null) setResultStale(true);
  };

  const markSuccess = () => {
    setLastSuccessAt(formatClock(new Date()));
    setResultStale(false);
    setKeyError(null);
  };

  const sendChat = async () => {
    const content = draft.trim();
    if (content === '' || loading) return;
    if (selectedModel === '') {
      setLocalError('当前没有可用的模型 id；先在模型页确认模型线已加载。');
      return;
    }
    setLocalError(null);
    setRequestError(null);
    setKeyError(null);
    setStopped(false);
    persistKey();
    const nextTurns: ChatTurn[] = [...turns, { role: 'user', content }];
    setTurns(nextTurns);
    setDraft('');
    setLoading(true);
    try {
      const messages: GatewayChatMessage[] = [];
      if (systemPrompt.trim() !== '')
        messages.push({ role: 'system', content: systemPrompt.trim() });
      for (const turn of nextTurns) messages.push({ role: turn.role, content: turn.content });
      const { data: response, requestId } = await request<GatewayChatResponse>(
        '/v1/chat/completions',
        {
          ...samplingPayload(),
          ...(selectedLine ? { line: selectedLine.name } : {}),
          model: selectedModel,
          messages,
          stream: false,
        },
      );
      const answer =
        response.choices?.[0]?.message?.content ?? response.output ?? response.text ?? '';
      setTurns((current) => [...current, { role: 'assistant', content: answer }]);
      setChatMeta(response.meta ?? null);
      setChatRequestId(requestId);
      markSuccess();
    } catch (caught) {
      fail(caught);
    } finally {
      setLoading(false);
      abortRef.current = null;
    }
  };

  const sendSingle = async () => {
    const input = singleInput.trim();
    if (input === '' || loading) return;
    setLocalError(null);
    setRequestError(null);
    setKeyError(null);
    setStopped(false);
    persistKey();
    setLoading(true);
    try {
      const { data: response, requestId } = await request<GatewayInferResponse>('/v1/infer', {
        ...samplingPayload(),
        ...(selectedLine ? { line: selectedLine.name } : {}),
        ...(selectedModel ? { model: selectedModel } : {}),
        input,
        ...(systemPrompt.trim() !== '' ? { system_prompt: systemPrompt.trim() } : {}),
      });
      const output =
        typeof response.output === 'string'
          ? response.output
          : typeof response.text === 'string'
            ? response.text
            : response.output !== undefined
              ? JSON.stringify(response.output, null, 2)
              : response.result !== undefined
                ? JSON.stringify(response.result, null, 2)
                : '';
      setSingleOutput(output);
      setSingleResponse(response);
      setSingleMeta(response.meta ?? null);
      setSingleRequestId(requestId);
      setSingleTab('formatted');
      markSuccess();
    } catch (caught) {
      fail(caught);
    } finally {
      setLoading(false);
      abortRef.current = null;
    }
  };

  const onComposerKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing) return;
    event.preventDefault();
    void sendChat();
  };

  const resetConversation = () => {
    setTurns([]);
    setChatMeta(null);
    setRequestError(null);
    setStopped(false);
  };

  const clearStoredKey = () => {
    clearKey();
    setKey('');
    setShowKey(false);
    setRequestError(null);
  };

  /** Fill the numeric fields with this line's configured defaults. */
  const fillDefaults = (temperature: number, topP: number, maxTokens: number) => {
    setNumbers({
      temperature: { raw: defaultText(temperature), error: null },
      topP: { raw: defaultText(topP), error: null },
      maxTokens: { raw: defaultText(maxTokens, true), error: null },
    });
  };

  const restoreDefaults = () => fillDefaults(defaultTemperature, defaultTopP, defaultMaxTokens);

  /** Switching lines also re-seeds the default values from the new line. */
  const switchLine = (name: string) => {
    const line = modelOptions.find((option) => option.line.name === name)?.line ?? null;
    const defaults = line?.defaults ?? {};
    fillDefaults(
      numericDefault(defaults.temperature, 0),
      numericDefault(defaults.top_p, 1),
      numericDefault(defaults.max_tokens, 256),
    );
    setLineName(name);
    set({ line: name === '' ? null : name });
    setLineSwitchTarget(null);
  };

  useEffect(() => {
    if (lineName === '' || modelOptions.length === 0) return;
    if (modelOptions.some((option) => option.line.name === lineName)) return;
    const fallback = modelOptions[0]?.line.name ?? '';
    setLineName(fallback);
    set({ line: fallback === '' ? null : fallback });
  }, [lineName, modelOptions, set]);

  const linesPanel = derivePanelState({
    loading: linesState.loading,
    error: linesState.error,
    data: linesState.data,
    stale: Boolean(linesState.data) && Boolean(linesState.error),
  });

  const singleRaw =
    singleResponse === null ? (singleOutput ?? '') : JSON.stringify(singleResponse, null, 2);

  // The same fields render in the side panel on wide screens and in the
  // drawer below 1024px; only one copy is mounted at a time.
  const paramsForm = (
    <>
      <div className="ds-form-grid">
        <Field label="模型线" htmlFor="ds-pg-line">
          <select
            id="ds-pg-line"
            className="ds-select"
            value={selectedLine?.name ?? ''}
            onChange={(event) => {
              if (event.target.value === (selectedLine?.name ?? '')) return;
              setLineSwitchTarget(event.target.value);
            }}
          >
            {modelOptions.length === 0 ? (
              <option value="">没有可用模型线</option>
            ) : (
              modelOptions.map((option) => (
                <option key={option.line.name} value={option.line.name}>
                  {option.label}
                </option>
              ))
            )}
          </select>
        </Field>
        <Field label="模型 id" htmlFor="ds-pg-model" hint="聊天接口必须携带模型 id。">
          <Input id="ds-pg-model" value={selectedModel} readOnly />
        </Field>
        <Field
          label="temperature"
          htmlFor="ds-pg-temperature"
          optional={`默认 ${defaultText(defaultTemperature)}`}
          hint="留空使用服务端默认。"
          error={numberErrors.temperature}
        >
          <Input
            id="ds-pg-temperature"
            inputMode="decimal"
            value={numbers.temperature.raw}
            placeholder="0.7"
            aria-invalid={numberErrors.temperature ? true : undefined}
            onChange={(event) =>
              setNumbers({
                ...numbers,
                temperature: { raw: event.target.value, error: null },
              })
            }
          />
        </Field>
        <Field
          label="top_p"
          htmlFor="ds-pg-topp"
          optional={`默认 ${defaultText(defaultTopP)}`}
          hint="留空使用服务端默认。"
          error={numberErrors.topP}
        >
          <Input
            id="ds-pg-topp"
            inputMode="decimal"
            value={numbers.topP.raw}
            placeholder="0.9"
            aria-invalid={numberErrors.topP ? true : undefined}
            onChange={(event) =>
              setNumbers({ ...numbers, topP: { raw: event.target.value, error: null } })
            }
          />
        </Field>
        <Field
          label="max_tokens"
          htmlFor="ds-pg-maxtokens"
          optional={`默认 ${defaultText(defaultMaxTokens, true)}`}
          hint="留空使用服务端默认；必须是 1–8192 的整数。"
          error={numberErrors.maxTokens}
        >
          <Input
            id="ds-pg-maxtokens"
            inputMode="numeric"
            value={numbers.maxTokens.raw}
            placeholder="256"
            aria-invalid={numberErrors.maxTokens ? true : undefined}
            onChange={(event) =>
              setNumbers({
                ...numbers,
                maxTokens: { raw: event.target.value, error: null },
              })
            }
          />
        </Field>
        <Field
          label="系统提示"
          htmlFor="ds-pg-system"
          hint="只作为本次请求的 system 消息，不写入配置。"
        >
          <Textarea
            id="ds-pg-system"
            rows={3}
            value={systemPrompt}
            onChange={(event) => setSystemPrompt(event.target.value)}
            placeholder="可选"
          />
        </Field>
      </div>

      <div className="ds-row" style={{ marginTop: 8 }}>
        <Button variant="ghost" size="sm" icon="refresh" onClick={restoreDefaults}>
          恢复默认
        </Button>
        <span className="ds-tiny ds-muted">默认值来自模型线配置；留空则使用服务端默认。</span>
      </div>
    </>
  );

  return (
    <div ref={layoutRef}>
      <PageHeader
        eyebrow="服务"
        title="试跑"
        sub={
          <>
            请求经 Studio 同源代理转发到推理网关；密钥只存在于本页内存与 sessionStorage。
            <code className="ds-small" translate="no">
              {gatewayBase}
            </code>
          </>
        }
        actions={
          <Button variant="secondary" icon="refresh" onClick={linesState.refetch}>
            刷新模型线
          </Button>
        }
      />

      <AsyncPanel
        state={linesPanel}
        label="模型线"
        error={linesState.error}
        onRetry={linesState.refetch}
        staleAt={linesState.updatedAt}
        skeleton="rows"
      >
        {linesState.data && !linesState.data.reachable ? (
          <Banner tone="warn" title="推理网关当前不可达" live="status">
            <span className="ds-small">
              试跑请求会失败；启动网关后可重试。模型线信息来自项目配置。
            </span>
          </Banner>
        ) : null}

        <div className="ds-pg-layout">
          <div className="ds-stack" style={{ gap: 16 }}>
            <Card>
              <CardHead
                title="请求"
                actions={
                  <div className="ds-row">
                    {narrow ? (
                      <Button
                        variant="secondary"
                        size="sm"
                        icon="ops"
                        onClick={() => setParamsOpen(true)}
                      >
                        参数
                      </Button>
                    ) : null}
                    <SegmentedControl
                      label="试跑模式"
                      value={mode}
                      onChange={(value) => {
                        const next = value as Mode;
                        setMode(next);
                        set({ mode: next === 'chat' ? null : next });
                        setLocalError(null);
                        setRequestError(null);
                      }}
                      options={[
                        { id: 'chat', label: '对话' },
                        { id: 'single', label: '单轮' },
                      ]}
                    />
                  </div>
                }
              />

              {mode === 'single' ? (
                <div className="ds-stack" style={{ marginTop: 12 }}>
                  <Field label="输入" htmlFor="ds-pg-input">
                    <Textarea
                      id="ds-pg-input"
                      rows={5}
                      value={singleInput}
                      onChange={(event) => setSingleInput(event.target.value)}
                      placeholder="输入一条要推理的文本"
                    />
                  </Field>
                  <div className="ds-row">
                    <Button
                      variant="primary"
                      icon="play"
                      loading={loading}
                      disabled={singleInput.trim() === '' || hasNumberError}
                      disabledReason={hasNumberError ? '先修正参数错误' : '输入为空'}
                      onClick={() => void sendSingle()}
                    >
                      {loading ? '生成中…' : '发送'}
                    </Button>
                    {loading ? (
                      <Button variant="secondary" icon="stop" onClick={stop}>
                        停止
                      </Button>
                    ) : null}
                  </div>
                </div>
              ) : (
                <div className="ds-stack" style={{ marginTop: 12 }}>
                  <div
                    className="ds-stack"
                    aria-label="对话记录"
                    role="log"
                    aria-live="polite"
                    style={{ maxHeight: 420, overflowY: 'auto' }}
                  >
                    {turns.length === 0 ? (
                      <div className="ds-empty ds-small">
                        <Icon name="playground" size={18} />
                        <p>发送第一条消息，验证模型线的真实输出。</p>
                        <div className="ds-chips">
                          {SAMPLE_PROMPTS.map((prompt) => (
                            <Button
                              key={prompt}
                              variant="ghost"
                              size="sm"
                              onClick={() => setDraft(prompt)}
                            >
                              {prompt}
                            </Button>
                          ))}
                        </div>
                      </div>
                    ) : (
                      turns.map((turn, index) => (
                        <div
                          className="ds-bubble"
                          data-role={turn.role === 'user' ? 'user' : 'assistant'}
                          key={`${turn.role}-${index}`}
                        >
                          <div className="ds-tiny ds-muted">
                            {turn.role === 'user' ? '你' : selectedModel || '模型'}
                          </div>
                          {turn.content === '' ? (
                            <span className="ds-muted">（空回复）</span>
                          ) : (
                            turn.content
                          )}
                        </div>
                      ))
                    )}
                  </div>
                  <label className="sr-only" htmlFor="ds-pg-composer">
                    发送消息
                  </label>
                  <Textarea
                    id="ds-pg-composer"
                    rows={3}
                    value={draft}
                    onChange={(event) => setDraft(event.target.value)}
                    onKeyDown={onComposerKeyDown}
                    placeholder="Enter 发送，Shift+Enter 换行"
                    aria-describedby="ds-pg-composer-hint"
                  />
                  <span id="ds-pg-composer-hint" className="ds-fhint">
                    Enter 发送，Shift+Enter 换行；中文输入法组合期间不会发送。
                  </span>
                  <div className="ds-row">
                    <Button
                      variant="primary"
                      icon="play"
                      loading={loading}
                      disabled={draft.trim() === '' || hasNumberError || selectedModel === ''}
                      disabledReason={
                        selectedModel === ''
                          ? '没有可用的模型 id'
                          : hasNumberError
                            ? '先修正参数错误'
                            : '消息为空'
                      }
                      onClick={() => void sendChat()}
                    >
                      {loading ? '生成中…' : '发送'}
                    </Button>
                    {loading ? (
                      <Button variant="secondary" icon="stop" onClick={stop}>
                        停止
                      </Button>
                    ) : null}
                    <span className="ds-grow" />
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => setClearOpen(true)}
                      disabled={turns.length === 0 && draft === ''}
                      disabledReason="还没有对话"
                    >
                      新对话
                    </Button>
                  </div>
                </div>
              )}

              {localError ? <Banner tone="warn" title={localError} live="alert" /> : null}
              {requestFailure ? (
                <Banner tone="fail" title={copy?.title ?? '请求失败'} live="alert">
                  {authFailure ? (
                    <div className="ds-small">{authGuidance}</div>
                  ) : copy ? (
                    <div className="ds-small">{copy.hint}</div>
                  ) : requestFailure.hint ? (
                    <div className="ds-small">{requestFailure.hint}</div>
                  ) : null}
                  <div className="ds-small ds-muted">服务端消息：{requestFailure.message}</div>
                  {requestFailure.fieldPath ? (
                    <div className="ds-tiny">
                      字段：<code translate="no">{requestFailure.fieldPath}</code>
                    </div>
                  ) : null}
                  {requestFailure.requestId ? (
                    <div className="ds-tiny ds-muted">
                      request id：<code translate="no">{requestFailure.requestId}</code>
                    </div>
                  ) : null}
                  {authFailure ? (
                    <Button
                      variant="secondary"
                      size="sm"
                      style={{ marginTop: 8 }}
                      onClick={() => keyRef.current?.focus()}
                    >
                      填写密钥
                    </Button>
                  ) : null}
                </Banner>
              ) : null}
              {stopped ? (
                <Banner tone="info" title="请求已停止" live="status">
                  <span className="ds-small">已中止本次请求，未写入对话。</span>
                </Banner>
              ) : null}
            </Card>

            {mode === 'single' && singleOutput !== null ? (
              <Card>
                <CardHead
                  title="输出"
                  sub={
                    resultStale && lastSuccessAt ? (
                      <span className="ds-warn-text">上次结果 · {lastSuccessAt}</span>
                    ) : undefined
                  }
                  actions={
                    <div className="ds-row">
                      <SegmentedControl
                        label="输出格式"
                        value={singleTab}
                        onChange={(value) => setSingleTab(value as 'formatted' | 'raw')}
                        options={[
                          { id: 'formatted', label: 'Formatted' },
                          { id: 'raw', label: 'Raw' },
                        ]}
                      />
                      <CopyButton
                        value={singleTab === 'raw' ? singleRaw : singleOutput}
                        label="复制输出"
                      />
                    </div>
                  }
                />
                <pre className="ds-codeblock" translate="no">
                  {singleTab === 'formatted' && singleOutput === ''
                    ? '（空输出）'
                    : singleTab === 'raw'
                      ? singleRaw
                      : singleOutput}
                </pre>
                <MetaTable meta={singleMeta} requestId={singleRequestId} />
              </Card>
            ) : null}
            {mode === 'chat' && chatMeta ? (
              <Card>
                <CardHead
                  title="最近一次响应"
                  sub={
                    resultStale && lastSuccessAt ? (
                      <span className="ds-warn-text">上次结果 · {lastSuccessAt}</span>
                    ) : undefined
                  }
                />
                <MetaTable meta={chatMeta} requestId={chatRequestId} />
              </Card>
            ) : null}
          </div>

          <div className="ds-stack" style={{ gap: 16 }}>
            {!narrow ? (
              <Card className="ds-pg-params">
                <CardHead title="参数" sub="来自模型线配置" />
                {paramsForm}
              </Card>
            ) : null}
            <Card>
              <CardHead title="推理密钥" sub="只用于网关请求" />
              <Field
                label="Bearer 密钥"
                htmlFor="ds-pg-key"
                hint="仅保存在本页内存与 sessionStorage，刷新标签页后仍在，关闭标签页即清除。"
                error={keyError}
              >
                <div className="ds-row">
                  <Input
                    id="ds-pg-key"
                    ref={keyRef}
                    type={showKey ? 'text' : 'password'}
                    autoComplete="off"
                    spellCheck={false}
                    value={key}
                    aria-invalid={keyError ? true : undefined}
                    aria-describedby={keyError ? 'ds-pg-key-error' : 'ds-pg-key-hint'}
                    onChange={(event) => {
                      const next = event.target.value;
                      setKey(next);
                      setKeyError(null);
                      // Persist on every edit so a reload keeps the key; an
                      // empty field clears the stored copy.
                      const trimmed = next.trim();
                      if (trimmed === '') clearKey();
                      else writeKey(trimmed);
                    }}
                    placeholder="粘贴 inference 范围的密钥"
                  />
                  <IconButton
                    label={showKey ? '隐藏密钥' : '显示密钥'}
                    icon={showKey ? 'eyeOff' : 'eye'}
                    aria-pressed={showKey}
                    onClick={() => setShowKey((value) => !value)}
                  />
                </div>
              </Field>
              <div className="ds-row" style={{ marginTop: 8 }}>
                <Button variant="ghost" size="sm" icon="key" onClick={persistKey}>
                  保存到本次会话
                </Button>
                <Button variant="ghost" size="sm" onClick={clearStoredKey}>
                  清除
                </Button>
              </div>
              <p className="ds-tiny ds-muted" style={{ marginTop: 8 }}>
                管理员密钥不会出现在浏览器中；切换模型请在模型页操作。
              </p>
            </Card>

            <Card>
              <CardHead title="模型线状态" />
              {lines.length === 0 ? (
                <p className="ds-small ds-muted">配置中没有模型线。</p>
              ) : (
                <div className="ds-stack" style={{ gap: 8 }}>
                  {lines.map((line) => (
                    <div
                      className="ds-row"
                      key={line.name}
                      style={{ justifyContent: 'space-between' }}
                    >
                      <span className="ds-row">
                        <StatusDot
                          tone={gatewayTone(line.status)}
                          label={gatewayLabel(line.status)}
                          raw={line.status}
                          size="sm"
                        />
                        <span>{line.name}</span>
                      </span>
                      <code className="ds-tiny" translate="no">
                        {line.model_name ?? line.model ?? NOT_RECORDED}
                      </code>
                    </div>
                  ))}
                </div>
              )}
              <div className="ds-row" style={{ marginTop: 10 }}>
                <Link className="ds-btn" data-variant="ghost" data-size="sm" to="/models">
                  管理模型
                </Link>
                <Link className="ds-btn" data-variant="ghost" data-size="sm" to="/ops">
                  服务日志
                </Link>
              </div>
            </Card>

            {selectedLine ? (
              <Card>
                <CardHead title="当前选择" />
                <dl className="ds-kv">
                  <dt className="ds-k">模型线</dt>
                  <dd className="ds-v">{selectedLine.name}</dd>
                  <dt className="ds-k">模式</dt>
                  <dd className="ds-v">
                    <Badge tone="neutral" mono>
                      {selectedLine.mode}
                    </Badge>
                  </dd>
                  <dt className="ds-k">服务模型</dt>
                  <dd className="ds-v">
                    <code translate="no">{selectedModel || NOT_RECORDED}</code>
                  </dd>
                  <dt className="ds-k">sha</dt>
                  <dd className="ds-v">
                    <code translate="no">
                      {selectedLine.sha ? shortSha(selectedLine.sha, 20) : NOT_RECORDED}
                    </code>
                  </dd>
                </dl>
              </Card>
            ) : null}
          </div>
        </div>
      </AsyncPanel>

      <ConfirmDialog
        open={lineSwitchTarget !== null}
        title="切换模型线"
        description="切换后，请求参数会回填为新模型线的默认值。"
        confirmLabel="切换"
        cancelLabel="保留当前线"
        onCancel={() => setLineSwitchTarget(null)}
        onConfirm={() => {
          if (lineSwitchTarget !== null) switchLine(lineSwitchTarget);
        }}
      >
        <p className="ds-small">
          当前：<code translate="no">{selectedLine?.name ?? EMPTY_VALUE}</code> → 目标：
          <code translate="no">{lineSwitchTarget ?? EMPTY_VALUE}</code>
        </p>
      </ConfirmDialog>

      <ConfirmDialog
        open={clearOpen}
        title="开始新对话"
        description="当前对话记录会从页面移除；已发送的请求不会撤回。"
        confirmLabel="开始新对话"
        onCancel={() => setClearOpen(false)}
        onConfirm={() => {
          resetConversation();
          setClearOpen(false);
        }}
      />

      <Drawer
        open={narrow && paramsOpen}
        title="参数"
        description="请求参数；修改后下次发送生效。"
        busy={loading}
        onClose={() => setParamsOpen(false)}
        footer={
          <div className="ds-row" style={{ justifyContent: 'flex-end' }}>
            <Button variant="secondary" onClick={() => setParamsOpen(false)} disabled={loading}>
              完成
            </Button>
          </div>
        }
      >
        {paramsForm}
      </Drawer>
    </div>
  );
}

function MetaTable({ meta, requestId }: { meta: GatewayMeta | null; requestId?: string | null }) {
  const rows = metaRows(meta ?? undefined, requestId);
  if (rows.length === 0) return null;
  return (
    <dl className="ds-kv" style={{ marginTop: 10 }}>
      {rows.map(([label, value]) => (
        <div key={label} style={{ display: 'contents' }}>
          <dt className="ds-k">{label}</dt>
          <dd className="ds-v">
            <code translate="no">{value}</code>
          </dd>
        </div>
      ))}
    </dl>
  );
}
