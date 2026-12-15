import { act, screen, waitFor } from '@testing-library/react';
import { Route, Routes } from 'react-router';
import { beforeEach, describe, expect, it } from 'vitest';
import type { User } from '../../types/api';
import {
  callsTo, developerUser, jsonResponse, mockFetch, renderWithProviders, setCurrentUser, setupUser,
} from '../../test/utils';
import { TasksPage } from './TasksPage';

const viewer: User = { ...developerUser, id: '00000000-0000-0000-0000-000000000003', username: 'bob', role: 'VIEWER' };

const failedTask = {
  id: 't-1', project_id: 'p-1', iteration_id: 'it-1', deployment_id: 'dep-1', kind: 'DEPLOY',
  commit_sha: 'b'.repeat(40), status: 'FAILED', stage: 'HEALTH_CHECK', trigger: 'MANUAL', attempts: 1,
  error_code: 'HEALTH_CHECK_FAILED', artifact_id: 'art-1', created_at: '2026-12-01T00:00:00Z',
};

const detail = {
  ...failedTask,
  build: { id: 'b-1', status: 'SUCCESS', steps: [{ name: 'Checkout', status: 'SUCCESS', at: '2026-12-01T00:01:00Z' }] },
  deployment: { id: 'dep-1', attempt_id: 'a-1', status: 'FAILED', recovery: 'RESTORED' },
};

function setup(route: string) {
  const fetchMock = mockFetch({
    'GET /api/v1/projects': () => jsonResponse({
      items: [{ id: 'p-1', name: 'Webapp' }], total: 1, page: 1, page_size: 100,
    }),
    'GET /api/v1/tasks': () => jsonResponse({ items: [failedTask], total: 1 }),
    'GET /api/v1/tasks/t-1': () => jsonResponse(detail),
    'POST /api/v1/deployments/dep-1/retry': () => jsonResponse({
      iteration_id: 'it-1', iteration_status: 'TESTING', candidate_revision: 1, deployment_id: 'dep-1',
      deployment_status: 'PENDING', message: null,
    }, 202),
  });
  renderWithProviders(<Routes><Route path="/tasks" element={<TasksPage />} /></Routes>, { route });
  return fetchMock;
}

const sources = () => (globalThis as unknown as { __eventSources: EventTarget[] }).__eventSources;

describe('任务中心', () => {
  beforeEach(() => {
    setCurrentUser(developerUser);
    document.cookie = 'devops_csrf=csrf-task; path=/';
  });

  it('列表显示项目名与状态', async () => {
    setup('/tasks');

    expect(await screen.findByText('Webapp')).toBeInTheDocument();
    expect(screen.getByText('失败')).toBeInTheDocument();
    expect(screen.getByText('HEALTH_CHECK_FAILED')).toBeInTheDocument();
  });

  it('通过 URL 打开详情并显示构建步骤与实时日志', async () => {
    setup('/tasks?task=t-1');

    expect(await screen.findByText('Checkout')).toBeInTheDocument();
    await waitFor(() => expect(sources().length).toBeGreaterThan(0));
    act(() => {
      sources().at(-1)?.dispatchEvent(new MessageEvent('task.log', {
        data: JSON.stringify({ message: 'npm ci 完成', time: '10:00:00' }),
      }));
    });
    expect(await screen.findByRole('log')).toHaveTextContent('npm ci 完成');
  });

  it('失败的部署任务可以重试', async () => {
    const fetchMock = setup('/tasks?task=t-1');
    const user = setupUser();

    await user.click(await screen.findByRole('button', { name: '重试' }));

    await waitFor(() => expect(callsTo(fetchMock, 'POST', '/api/v1/deployments/dep-1/retry')).toHaveLength(1));
    const [init] = callsTo(fetchMock, 'POST', '/api/v1/deployments/dep-1/retry');
    expect((init.headers as Record<string, string>)['X-CSRF-Token']).toBe('csrf-task');
  });

  it('只读用户不显示取消与重试', async () => {
    setCurrentUser(viewer);
    setup('/tasks?task=t-1');

    expect(await screen.findByText('Checkout')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '重试' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '取消' })).not.toBeInTheDocument();
  });
});
