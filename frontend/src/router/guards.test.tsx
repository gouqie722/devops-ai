import { screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it } from 'vitest';
import { useAuthStore } from '../stores/auth';
import {
  adminUser,
  callsTo,
  developerUser,
  emptyResponse,
  errorResponse,
  jsonResponse,
  mockFetch,
  renderWithProviders,
  setCurrentUser,
  setupUser,
} from '../test/utils';
import { AppRoutes } from './AppRoutes';

const healthOk = { status: 'ok', components: { database: 'ok', redis: 'ok' }, version: '0.1.0' };

describe('路由守卫与主布局', () => {
  beforeEach(() => {
    setCurrentUser(null);
  });

  it('启动时 /auth/me 返回 401 则跳转登录页', async () => {
    const fetchMock = mockFetch({
      'GET /api/v1/auth/me': () => errorResponse(401, 'AUTH_REQUIRED', '请先登录'),
    });
    renderWithProviders(<AppRoutes />, { route: '/' });

    expect(await screen.findByRole('button', { name: '登录' })).toBeInTheDocument();
    expect(callsTo(fetchMock, 'GET', '/api/v1/auth/me')).toHaveLength(1);
    expect(useAuthStore.getState().status).toBe('anonymous');
  });

  it('管理员看到系统设置导航，并显示用户名与角色', async () => {
    mockFetch({
      'GET /api/v1/auth/me': () => jsonResponse(adminUser),
      'GET /api/v1/health': () => jsonResponse(healthOk),
    });
    renderWithProviders(<AppRoutes />, { route: '/' });

    const menu = await screen.findByRole('menu');
    expect(within(menu).getByText('工作台')).toBeInTheDocument();
    expect(within(menu).getByText('项目')).toBeInTheDocument();
    expect(within(menu).getByText('服务器管理')).toBeInTheDocument();
    expect(within(menu).getByText('系统设置')).toBeInTheDocument();
    expect(screen.getByTestId('current-username')).toHaveTextContent('admin');
    expect(screen.getByText('管理员')).toBeInTheDocument();
  });

  it('非管理员看不到系统设置导航', async () => {
    mockFetch({
      'GET /api/v1/auth/me': () => jsonResponse(developerUser),
      'GET /api/v1/health': () => jsonResponse(healthOk),
    });
    renderWithProviders(<AppRoutes />, { route: '/' });

    const menu = await screen.findByRole('menu');
    expect(within(menu).getByText('工作台')).toBeInTheDocument();
    expect(within(menu).queryByText('系统设置')).not.toBeInTheDocument();
    expect(within(menu).queryByText('服务器管理')).not.toBeInTheDocument();
    expect(screen.getByText('开发人员')).toBeInTheDocument();
  });

  it('非管理员访问 /settings 显示 403，且不请求设置接口', async () => {
    const fetchMock = mockFetch({
      'GET /api/v1/auth/me': () => jsonResponse(developerUser),
    });
    renderWithProviders(<AppRoutes />, { route: '/settings' });

    expect(await screen.findByText('此页面仅管理员可以访问。')).toBeVisible();
    expect(callsTo(fetchMock, 'GET', '/api/v1/settings/gitlab')).toHaveLength(0);
    expect(callsTo(fetchMock, 'GET', '/api/v1/users')).toHaveLength(0);
  });

  it('会话过期（接口返回 401）时跳转登录页', async () => {
    setCurrentUser(adminUser);
    mockFetch({
      'GET /api/v1/settings/gitlab': () => errorResponse(401, 'AUTH_REQUIRED', '请先登录'),
    });
    renderWithProviders(<AppRoutes />, { route: '/settings' });

    expect(await screen.findByRole('button', { name: '登录' }, { timeout: 5000 })).toBeInTheDocument();
    expect(useAuthStore.getState().user).toBeNull();
  });

  it('开发人员可以查看项目列表，不能导入项目', async () => {
    setCurrentUser(developerUser);
    mockFetch({
      'GET /api/v1/projects': () => jsonResponse({
        items: [{
          id: 'project-id', name: 'Webapp', repository_url: 'https://gitlab.example.com/team/webapp.git',
          readiness_status: 'PENDING',
        }],
        total: 1, page: 1, page_size: 20,
      }),
    });
    renderWithProviders(<AppRoutes />, { route: '/projects' });

    expect(await screen.findByRole('link', { name: 'Webapp' })).toHaveAttribute('href', '/projects/project-id');
    expect(screen.queryByRole('button', { name: '导入项目' })).not.toBeInTheDocument();
  });

  it('退出登录后清除用户并回到登录页', async () => {
    setCurrentUser(adminUser);
    document.cookie = 'devops_csrf=csrf-logout; path=/';
    const fetchMock = mockFetch({
      'GET /api/v1/health': () => jsonResponse(healthOk),
      'POST /api/v1/auth/logout': () => emptyResponse(204),
    });
    renderWithProviders(<AppRoutes />, { route: '/' });

    const user = setupUser();
    await user.click(await screen.findByRole('button', { name: /退出登录/ }));

    expect(await screen.findByRole('button', { name: '登录' })).toBeInTheDocument();
    expect(useAuthStore.getState().status).toBe('anonymous');
    const [logoutInit] = callsTo(fetchMock, 'POST', '/api/v1/auth/logout');
    expect((logoutInit.headers as Record<string, string>)['X-CSRF-Token']).toBe('csrf-logout');
  });
});
