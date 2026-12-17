/**
 * Typed HTTP client for the Studio API.
 *
 * Every failure surfaces as an `ApiError` carrying the documented envelope
 * `{error: {code, message, hint, field_path, did_you_mean}}`. Requests can be
 * cancelled with an `AbortSignal` and are bounded by a timeout so a dead
 * server never leaves a spinner running forever.
 */

export interface ApiErrorBody {
  code: string;
  message: string;
  hint?: string;
  field_path?: string;
  did_you_mean?: string;
}

/** Previous pointer restored after a failed gateway switch. */
export interface RollbackInfo {
  model?: string | null;
  sha?: string | null;
  ckpt_path?: string | null;
}

export interface ApiFailure extends ApiErrorBody {
  status: number;
  /** Extra top-level keys the server sent next to `error` (e.g. `data`). */
  data?: unknown;
  errors?: unknown;
  /** True when the server restored the previous model after a failed switch. */
  rolledBack?: boolean;
  /** The pointer the server restored; only present with `rolledBack`. */
  previous?: RollbackInfo | null;
  /** Request identifier from `X-Request-Id`, when present. */
  requestId?: string | null;
  /** True when the request never reached the server. */
  transport: boolean;
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly hint?: string;
  readonly fieldPath?: string;
  readonly didYouMean?: string;
  readonly data?: unknown;
  readonly errors?: unknown;
  /** True when the server restored the previous model after a failed switch. */
  readonly rolledBack: boolean;
  /** The pointer restored by the rollback, when the server reported one. */
  readonly previous: RollbackInfo | null;
  readonly requestId?: string | null;
  readonly transport: boolean;

  constructor(failure: ApiFailure) {
    super(failure.message);
    this.name = 'ApiError';
    this.status = failure.status;
    this.code = failure.code;
    this.hint = failure.hint;
    this.fieldPath = failure.field_path;
    this.didYouMean = failure.did_you_mean;
    this.data = failure.data;
    this.errors = failure.errors;
    this.rolledBack = failure.rolledBack ?? false;
    this.previous = failure.previous ?? null;
    this.requestId = failure.requestId;
    this.transport = failure.transport;
  }

  /** HTTP 409 `run_in_progress` carries the active run id. */
  get conflictRunId(): string | null {
    if (this.status !== 409 || this.code !== 'run_in_progress') return null;
    const data = this.data;
    if (typeof data === 'object' && data !== null && 'run_id' in data) {
      const value = (data as { run_id?: unknown }).run_id;
      if (typeof value === 'string') return value;
    }
    return null;
  }

  /** HTTP 409 `config_changed` carries the sha now on disk. */
  get conflictSha(): string | null {
    if (this.status !== 409 || this.code !== 'config_changed') return null;
    const data = this.data;
    if (typeof data === 'object' && data !== null && 'sha' in data) {
      const value = (data as { sha?: unknown }).sha;
      if (typeof value === 'string') return value;
    }
    return null;
  }
}

export interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';
  body?: unknown;
  signal?: AbortSignal;
  timeoutMs?: number;
  headers?: Record<string, string>;
  /** Bearer token; kept in memory only by callers. */
  token?: string | null;
}

export interface ApiClientOptions {
  /** Base URL of the Studio API, e.g. `http://127.0.0.1:8427`. */
  baseUrl?: string;
  /** Default timeout for a request. */
  timeoutMs?: number;
  /** Default bearer token; used when a request does not pass one. */
  token?: string | null;
  /** Injected for tests. */
  fetchImpl?: typeof fetch;
}

export const DEFAULT_TIMEOUT_MS = 30_000;

function trimSlash(value: string): string {
  return value.replace(/\/+$/, '');
}

export interface DetailedResponse<T> {
  data: T;
  /** `X-Request-Id` the server echoed for this response, when present. */
  requestId: string | null;
}

export class ApiClient {
  readonly baseUrl: string;
  private readonly timeoutMs: number;
  private readonly token: string | null;
  private readonly fetchImpl: typeof fetch;

  constructor(options: ApiClientOptions = {}) {
    this.baseUrl = trimSlash(options.baseUrl ?? '');
    this.timeoutMs = options.timeoutMs ?? DEFAULT_TIMEOUT_MS;
    this.token = options.token ?? null;
    this.fetchImpl = options.fetchImpl ?? globalThis.fetch.bind(globalThis);
  }

