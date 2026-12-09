import { screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it } from 'vitest';
import { useAuthStore } from '../../stores/auth';
import type { GitLabSettings } from '../../types/api';
import {
  adminUser,
  callsTo,
  emptyResponse,
  jsonResponse,
  mockFetch,
  renderWithProviders,
  setCurrentUser,
  setupUser,
} from '../../test/utils';
import { GitLabSettingsTab } from './GitLabSettingsTab';

const configured: GitLabSettings = {
  base_url: 'https://gitlab.example.com',
  configured: true,
  token_hint: '****abcd',
  last_test_at: '2026-01-01T00:00:00Z',
  last_test_result: 'INVALID_TOKEN',
  updated_by: 'admin',
  updated_at: '2026-01-01T00:00:00Z',
};

const unconfigured: GitLabSettings = {
  base_url: 'https://gitlab.example.com',
  configured: false,
  token_hint: null,
  last_test_at: null,
  last_test_result: null,
  updated_by: null,
  updated_at: null,
};

// 测试用假值，刻意不使用 glpat- 前缀，避免被密钥扫描误判为真实 Token。
const SECRET = 'fake-pat-fixture-value-123';

function tokenInput(): HTMLInputElement {
  return screen.getByLabelText('Personal Access Token') as HTMLInputElement;
}

