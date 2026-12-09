import { screen } from '@testing-library/react';
import { beforeEach, describe, expect, it } from 'vitest';
import {
  developerUser,
  jsonResponse,
  mockFetch,
  renderWithProviders,
  setCurrentUser,
} from '../test/utils';
import { DashboardPage } from './DashboardPage';

describe('工作台', () => {
  beforeEach(() => {
    setCurrentUser(developerUser);
  });

  it('展示当前用户与正常的健康状态', async () => {
    mockFetch({
      'GET /api/v1/health': () =>
        jsonResponse({
          status: 'ok',
          components: { database: 'ok', redis: 'ok' },
          version: '0.1.0',
        }),
    });
    renderWithProviders(<DashboardPage />);

    expect(screen.getByText('欢迎，alice')).toBeInTheDocument();
    expect(screen.getByText('当前角色：开发人员')).toBeInTheDocument();
    expect(await screen.findByText('运行正常')).toBeInTheDocument();
    expect(screen.getAllByText('正常')).toHaveLength(2);
    expect(screen.getByText('0.1.0')).toBeInTheDocument();
  });

  it('503 degraded 时解析并展示异常组件', async () => {
    mockFetch({
      'GET /api/v1/health': () =>
        jsonResponse(
          {
            status: 'degraded',
            components: { database: 'ok', redis: 'error' },
            version: '0.1.0',
          },
          503,
        ),
    });
    renderWithProviders(<DashboardPage />);

    expect(await screen.findByText('服务降级（degraded）')).toBeInTheDocument();
    expect(screen.getByText('正常')).toBeInTheDocument();
    expect(screen.getByText('异常')).toBeInTheDocument();
  });
});
