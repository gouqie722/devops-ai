import { screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it } from 'vitest';
import {
  adminUser, callsTo, developerUser, emptyResponse, jsonResponse, mockFetch, renderWithProviders, setCurrentUser,
  setupUser,
} from '../../test/utils';
import { ApprovalsPage } from './ApprovalsPage';

const row = (id: string, project: string, actions: string[], requestedBy: string) => ({
  id, project_id: 'p-' + id, iteration_id: 'it-' + id, environment_id: 'env-prod', environment: 'PROD',
  operation_type: 'NORMAL', status: 'AWAITING_APPROVAL', candidate_revision: 1, artifact_id: 'art-' + id,
  previous_artifact_id: null, expected_commit_sha: 'c'.repeat(40), requested_by: requestedBy, reason: null,
  error_code: null, recovery_result: null, created_at: '2026-12-01T00:00:00Z', updated_at: '2026-12-01T00:00:00Z',
  task_id: null, merge_request_id: null,
  approval: {
    id: 'ap-' + id, operation_type: 'NORMAL', status: 'PENDING', requested_by: requestedBy, approved_by: null,
    candidate_revision: 1, artifact_id: 'art-' + id, expected_commit_sha: 'c'.repeat(40),
    production_baseline_sha: 'd'.repeat(40), production_artifact_id: null, expires_at: '2026-12-02T00:00:00Z',
    decided_at: null, reason: null,
  },
  project_name: project, iteration_name: '十二月迭代', iteration_version: '1.2.0', allowed_actions: actions,
});

function setup() {
  const fetchMock = mockFetch({
    'GET /api/v1/approvals': () => jsonResponse([
      row('d1', 'Webapp', ['approve', 'reject'], developerUser.id),
      row('d2', 'Shop', [], adminUser.id),
    ]),
    'GET /api/v1/users': () => jsonResponse({ items: [adminUser, developerUser], total: 2, page: 1, page_size: 100 }),
    'POST /api/v1/deployments/d1/approve': () => emptyResponse(202),
    'POST /api/v1/deployments/d1/reject': () => emptyResponse(202),
  });
  renderWithProviders(<ApprovalsPage />);
  return fetchMock;
}

describe('生产审批', () => {
  beforeEach(() => {
    setCurrentUser(adminUser);
    document.cookie = 'devops_csrf=csrf-approval; path=/';
  });

  it('按 allowed_actions 显示按钮，本人申请没有按钮', async () => {
    setup();

    expect(await screen.findByText('Webapp')).toBeInTheDocument();
    expect(screen.getByText('Shop')).toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: '通过' })).toHaveLength(1);
    expect(screen.getAllByRole('button', { name: '拒绝' })).toHaveLength(1);
    expect(screen.getByText(/本人申请/)).toBeInTheDocument();
  });

  it('确认后提交审批通过', async () => {
    const fetchMock = setup();
    const user = setupUser();

    await user.click(await screen.findByRole('button', { name: '通过' }));
    await user.click(await screen.findByRole('button', { name: '确定' }));

    await waitFor(() => expect(callsTo(fetchMock, 'POST', '/api/v1/deployments/d1/approve')).toHaveLength(1));
    const [init] = callsTo(fetchMock, 'POST', '/api/v1/deployments/d1/approve');
    expect((init.headers as Record<string, string>)['X-CSRF-Token']).toBe('csrf-approval');
  });

  it('拒绝需要填写原因', async () => {
    const fetchMock = setup();
    const user = setupUser();

    await user.click(await screen.findByRole('button', { name: '拒绝' }));
    const dialog = await screen.findByRole('dialog');
    await user.type(within(dialog).getByLabelText('原因'), '变更窗口外');
    await user.click(within(dialog).getByRole('button', { name: '提交' }));

    await waitFor(() => expect(callsTo(fetchMock, 'POST', '/api/v1/deployments/d1/reject')).toHaveLength(1));
    const [init] = callsTo(fetchMock, 'POST', '/api/v1/deployments/d1/reject');
    expect(JSON.parse(String(init.body))).toEqual({ reason: '变更窗口外' });
  });
});