describe('系统设置 - GitLab', () => {
  beforeEach(() => {
    setCurrentUser(adminUser);
    document.cookie = 'devops_csrf=csrf-gitlab; path=/';
  });

  it('展示地址、脱敏标识与中文测试结果', async () => {
    mockFetch({ 'GET /api/v1/settings/gitlab': () => jsonResponse(configured) });
    renderWithProviders(<GitLabSettingsTab />);

    expect(await screen.findByText('https://gitlab.example.com')).toBeInTheDocument();
    expect(screen.getByText('****abcd')).toBeInTheDocument();
    expect(screen.getByText('已配置')).toBeInTheDocument();
    expect(screen.getByText('Token 无效或已过期')).toBeInTheDocument();
    expect(screen.getByText(/身份认证成功不代表具备合并、Webhook/)).toBeInTheDocument();
    expect(tokenInput()).toHaveAttribute('type', 'password');
    expect(tokenInput()).toHaveAttribute('autocomplete', 'off');
  });

  it('未配置时显示未配置与未测试，清除按钮不可用', async () => {
    mockFetch({ 'GET /api/v1/settings/gitlab': () => jsonResponse(unconfigured) });
    renderWithProviders(<GitLabSettingsTab />);

    expect(await screen.findByText('未配置')).toBeInTheDocument();
    expect(screen.getByText('未测试')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '清除配置' })).toBeDisabled();
    expect(screen.getByRole('button', { name: '测试连接' })).toBeDisabled();
  });

  it('保存后清空输入框，Token 不进入浏览器存储、全局状态或查询缓存键', async () => {
    const saved: GitLabSettings = {
      ...configured,
      token_hint: '****e123',
      last_test_at: null,
      last_test_result: null,
    };
    const fetchMock = mockFetch({
      'GET /api/v1/settings/gitlab': () => jsonResponse(unconfigured),
      'PUT /api/v1/settings/gitlab': () => jsonResponse(saved),
    });
    const { client } = renderWithProviders(<GitLabSettingsTab />);
    const user = setupUser();

    await screen.findByText('未配置');
    await user.type(tokenInput(), SECRET);
    await user.click(screen.getByRole('button', { name: '保存 Token' }));

    expect(await screen.findByText('****e123')).toBeInTheDocument();
    await waitFor(() => expect(tokenInput().value).toBe(''));

    const [putInit] = callsTo(fetchMock, 'PUT', '/api/v1/settings/gitlab');
    expect(JSON.parse(String(putInit.body))).toEqual({ token: SECRET });
    expect((putInit.headers as Record<string, string>)['X-CSRF-Token']).toBe('csrf-gitlab');

    const storageDump = JSON.stringify({ ...window.localStorage, ...window.sessionStorage });
    expect(storageDump).not.toContain(SECRET);
    expect(JSON.stringify(useAuthStore.getState())).not.toContain(SECRET);
    const queryKeysDump = JSON.stringify(
      client
        .getQueryCache()
        .getAll()
        .map((query) => query.queryKey),
    );
    expect(queryKeysDump).not.toContain(SECRET);
    const cacheDump = JSON.stringify(
      client
        .getQueryCache()
        .getAll()
        .map((query) => query.state.data),
    );
    expect(cacheDump).not.toContain(SECRET);
    expect(client.getMutationCache().getAll()).toHaveLength(0);
    expect(window.location.href).not.toContain(SECRET);
  });

  it('输入框有值时测试本次输入的 Token', async () => {
    const fetchMock = mockFetch({
      'GET /api/v1/settings/gitlab': () => jsonResponse(configured),
      'POST /api/v1/settings/gitlab/test': () =>
        jsonResponse({
          success: true,
          result: 'SUCCESS',
          message: '连接成功',
          gitlab_username: 'devops-bot',
          tested_at: '2026-01-02T00:00:00Z',
        }),
    });
    renderWithProviders(<GitLabSettingsTab />);
    const user = setupUser();

    await screen.findByText('****abcd');
    await user.type(tokenInput(), SECRET);
    await user.click(screen.getByRole('button', { name: '测试连接' }));

    expect(await screen.findByText('GitLab 用户：devops-bot')).toBeInTheDocument();
    expect(screen.getByText('测试结果：连接成功')).toBeInTheDocument();
    const [testInit] = callsTo(fetchMock, 'POST', '/api/v1/settings/gitlab/test');
    expect(JSON.parse(String(testInit.body))).toEqual({ token: SECRET });
    // 只测试本次输入时保留输入值，便于随后保存。
    expect(tokenInput().value).toBe(SECRET);
    // 测试输入值不会刷新已保存配置。
    expect(callsTo(fetchMock, 'GET', '/api/v1/settings/gitlab')).toHaveLength(1);
  });

  it('输入框为空时测试已保存的 Token，并刷新最近测试结果', async () => {
    let current: GitLabSettings = configured;
    const fetchMock = mockFetch({
      'GET /api/v1/settings/gitlab': () => jsonResponse(current),
      'POST /api/v1/settings/gitlab/test': () => {
        current = { ...configured, last_test_result: 'NETWORK_ERROR' };
        return jsonResponse({
          success: false,
          result: 'NETWORK_ERROR',
          message: '无法连接 GitLab',
          gitlab_username: null,
          tested_at: '2026-01-02T00:00:00Z',
        });
      },
    });
    renderWithProviders(<GitLabSettingsTab />);
    const user = setupUser();

    await screen.findByText('****abcd');
    await user.click(screen.getByRole('button', { name: '测试连接' }));

    expect(await screen.findByText('测试结果：网络错误')).toBeInTheDocument();
    expect(screen.getByText('无法连接 GitLab')).toBeInTheDocument();
    const [testInit] = callsTo(fetchMock, 'POST', '/api/v1/settings/gitlab/test');
    expect(JSON.parse(String(testInit.body))).toEqual({});
    await waitFor(() =>
      expect(callsTo(fetchMock, 'GET', '/api/v1/settings/gitlab')).toHaveLength(2),
    );
  });

  it('清除配置需要二次确认', async () => {
    let current: GitLabSettings = configured;
    const fetchMock = mockFetch({
      'GET /api/v1/settings/gitlab': () => jsonResponse(current),
      'DELETE /api/v1/settings/gitlab': () => {
        current = unconfigured;
        return emptyResponse(204);
      },
    });
    renderWithProviders(<GitLabSettingsTab />);
    const user = setupUser();

    await screen.findByText('****abcd');
    await user.click(screen.getByRole('button', { name: '清除配置' }));

    expect(await screen.findByText('确认清除 GitLab 配置？')).toBeInTheDocument();
    expect(callsTo(fetchMock, 'DELETE', '/api/v1/settings/gitlab')).toHaveLength(0);

    await user.click(screen.getByRole('button', { name: '确认清除' }));

    await waitFor(() =>
      expect(callsTo(fetchMock, 'DELETE', '/api/v1/settings/gitlab')).toHaveLength(1),
    );
    expect(await screen.findByText('未配置')).toBeInTheDocument();
  });
});
