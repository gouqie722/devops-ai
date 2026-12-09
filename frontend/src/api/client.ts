import { useAuthStore } from '../stores/auth';
import type { ApiErrorBody } from '../types/api';

// 所有请求走同源相对路径，开发时由 Vite 代理、部署时由 Nginx 反代到后端。
export const API_BASE = '/api/v1';

const CSRF_COOKIE = 'devops_csrf';
const CSRF_HEADER = 'X-CSRF-Token';
const UNSAFE_METHODS = new Set(['POST', 'PUT', 'PATCH', 'DELETE']);

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly traceId: string | null;
  readonly details: ApiErrorBody['details'];

  constructor(
    status: number,
    code: string,
    message: string,
    traceId: string | null = null,
    details?: ApiErrorBody['details'],
  ) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.traceId = traceId;
    this.details = details;
  }
}

export function readCookie(name: string): string | null {
  if (typeof document === 'undefined' || !document.cookie) {
    return null;
  }
  for (const part of document.cookie.split(';')) {
    const index = part.indexOf('=');
    if (index < 0) continue;
    if (part.slice(0, index).trim() === name) {
      return decodeURIComponent(part.slice(index + 1).trim());
    }
  }
  return null;
}

export type HttpMethod = 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';

export interface RequestOptions {
  method?: HttpMethod;
  body?: unknown;
  query?: Record<string, string | number | undefined>;
  /** 额外视为成功并按 JSON 返回的状态码，例如健康检查的 503。 */
  acceptStatuses?: number[];
  signal?: AbortSignal;
}

function buildUrl(path: string, query?: RequestOptions['query']): string {
  let url = `${API_BASE}${path}`;
  if (query) {
    const params = new URLSearchParams();
    for (const [key, value] of Object.entries(query)) {
      if (value !== undefined) params.set(key, String(value));
    }
    const qs = params.toString();
    if (qs) url += `?${qs}`;
  }
  return url;
}

function isErrorBody(value: unknown): value is ApiErrorBody {
  return (
    typeof value === 'object' &&
    value !== null &&
    typeof (value as ApiErrorBody).code === 'string' &&
    typeof (value as ApiErrorBody).message === 'string'
  );
}

async function readJson(response: Response): Promise<unknown> {
  const text = await response.text();
  if (!text) return undefined;
  try {
    return JSON.parse(text) as unknown;
  } catch {
    return undefined;
  }
}

export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const method = options.method ?? 'GET';
  const headers: Record<string, string> = { Accept: 'application/json' };
  let body: string | undefined;

  if (options.body !== undefined) {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(options.body);
  }
  if (UNSAFE_METHODS.has(method)) {
    const csrf = readCookie(CSRF_COOKIE);
    if (csrf) headers[CSRF_HEADER] = csrf;
  }

  let response: Response;
  try {
    response = await fetch(buildUrl(path, options.query), {
      method,
      headers,
      body,
      credentials: 'same-origin',
      signal: options.signal,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error;
    throw new ApiError(0, 'NETWORK_ERROR', '网络连接失败，请检查网络后重试');
  }

  const accepted = response.ok || (options.acceptStatuses ?? []).includes(response.status);
  if (accepted) {
    if (response.status === 204) return undefined as T;
    return (await readJson(response)) as T;
  }

  const payload = await readJson(response);
  const headerTraceId = response.headers.get('X-Trace-Id');
  const error = isErrorBody(payload)
    ? new ApiError(
        response.status,
        payload.code,
        payload.message,
        payload.trace_id ?? headerTraceId,
        payload.details,
      )
    : new ApiError(
        response.status,
        'HTTP_ERROR',
        `请求失败（HTTP ${response.status}）`,
        headerTraceId,
      );

  if (error.status === 401 && error.code === 'AUTH_REQUIRED') {
    // 会话失效：清除当前用户，路由守卫会据此跳转到登录页。
    useAuthStore.getState().clearUser();
  }
  throw error;
}

/** 把错误转换为面向用户的中文提示，422 时附带字段校验信息。 */
export function errorMessage(error: unknown, fallback = '操作失败，请稍后重试'): string {
  if (error instanceof ApiError) {
    const detail = error.details?.map((item) => item.msg).filter(Boolean).join('；');
    return detail ? `${error.message}：${detail}` : error.message;
  }
  return fallback;
}