  /** Absolute URL for an API path; also used for links the user can copy. */
  url(path: string): string {
    if (/^https?:\/\//.test(path)) return path;
    const suffix = path.startsWith('/') ? path : `/${path}`;
    return `${this.baseUrl}${suffix}`;
  }

  /** Like `request`, but also returns the `X-Request-Id` header. */
  async requestDetailed<T>(
    path: string,
    options: RequestOptions = {},
  ): Promise<DetailedResponse<T>> {
    const controller = new AbortController();
    const timeout = options.timeoutMs ?? this.timeoutMs;
    let timedOut = false;
    const timer = setTimeout(() => {
      timedOut = true;
      controller.abort();
    }, timeout);
    const onAbort = () => controller.abort();
    if (options.signal) {
      if (options.signal.aborted) controller.abort();
      else options.signal.addEventListener('abort', onAbort, { once: true });
    }
    const headers: Record<string, string> = { Accept: 'application/json' };
    if (options.body !== undefined) headers['Content-Type'] = 'application/json';
    const bearer = options.token ?? this.token;
    if (bearer) headers.Authorization = `Bearer ${bearer}`;
    Object.assign(headers, options.headers ?? {});

    try {
      const response = await this.fetchImpl(this.url(path), {
        method: options.method ?? 'GET',
        headers,
        body: options.body === undefined ? undefined : JSON.stringify(options.body),
        signal: controller.signal,
      });
      const requestId = response.headers.get('X-Request-Id');
      const text = await response.text();
      let payload: unknown = null;
      if (text !== '') {
        try {
          payload = JSON.parse(text);
        } catch {
          payload = text;
        }
      }
      if (!response.ok) {
        throw new ApiError(toFailure(response.status, payload, requestId, false));
      }
      return { data: payload as T, requestId };
    } catch (error) {
      if (error instanceof ApiError) throw error;
      if (options.signal?.aborted) {
        throw new ApiError({
          status: 0,
          code: 'aborted',
          message: '请求已取消。',
          transport: true,
        });
      }
      if (timedOut) {
        throw new ApiError({
          status: 0,
          code: 'timeout',
          message: `请求超时（超过 ${Math.round(timeout / 1000)} 秒）。`,
          hint: '确认 Studio 服务仍在运行，然后重试。',
          transport: true,
        });
      }
      const message = error instanceof Error ? error.message : String(error);
      throw new ApiError({
        status: 0,
        code: 'network_error',
        message: `无法连接 Studio 服务（${message}）。`,
        hint: '确认服务已启动，并检查浏览器控制台中的网络错误。',
        transport: true,
      });
    } finally {
      clearTimeout(timer);
      options.signal?.removeEventListener('abort', onAbort);
    }
  }

  async request<T>(path: string, options: RequestOptions = {}): Promise<T> {
    const { data } = await this.requestDetailed<T>(path, options);
    return data;
  }

  get<T>(path: string, options: Omit<RequestOptions, 'method' | 'body'> = {}): Promise<T> {
    return this.request<T>(path, { ...options, method: 'GET' });
  }

  post<T>(path: string, body?: unknown, options: Omit<RequestOptions, 'method'> = {}) {
    return this.request<T>(path, { ...options, method: 'POST', body });
  }

  put<T>(path: string, body?: unknown, options: Omit<RequestOptions, 'method'> = {}) {
    return this.request<T>(path, { ...options, method: 'PUT', body });
  }
}

function toRollbackInfo(value: unknown): RollbackInfo | null {
  if (typeof value !== 'object' || value === null) return null;
  const record = value as Record<string, unknown>;
  const info: RollbackInfo = {};
  if (typeof record.model === 'string') info.model = record.model;
  if (typeof record.sha === 'string') info.sha = record.sha;
  if (typeof record.ckpt_path === 'string') info.ckpt_path = record.ckpt_path;
  return Object.keys(info).length > 0 ? info : null;
}

function toFailure(
  status: number,
  payload: unknown,
  requestId: string | null,
  transport: boolean,
): ApiFailure {
  const base: ApiFailure = {
    status,
    code: status === 401 ? 'unauthorized' : `http_${status}`,
    message: `请求失败（HTTP ${status}）。`,
    requestId,
    transport,
  };
  if (typeof payload !== 'object' || payload === null) return base;
  const record = payload as Record<string, unknown>;
  const error = record.error;
  if (typeof error === 'object' && error !== null) {
    const body = error as Record<string, unknown>;
    const code = typeof body.code === 'string' ? body.code : base.code;
    const message = typeof body.message === 'string' ? body.message : base.message;
    const failure: ApiFailure = { ...base, code, message };
    if (typeof body.hint === 'string') failure.hint = body.hint;
    if (typeof body.field_path === 'string') failure.field_path = body.field_path;
    if (typeof body.did_you_mean === 'string') failure.did_you_mean = body.did_you_mean;
    for (const key of Object.keys(record)) {
      if (key === 'error') continue;
      if (key === 'data') failure.data = record.data;
      else if (key === 'errors') failure.errors = record.errors;
      else if (key === 'rolled_back' && record.rolled_back === true) {
        failure.rolledBack = true;
      } else if (key === 'previous') {
        failure.previous = toRollbackInfo(record.previous);
      } else if (key === 'request_id' && typeof record.request_id === 'string') {
        failure.requestId = record.request_id;
      }
    }
    return failure;
  }
  return base;
}

/** Build the equivalent CLI hint shown inside error panels. */
export function cliFor(code: string): string | null {
  switch (code) {
    case 'network_error':
      return 'distill-studio status --json';
    case 'timeout':
      return 'distill-studio status --json';
    default:
      return null;
  }
}
