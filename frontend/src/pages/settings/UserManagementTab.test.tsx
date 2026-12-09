import { screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it } from 'vitest';
import type { User } from '../../types/api';
import {
  adminUser,
  callsTo,
  developerUser,
  errorResponse,
  jsonResponse,
  mockFetch,
  renderWithProviders,
  setCurrentUser,
  setupUser,
} from '../../test/utils';
import { UserManagementTab } from './UserManagementTab';

const viewer: User = {
  id: '00000000-0000-0000-0000-000000000003',
  username: 'bob',
  role: 'VIEWER',
  enabled: false,
  created_at: '2026-01-03T00:00:00Z',
  updated_at: '2026-01-03T00:00:00Z',
};

const page = { items: [adminUser, developerUser, viewer], total: 3, page: 1, page_size: 20 };

describe('系统设置 - 用户管理', () => {
  beforeEach(() => {
    setCurrentUser(adminUser);
    document.cookie = 'devops_csrf=csrf-users; path=/';
  });

  it('分页加载并渲染用户列表', async () => {
    const fetchMock = mockFetch({ 'GET /api/v1/users': () => jsonResponse(page) });
    renderWithProviders(<UserManagementTab />);

    expect(await screen.findByText('alice')).toBeInTheDocument();
    expect(screen.getByText('admin')).toBeInTheDocument();
    expect(screen.getByText('bob')).toBeInTheDocument();
    expect(screen.getByText('管理员')).toBeInTheDocument();
    expect(screen.getByText('开发人员')).toBeInTheDocument();
    expect(screen.getByText('只读用户')).toBeInTheDocument();
    expect(screen.getByText('禁用')).toBeInTheDocument();
    expect(screen.getByText('共 3 个用户')).toBeInTheDocument();

    const [listCall] = fetchMock.mock.calls;
    const url = new URL(String(listCall[0]), 'http://localhost');
    expect(url.searchParams.get('page')).toBe('1');
    expect(url.searchParams.get('page_size')).toBe('20');
  });

  it('创建用户失败时展示后端错误信息', async () => {
    const fetchMock = mockFetch({
      'GET /api/v1/users': () => jsonResponse(page),
      'POST /api/v1/users': () => errorResponse(409, 'USERNAME_EXISTS', '用户名已存在'),
    });
    renderWithProviders(<UserManagementTab />);
    const user = setupUser();

    await screen.findByText('alice');
    await user.click(screen.getByRole('button', { name: /新增用户/ }));
    const dialog = await screen.findByRole('dialog');
    await user.type(within(dialog).getByLabelText('用户名'), 'alice');
    await user.type(within(dialog).getByLabelText('初始密码'), 'password-123');
    await user.click(within(dialog).getByRole('button', { name: '创建' }));

    expect(await within(dialog).findByText('用户名已存在')).toBeInTheDocument();
    const [postInit] = callsTo(fetchMock, 'POST', '/api/v1/users');
    expect(JSON.parse(String(postInit.body))).toEqual({
      username: 'alice',
      password: 'password-123',
      role: 'DEVELOPER',
    });
    expect((postInit.headers as Record<string, string>)['X-CSRF-Token']).toBe('csrf-users');
  });

  it('创建用户前校验用户名格式', async () => {
    const fetchMock = mockFetch({ 'GET /api/v1/users': () => jsonResponse(page) });
    renderWithProviders(<UserManagementTab />);
    const user = setupUser();

    await screen.findByText('alice');
    await user.click(screen.getByRole('button', { name: /新增用户/ }));
    const dialog = await screen.findByRole('dialog');
    await user.type(within(dialog).getByLabelText('用户名'), 'a b');
    await user.type(within(dialog).getByLabelText('初始密码'), 'short');
    await user.click(within(dialog).getByRole('button', { name: '创建' }));

    expect(
      await within(dialog).findByText('只能包含字母、数字、下划线、点和短横线'),
    ).toBeInTheDocument();
    expect(await within(dialog).findByText('密码长度为 8–128 位')).toBeInTheDocument();
    expect(callsTo(fetchMock, 'POST', '/api/v1/users')).toHaveLength(0);
  });

  it('编辑用户时展示 LAST_ADMIN 等业务错误', async () => {
    const fetchMock = mockFetch({
      'GET /api/v1/users': () => jsonResponse(page),
      [`PUT /api/v1/users/${adminUser.id}`]: () =>
        errorResponse(409, 'LAST_ADMIN', '系统必须至少保留一个启用的管理员'),
    });
    renderWithProviders(<UserManagementTab />);
    const user = setupUser();

    const adminRow = (await screen.findByText('admin')).closest('tr') as HTMLElement;
    await user.click(within(adminRow).getByRole('button', { name: '编辑' }));
    const dialog = await screen.findByRole('dialog');
    await user.click(within(dialog).getByRole('switch'));
    await user.click(within(dialog).getByRole('button', { name: '保存' }));

    expect(await within(dialog).findByText('系统必须至少保留一个启用的管理员')).toBeVisible();
    const [putInit] = callsTo(fetchMock, 'PUT', `/api/v1/users/${adminUser.id}`);
    // 只提交变更的字段。
    expect(JSON.parse(String(putInit.body))).toEqual({ enabled: false });
  });

  it('重置密码只提交新密码', async () => {
    const fetchMock = mockFetch({
      'GET /api/v1/users': () => jsonResponse(page),
      [`PUT /api/v1/users/${developerUser.id}`]: () => jsonResponse(developerUser),
    });
    renderWithProviders(<UserManagementTab />);
    const user = setupUser();

    const row = (await screen.findByText('alice')).closest('tr') as HTMLElement;
    await user.click(within(row).getByRole('button', { name: '重置密码' }));
    const dialog = await screen.findByRole('dialog');
    await user.type(within(dialog).getByLabelText('新密码'), 'new-password-1');
    await user.type(within(dialog).getByLabelText('确认新密码'), 'new-password-1');
    await user.click(within(dialog).getByRole('button', { name: '重置' }));

    await waitFor(() =>
      expect(callsTo(fetchMock, 'PUT', `/api/v1/users/${developerUser.id}`)).toHaveLength(1),
    );
    const [putInit] = callsTo(fetchMock, 'PUT', `/api/v1/users/${developerUser.id}`);
    expect(JSON.parse(String(putInit.body))).toEqual({ password: 'new-password-1' });
  });
});
