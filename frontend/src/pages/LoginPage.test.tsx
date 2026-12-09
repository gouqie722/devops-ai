import { screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it } from 'vitest';
import { AppRoutes } from '../router/AppRoutes';
import { useAuthStore } from '../stores/auth';
import {
  adminUser,
  callsTo,
  errorResponse,
  jsonResponse,
  mockFetch,
  renderWithProviders,
  setCurrentUser,
  setupUser,
} from '../test/utils';

const healthOk = { status: 'ok', components: { database: 'ok', redis: 'ok' }, version: '0.1.0' };
const gitlabSettings = {
  base_url: 'https://gitlab.example.com',
  configured: false,
  token_hint: null,
  last_test_at: null,
  last_test_result: null,
  updated_by: null,
  updated_at: null,
};

async function fillAndSubmit(username: string, password: string) {
  const user = setupUser();
  await user.type(await screen.findByLabelText('用户名'), username);
  await user.type(screen.getByLabelText('密码'), password);
  await user.click(screen.getByRole('button', { name: '登录' }));
}

describe('登录页', () => {
  beforeEach(() => {
    setCurrentUser(null);
  });

  it('登录成功后跳转到工作台', async () => {
    const fetchMock = mockFetch({
      'POST /api/v1/auth/login': () => jsonResponse({ user: adminUser }),
      'GET /api/v1/health': () => jsonResponse(healthOk),
    });
    renderWithProviders(<AppRoutes />, { route: '/login' });

    await fillAndSubmit(' admin ', 'correct-password');

    expect(await screen.findByText('欢迎，admin')).toBeInTheDocument();
    const [loginInit] = callsTo(fetchMock, 'POST', '/api/v1/auth/login');
    expect(JSON.parse(String(loginInit.body))).toEqual({
      username: 'admin',
      password: 'correct-password',
    });
    expect(useAuthStore.getState().user).toEqual(adminUser);
    // 前端不在浏览器存储中保存会话信息。
    expect(window.localStorage.length).toBe(0);
  });

  it('未登录访问受保护页面，登录后回到原目标页', async () => {
    mockFetch({
      'GET /api/v1/auth/me': () => errorResponse(401, 'AUTH_REQUIRED', '请先登录'),
      'POST /api/v1/auth/login': () => jsonResponse({ user: adminUser }),
      'GET /api/v1/settings/gitlab': () => jsonResponse(gitlabSettings),
    });
    renderWithProviders(<AppRoutes />, { route: '/settings' });

    await fillAndSubmit('admin', 'correct-password');

    expect(await screen.findByText('系统设置', { selector: '.ant-card-head-title' })).toBeVisible();
    expect(await screen.findByText('https://gitlab.example.com')).toBeInTheDocument();
  });

  it('用户名或密码错误时显示提示', async () => {
    mockFetch({
      'POST /api/v1/auth/login': () =>
        errorResponse(401, 'INVALID_CREDENTIALS', 'invalid credentials'),
    });
    renderWithProviders(<AppRoutes />, { route: '/login' });

    await fillAndSubmit('admin', 'wrong-password');

    expect(await screen.findByText('用户名或密码错误')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '登录' })).toBeInTheDocument();
    await waitFor(() => expect(useAuthStore.getState().user).toBeNull());
  });

  it('未填写用户名和密码时不发起请求', async () => {
    const fetchMock = mockFetch({});
    renderWithProviders(<AppRoutes />, { route: '/login' });
    const user = setupUser();
    await user.click(await screen.findByRole('button', { name: '登录' }));

    expect(await screen.findByText('请输入用户名')).toBeInTheDocument();
    expect(await screen.findByText('请输入密码')).toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
