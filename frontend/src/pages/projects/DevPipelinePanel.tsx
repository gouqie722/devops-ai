import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Alert, Button, Card, Space, Table, Tag, Typography } from 'antd';
import { errorMessage, request } from '../../api/client';
import { TaskLogViewer } from '../../components/TaskLogViewer';
import type { Submit } from './ProjectIterations';

interface Task {
  id: string;
  commit_sha: string;
  trigger: string;
  status: string;
  stage: string | null;
  error_code: string | null;
  created_at: string;
}

const TERMINAL = new Set(['SUCCESS', 'FAILED', 'CANCELED', 'UNKNOWN']);
const taskPath = (id: string) => '/tasks/' + encodeURIComponent(id);

export function DevPipelinePanel({
  projectId, iterationId, writable, submit, pending,
}: {
  projectId: string;
  iterationId: string | null;
  writable: boolean;
  submit: Submit;
  pending: boolean;
}) {
  const [page, setPage] = useState(1);
  const [selection, setSelection] = useState<Task | null>(null);
  const tasks = useQuery({
    queryKey: ['project', projectId, 'dev-tasks', page],
    queryFn: () => request<{ items: Task[]; total: number }>('/tasks', {
      query: { project_id: projectId, page },
    }),
    refetchInterval: 5000,
  });

  async function startDeployment() {
    if (!iterationId) return;
    await submit(async () => {
      const task = await request<Task>('/iterations/' + encodeURIComponent(iterationId) + '/deployments', {
        method: 'POST',
      });
      setSelection(task);
      setPage(1);
    }, '已提交 DEV 部署');
  }

  return (
    <Space direction="vertical" style={{ width: '100%' }} size="middle">
      <Card title="DEV 部署" extra={
        writable && <Button type="primary" loading={pending} disabled={!iterationId} onClick={() => void startDeployment()}>
          部署到 DEV
        </Button>
      }>
        <Typography.Paragraph type="secondary">
          将含独立一行 <Typography.Text code>[deploy dev]</Typography.Text> 的提交通过 MR 合并到 dev 后，平台会自动部署。
        </Typography.Paragraph>
        {tasks.error && <Alert type="error" showIcon message={errorMessage(tasks.error)} />}
        <Table<Task>
          rowKey="id" loading={tasks.isPending} dataSource={tasks.data?.items}
          pagination={{ current: page, pageSize: 20, total: tasks.data?.total, onChange: setPage, showSizeChanger: false }}
          columns={[
            { title: '提交', dataIndex: 'commit_sha', render: (sha: string) => <code title={sha}>{sha.slice(0, 12)}</code> },
            { title: '触发', dataIndex: 'trigger', render: (trigger: string) => trigger === 'MANUAL' ? '手动' : 'Webhook' },
            { title: '状态', render: (_, row) => <Space><Tag>{row.status}</Tag>{row.error_code}</Space> },
            { title: '操作', render: (_, row) => <Space>
              <Button type="link" onClick={() => setSelection(row)}>查看日志</Button>
              {writable && !TERMINAL.has(row.status) && row.status !== 'CANCELING' && row.stage !== 'ACTIVATE' &&
                <Button type="link" disabled={pending} onClick={() => void submit(
                  () => request(taskPath(row.id) + '/cancel', { method: 'POST' }), '已提交取消请求',
                )}>取消</Button>}
            </Space> },
          ]}
        />
      </Card>
      {selection && <TaskLogViewer key={selection.id} taskId={selection.id} initialStatus={selection.status} />}
    </Space>
  );
}
