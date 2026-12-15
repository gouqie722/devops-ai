import { screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it } from 'vitest';
import type { User } from '../../types/api';
import type { Project } from '../../types/delivery';
import {
  callsTo, developerUser, jsonResponse, mockFetch, renderWithProviders, setCurrentUser, setupUser,
} from '../../test/utils';
import { EnvironmentCards } from './EnvironmentCards';

const viewer: User = { ...developerUser, id: '00000000-0000-0000-0000-000000000003', username: 'bob', role: 'VIEWER' };

const project = {
  id: 'p-1', name: 'Webapp', current_production_commit_sha: null, current_production_artifact_id: null,
} as Project;

const environment = {
  id: 'env-test', name: 'TEST', branch_name: 'test', server_id: 'srv-1', deploy_path: '/opt/apps/webapp/test',
  health_url: 'http://10.0.0.5/health', runtime_config: { adapter: 'STATIC' }, current_commit_sha: null,
  current_artifact_id: 'art-current',
};

const record = (id: string, artifact: string, status: string) => ({
  id, project_id: 'p-1', iteration_id: 'it-1', environment_id: 'env-test', environment: 'TEST',
  operation_type: 'NORMAL', status, candidate_revision: 1, artifact_id: artifact, previous_artifact_id: null,
  expected_commit_sha: null, requested_by: developerUser.id, reason: null, error_code: null, recovery_result: null,
  created_at: '2026-12-01T00:00:00Z', updated_at: '2026-12-01T00:00:00Z', task_id: null, merge_request_id: null,
  approval: null,
});

function setup() {
  const fetchMock = mockFetch({
    'GET /api/v1/projects/p-1/environments': () => jsonResponse([environment]),
    'GET /api/v1/environments/env-test/deployments': () => jsonResponse([
      record('d-3', 'art-current', 'SUCCESS'),
      record('d-2', 'art-bad', 'FAILED'),
      record('d-1', 'art-old', 'SUCCESS'),
    ]),
    'POST /api/v1/environments/env-test/rollback': () => jsonResponse(record('d-4', 'art-old', 'PENDING'), 202),
  });
  renderWithProviders(<EnvironmentCards project={project} />);
  return fetchMock;
}

describe('环境卡片', () => {
  beforeEach(() => {
    setCurrentUser(developerUser);
    document.cookie = 'devops_csrf=csrf-env; path=/';
  });

  it('回滚只提供非当前的历史成功产物', async () => {
    const fetchMock = setup();
    const user = setupUser();

    const button = await screen.findByRole('button', { name: '回滚' });
    await waitFor(() => expect(button).toBeEnabled());
    await user.click(button);
    const dialog = await screen.findByRole('dialog');
    await user.click(within(dialog).getByRole('combobox'));

    expect(await screen.findByTitle('art-old')).toBeInTheDocument();
    expect(screen.queryByTitle('art-current')).not.toBeInTheDocument();
    expect(screen.queryByTitle('art-bad')).not.toBeInTheDocument();

    await user.click(screen.getByTitle('art-old'));
    await user.type(within(dialog).getByLabelText('原因'), '新版本异常');
    await user.click(within(dialog).getByRole('button', { name: '提交回滚' }));

    await waitFor(() => expect(callsTo(fetchMock, 'POST', '/api/v1/environments/env-test/rollback')).toHaveLength(1));
    const [init] = callsTo(fetchMock, 'POST', '/api/v1/environments/env-test/rollback');
    expect(JSON.parse(String(init.body))).toEqual({ artifact_id: 'art-old', reason: '新版本异常' });
  });

  it('只读用户不显示回滚', async () => {
    setCurrentUser(viewer);
    setup();

    expect(await screen.findByText('TEST · test')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '回滚' })).not.toBeInTheDocument();
  });
});
