import { screen, waitFor, within } from '@testing-library/react';
import { Route, Routes } from 'react-router';
import { beforeEach, describe, expect, it } from 'vitest';
import type { User } from '../../types/api';
import {
  callsTo, developerUser, jsonResponse, mockFetch, renderWithProviders, setCurrentUser, setupUser,
} from '../../test/utils';
import { ACTION_LABELS } from '../../utils/labels';
import { IterationDetailPage } from './IterationDetailPage';

const viewer: User = { ...developerUser, id: '00000000-0000-0000-0000-000000000003', username: 'bob', role: 'VIEWER' };
const sha = 'a'.repeat(40);

const testDeployment = {
  id: 'dep-test', project_id: 'p-1', iteration_id: 'it-1', environment_id: 'env-test', environment: 'TEST',
  operation_type: 'NORMAL', status: 'SUCCESS', candidate_revision: 1, artifact_id: 'art-1',
  previous_artifact_id: null, expected_commit_sha: sha, requested_by: developerUser.id, reason: null,
  error_code: null, recovery_result: null, created_at: '2026-12-01T00:00:00Z', updated_at: '2026-12-01T00:00:00Z',
  task_id: 'task-1', merge_request_id: null, approval: null,
};

function iteration(actions: string[]) {
  const stage = (environment: string, branch: string) => ({
    environment, branch, current_artifact_id: null, current_commit_sha: null, deployment: null,
  });
  return {
    id: 'it-1', project_id: 'p-1', name: '十二月迭代', version: '1.2.0', type: 'NORMAL', description: null,
    source_iteration_id: null, fix_reason: null, status: 'TESTING', base_commit_sha: sha,
    created_by: developerUser.id, created_at: '2026-12-01T00:00:00Z', candidate_revision: 1,
    candidate_commit_sha: sha, candidate_artifact_id: 'art-1', released_commit_sha: null,
    released_artifact_id: null, released_at: null, has_channel: true, allowed_actions: actions,
    stages: [
      stage('DEV', 'dev'),
      { ...stage('TEST', 'test'), current_artifact_id: 'art-1', current_commit_sha: sha, deployment: testDeployment },
      stage('UAT', 'uat'),
      stage('PROD', 'master'),
    ],
    validations: [],
  };
}

const project = (blocked: string | null = null) => ({
  id: 'p-1', name: 'Webapp', repository_url: 'https://gitlab.example.com/team/webapp.git', readiness_status: 'READY',
  blocked_reason: blocked,
});

const stageResult = {
  iteration_id: 'it-1', iteration_status: 'ACCEPTANCE', candidate_revision: 1, deployment_id: null,
  deployment_status: null, message: '已确认测试通过',
};

function setup(actions: string[], blocked: string | null = null) {
  const fetchMock = mockFetch({
    'GET /api/v1/iterations/it-1': () => jsonResponse(iteration(actions)),
    'GET /api/v1/projects/p-1': () => jsonResponse(project(blocked)),
    'GET /api/v1/iterations/it-1/deployments': () => jsonResponse([testDeployment]),
    'POST /api/v1/iterations/it-1/pass-test': () => jsonResponse(stageResult),
    'POST /api/v1/iterations/it-1/reject-test': () => jsonResponse({ ...stageResult, iteration_status: 'DEVELOPING' }),
  });
  renderWithProviders(
    <Routes><Route path="/iterations/:iterationId" element={<IterationDetailPage />} /></Routes>,
    { route: '/iterations/it-1' },
  );
  return fetchMock;
}

describe('迭代详情', () => {
  beforeEach(() => {
    setCurrentUser(developerUser);
    document.cookie = 'devops_csrf=csrf-iter; path=/';
  });

  it('只按 allowed_actions 显示阶段按钮', async () => {
    setup(['pass_test', 'reject_test']);

    expect(await screen.findByRole('button', { name: '测试通过' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '测试不通过' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '开发完成' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '申请上线' })).not.toBeInTheDocument();
  });

  it('测试通过发出带 CSRF 头的请求', async () => {
    const fetchMock = setup(['pass_test', 'reject_test']);
    const user = setupUser();

    await user.click(await screen.findByRole('button', { name: '测试通过' }));

    await waitFor(() => expect(callsTo(fetchMock, 'POST', '/api/v1/iterations/it-1/pass-test')).toHaveLength(1));
    const [init] = callsTo(fetchMock, 'POST', '/api/v1/iterations/it-1/pass-test');
    expect((init.headers as Record<string, string>)['X-CSRF-Token']).toBe('csrf-iter');
  });

  it('测试不通过需要填写原因', async () => {
    const fetchMock = setup(['pass_test', 'reject_test']);
    const user = setupUser();

    await user.click(await screen.findByRole('button', { name: '测试不通过' }));
    const dialog = await screen.findByRole('dialog');
    await user.type(within(dialog).getByLabelText('原因'), '登录页报错');
    await user.click(within(dialog).getByRole('button', { name: '提交' }));

    await waitFor(() => expect(callsTo(fetchMock, 'POST', '/api/v1/iterations/it-1/reject-test')).toHaveLength(1));
    const [init] = callsTo(fetchMock, 'POST', '/api/v1/iterations/it-1/reject-test');
    expect(JSON.parse(String(init.body))).toEqual({ reason: '登录页报错' });
  });

  it('只读用户没有操作按钮', async () => {
    setCurrentUser(viewer);
    setup([]);

    expect(await screen.findByText('十二月迭代')).toBeInTheDocument();
    for (const label of Object.values(ACTION_LABELS)) {
      expect(screen.queryByRole('button', { name: label })).not.toBeInTheDocument();
    }
    expect(screen.queryByRole('button', { name: '审批拒绝' })).not.toBeInTheDocument();
  });

  it('显示项目阻断原因', async () => {
    setup([], '生产实际运行版本与记录不一致');

    // 项目查询在迭代加载后才发起。
    expect(await screen.findByText('生产实际运行版本与记录不一致', {}, { timeout: 5000 })).toBeInTheDocument();
  });
});
