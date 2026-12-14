import { beforeEach, describe, expect, it } from 'vitest';
import { useAuthStore } from '../stores/auth';
import {
  adminUser,
  callsTo,
  emptyResponse,
  errorResponse,
  jsonResponse,
  mockFetch,
} from '../test/utils';
import { ApiError, errorMessage, request } from './client';

function headersOf(init: RequestInit): Record<string, string> {
  return (init.headers ?? {}) as Record<string, string>;
}

describe('API 客户端', () => {
  beforeEach(() => {
    useAuthStore.setState({ user: adminUser, status: 'authenticated' });
  });

  it('写请求自动携带 X-CSRF-Token，读请求不携带，并使用同源凭据', async () => {
    document.cookie = 'devops_csrf=csrf-value-123; path=/';
    const fetchMock = mockFetch({
      'GET /api/v1/auth/me': () => jsonResponse(adminUser),
      'PUT /api/v1/users/u1': () => jsonResponse(adminUser),
      'DELETE /api/v1/settings/gitlab': () => emptyResponse(),
    });

    await request('/auth/me');
    await request('/users/u1', { method: 'PUT', body: { role: 'VIEWER' } });
    await request('/settings/gitlab', { method: 'DELETE' });

    const [getInit] = callsTo(fetchMock, 'GET', '/api/v1/auth/me');
    expect(getInit.credentials).toBe('same-origin');
    expect(headersOf(getInit)['X-CSRF-Token']).toBeUndefined();

    const [putInit] = callsTo(fetchMock, 'PUT', '/api/v1/users/u1');
    expect(putInit.credentials).toBe('same-origin');
    expect(headersOf(putInit)['X-CSRF-Token']).toBe('csrf-value-123');
    expect(headersOf(putInit)['Content-Type']).toBe('application/json');
    expect(putInit.body).toBe(JSON.stringify({ role: 'VIEWER' }));

    const [deleteInit] = callsTo(fetchMock, 'DELETE', '/api/v1/settings/gitlab');
    expect(headersOf(deleteInit)['X-CSRF-Token']).toBe('csrf-value-123');
  });

  it('把统一错误体解析为 ApiError', async () => {
    mockFetch({
      'POST /api/v1/users': () => errorResponse(409, 'USERNAME_EXISTS', '用户名已存在'),
    });

    const error = await request('/users', { method: 'POST', body: {} }).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    const apiError = error as ApiError;
    expect(apiError.status).toBe(409);
    expect(apiError.code).toBe('USERNAME_EXISTS');
    expect(apiError.message).toBe('用户名已存在');
    expect(apiError.traceId).toBe('trace-err');
    // 未登录以外的错误不影响当前用户状态。
    expect(useAuthStore.getState().status).toBe('authenticated');
  });

  it('422 错误提示附带字段校验信息', async () => {
    mockFetch({
      'POST /api/v1/users': () =>
        jsonResponse(
          {
            code: 'VALIDATION_ERROR',
            message: '参数校验失败',
            trace_id: 't',
            details: [{ loc: ['body', 'username'], msg: '长度不足' }],
          },
          422,
        ),
    });
    const error = await request('/users', { method: 'POST', body: {} }).catch((e: unknown) => e);
    expect(errorMessage(error)).toBe('参数校验失败：长度不足');
  });

  it('非标准错误体也会生成 ApiError', async () => {
    mockFetch({
      'GET /api/v1/auth/me': () => new Response('<html>bad gateway</html>', { status: 502 }),
    });
    const error = (await request('/auth/me').catch((e: unknown) => e)) as ApiError;
    expect(error).toBeInstanceOf(ApiError);
    expect(error.status).toBe(502);
    expect(error.code).toBe('HTTP_ERROR');
  });

  it('401 AUTH_REQUIRED 时清除当前用户', async () => {
    mockFetch({
      'GET /api/v1/users': () => errorResponse(401, 'AUTH_REQUIRED', '请先登录'),
    });

    await expect(request('/users')).rejects.toMatchObject({ status: 401, code: 'AUTH_REQUIRED' });
    expect(useAuthStore.getState().user).toBeNull();
    expect(useAuthStore.getState().status).toBe('anonymous');
  });

  it('401 INVALID_CREDENTIALS 不清除用户状态', async () => {
    mockFetch({
      'POST /api/v1/auth/login': () =>
        errorResponse(401, 'INVALID_CREDENTIALS', '用户名或密码错误'),
    });
    await expect(request('/auth/login', { method: 'POST', body: {} })).rejects.toMatchObject({
      code: 'INVALID_CREDENTIALS',
    });
    expect(useAuthStore.getState().status).toBe('authenticated');
  });

  it('204 响应返回 undefined', async () => {
    mockFetch({ 'POST /api/v1/auth/logout': () => emptyResponse(204) });
    await expect(request('/auth/logout', { method: 'POST' })).resolves.toBeUndefined();
  });

  it('acceptStatuses 中的状态码按正常 JSON 返回', async () => {
    const body = {
      status: 'degraded',
      components: { database: 'error', redis: 'ok' },
      version: '0.1.0',
    };
    mockFetch({ 'GET /api/v1/health': () => jsonResponse(body, 503) });
    await expect(request('/health', { acceptStatuses: [503] })).resolves.toEqual(body);
  });

  it('网络异常转换为 NETWORK_ERROR', async () => {
    mockFetch({
      'GET /api/v1/auth/me': () => {
        throw new TypeError('Failed to fetch');
      },
    });
    await expect(request('/auth/me')).rejects.toMatchObject({ status: 0, code: 'NETWORK_ERROR' });
  });
});
