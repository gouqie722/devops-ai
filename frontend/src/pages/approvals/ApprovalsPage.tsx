import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Alert, App, Button, Card, Space, Table, Tag } from 'antd';
import { errorMessage } from '../../api/client';
import { delivery } from '../../api/delivery';
import { listUsers } from '../../api/users';
import { ReasonModal } from '../../components/ReasonModal';
import type { PendingApproval } from '../../types/delivery';
import { formatDateTime } from '../../utils/format';
import { OPERATION_LABELS } from '../../utils/labels';

const short = (value: string | null | undefined) =>
  value ? <code title={value}>{value.slice(0, 12)}</code> : '—';

export function ApprovalsPage() {
  const client = useQueryClient();
  const { message, modal } = App.useApp();
  const [pending, setPending] = useState(false);
  const [rejecting, setRejecting] = useState<PendingApproval | null>(null);
  const rows = useQuery({ queryKey: ['approvals'], queryFn: () => delivery.approvals(), refetchInterval: 10000 });
  const users = useQuery({ queryKey: ['users', 'approval-names'], queryFn: () => listUsers(1, 100) });
  const names = new Map((users.data?.items ?? []).map((user) => [user.id, user.username]));

  const run = async (send: () => Promise<unknown>, success: string) => {
    setPending(true);
    try {
      await send();
      await client.invalidateQueries({ queryKey: ['approvals'] });
      message.success(success);
      return true;
    } catch (error) {
      message.error(errorMessage(error));
      return false;
    } finally {
      setPending(false);
    }
  };

  return (
    <Card title="生产审批">
      {rows.error && <Alert showIcon type="error" message={errorMessage(rows.error)} />}
      <Table<PendingApproval> rowKey="id" loading={rows.isPending} dataSource={rows.data} pagination={false}
        columns={[
          { title: '项目', dataIndex: 'project_name' },
          { title: '迭代', render: (_, row) => row.operation_type === 'ROLLBACK' || !row.iteration_name
            ? '运维回滚' : `${row.iteration_version ?? ''} ${row.iteration_name}` },
          { title: '类型', dataIndex: 'operation_type', render: (value: PendingApproval['operation_type']) => OPERATION_LABELS[value] },
          { title: '产物', dataIndex: 'artifact_id', render: (value: string | null) => value ?? '—' },
          { title: '预期 Commit', dataIndex: 'expected_commit_sha', render: short },
          { title: '生产基线', render: (_, row) => short(row.approval?.production_baseline_sha) },
          { title: '申请人', dataIndex: 'requested_by', render: (value: string) => names.get(value) ?? value.slice(0, 8) },
          { title: '申请原因', dataIndex: 'reason', render: (value: string | null) => value ?? '—' },
          { title: '有效期至', render: (_, row) => formatDateTime(row.approval?.expires_at) },
          { title: '操作', render: (_, row) => row.allowed_actions.length ? <Space>
            {row.allowed_actions.includes('approve') && <Button type="primary" loading={pending}
              onClick={() => modal.confirm({
                title: `确认审批通过 ${row.project_name} 的生产${OPERATION_LABELS[row.operation_type]}？`,
                onOk: () => run(() => delivery.approve(row.id), '已审批通过'),
              })}>通过</Button>}
            {row.allowed_actions.includes('reject') && <Button danger loading={pending}
              onClick={() => setRejecting(row)}>拒绝</Button>}
          </Space> : <Tag>本人申请，需其他管理员审批</Tag> },
        ]}
      />
      <ReasonModal title="拒绝生产申请" open={!!rejecting} pending={pending} onCancel={() => setRejecting(null)}
        onSubmit={async (reason) => {
          if (!rejecting) return;
          const id = rejecting.id;
          if (await run(() => delivery.rejectApproval(id, reason), '已拒绝')) setRejecting(null);
        }} />
    </Card>
  );
}
