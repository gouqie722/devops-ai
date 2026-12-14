import { useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Alert, Button, Card, Space, Table, Tag, Typography } from 'antd';
import { API_BASE, errorMessage, request } from '../../api/client';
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
const OUTPUT_EVENTS = ['task.log', 'task.step.started', 'task.step.completed', 'task.completed', 'task.failed'];
const taskPath = (id: string) => '/tasks/' + encodeURIComponent(id);

function TaskOutput({ task }: { task: Task }) {
  const [lines, setLines] = useState<string[]>([]);
  const [status, setStatus] = useState(task.status);
  const [reconnecting, setReconnecting] = useState(false);

  useEffect(() => {
    const stream = new EventSource(API_BASE + taskPath(task.id) + '/events');
    const showOutput = (event: Event) => {
      const payload = JSON.parse((event as MessageEvent<string>).data) as { message: string; time: string };
      setLines((old) => [...old.slice(-799), '[' + payload.time + '] ' + payload.message]);
    };
    OUTPUT_EVENTS.forEach((name) => stream.addEventListener(name, showOutput));
    stream.addEventListener('task.status', (event: MessageEvent<string>) => {
      const payload = JSON.parse(event.data) as { status: string };
      setStatus(payload.status);
    });
    stream.onopen = () => setReconnecting(false);
    stream.onerror = () => setReconnecting(true);
    stream.addEventListener('task.closed', () => stream.close());
    return () => stream.close();
  }, [task.id]);

  return (
    <Card size="small" title="构建与部署输出" extra={<Tag>{status}</Tag>}>
      {reconnecting && <Alert type="info" showIcon message="日志连接中断，正在重连" />}
      <pre role="log" aria-label="构建与部署输出" style={{
        maxHeight: 360, overflow: 'auto', margin: 0, padding: 12, borderRadius: 6,
        whiteSpace: 'pre-wrap', overflowWrap: 'anywhere', background: '#111927', color: '#e1e8f0',
      }}>
        {lines.length ? lines.join('\n') : '等待任务输出…'}
      </pre>
    </Card>
  );
}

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
      {selection && <TaskOutput key={selection.id} task={selection} />}
    </Space>
  );
}
