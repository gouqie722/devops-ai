import { QueryClient } from '@tanstack/react-query';
import { render } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { ReactElement } from 'react';
import { MemoryRouter } from 'react-router';
import { vi, type Mock } from 'vitest';
import { AppProviders } from '../AppProviders';
import { useAuthStore } from '../stores/auth';
import type { User } from '../types/api';

export const adminUser: User = {
  id: '00000000-0000-0000-0000-000000000001',
  username: 'admin',
  role: 'ADMIN',
  enabled: true,
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
};

export const developerUser: User = {
  id: '00000000-0000-0000-0000-000000000002',
  username: 'alice',
  role: 'DEVELOPER',
  enabled: true,
  created_at: '2026-01-02T00:00:00Z',
  updated_at: '2026-01-02T00:00:00Z',
};

export function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json', 'X-Trace-Id': 'trace-test' },
  });
}

export function emptyResponse(status = 204): Response {
  return new Response(null, { status });
}

export function errorResponse(status: number, code: string, message: string): Response {
  return jsonResponse({ code, message, trace_id: 'trace-err' }, status);
}

type Handler = (init: RequestInit, url: URL) => Response | Promise<Response>;

/** 按 "METHOD /path" 匹配的 fetch 替身；未匹配的请求返回 404 并记录。 */
export function mockFetch(routes: Record<string, Handler>): Mock {
  const fn = vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
    const url = new URL(String(input), 'http://localhost');
    const method = (init.method ?? 'GET').toUpperCase();
    const handler = routes[`${method} ${url.pathname}`];
    if (!handler) {
      return errorResponse(404, 'NOT_FOUND', `未模拟的请求 ${method} ${url.pathname}`);
    }
    return handler(init, url);
  });
  vi.stubGlobal('fetch', fn);
  return fn;
}

/** 取出指定请求的调用参数。 */
export function callsTo(fetchMock: Mock, method: string, path: string): RequestInit[] {
  return fetchMock.mock.calls
    .filter(([input, init]) => {
      const url = new URL(String(input), 'http://localhost');
      return (
        url.pathname === path && ((init as RequestInit | undefined)?.method ?? 'GET') === method
      );
    })
    .map(([, init]) => (init ?? {}) as RequestInit);
}

/** 不在按键之间等待，缩短包含大量输入的用例耗时。 */
export function setupUser() {
  return userEvent.setup({ delay: null });
}

export function createTestQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: Infinity }, mutations: { retry: false } },
  });
}

export function renderWithProviders(
  ui: ReactElement,
  { route = '/', client = createTestQueryClient() }: { route?: string; client?: QueryClient } = {},
) {
  const result = render(
    <AppProviders client={client}>
      <MemoryRouter initialEntries={[route]}>{ui}</MemoryRouter>
    </AppProviders>,
  );
  return { ...result, client };
}

export function setCurrentUser(user: User | null) {
  if (user) {
    useAuthStore.getState().setUser(user);
  } else {
    useAuthStore.setState({ user: null, status: 'unknown' });
  }
}
