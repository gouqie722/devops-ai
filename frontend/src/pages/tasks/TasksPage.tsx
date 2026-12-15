import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Alert, App, Button, Card, Descriptions, Drawer, Select, Space, Spin, Table, Tag } from 'antd';
import { useSearchParams } from 'react-router';
import { errorMessage } from '../../api/client';
import { delivery } from '../../api/delivery';
import { cancelTask, task as getTask, tasks as listTasks } from '../../api/tasks';
import { TaskLogViewer } from '../../components/TaskLogViewer';
import { useAuthStore } from '../../stores/auth';
import type { Task, TaskDetail, TaskStep } from '../../types/delivery';
import { formatDateTime } from '../../utils/format';
import { TASK_KIND_LABELS, TASK_STATUS_LABELS, labelOf } from '../../utils/labels';

const RUNNING = new Set(['PENDING', 'QUEUED', 'RUNNING']);
const RETRYABLE = new Set(['FAILED', 'CANCELED']);

const short = (value: string | null | undefined) =>
  value ? <code title={value}>{value.slice(0, 12)}</code> : '—';

function TaskDrawerBody({ id, writable }: { id: string; writable: boolean }) {
  const client = useQueryClient();
  const { message } = App.useApp();
  const [pending, setPending] = useState(false);
  const detail = useQuery({
    queryKey: ['task', id],
    queryFn: () => getTask(id),
    refetchInterval: (query) => (query.state.data && !RUNNING.has(query.state.data.status) && query.state.data.status !== 'CANCELING' ? false : 3000),
  });

  const run = async (send: () => Promise<unknown>, success: string) => {
    setPending(true);
    try {
      await send();
      await Promise.all([
        client.invalidateQueries({ queryKey: ['task', id] }),
        client.invalidateQueries({ queryKey: ['tasks'] }),
      ]);
      message.success(success);
    } catch (error) {
      message.error(errorMessage(error));
    } finally {
      setPending(false);
    }
  };

  if (detail.isPending) return <Spin />;
  if (detail.isError) return <Alert showIcon type="error" message={errorMessage(detail.error)} />;
  const row: TaskDetail = detail.data;
  const deploymentId = row.deployment_id;
  const canCancel = writable && RUNNING.has(row.status) && row.stage !== 'ACTIVATE';
  const canRetry = writable && RETRYABLE.has(row.status) && !!deploymentId && row.kind !== 'DEV';

  return (
    <Space direction="vertical" size="middle" style={{ width: '100%' }}>
      {(canCancel || canRetry) && <Space>
        {canCancel && <Button danger loading={pending} onClick={() => void run(() => cancelTask(row.id), '已提交取消请求')}>取消</Button>}
        {canRetry && deploymentId && <Button type="primary" loading={pending}
          onClick={() => void run(() => delivery.retryDeployment(deploymentId), '已提交重试')}>重试</Button>}
      </Space>}
      <Descriptions size="small" column={2} items={[
        { key: 'kind', label: '类型', children: TASK_KIND_LABELS[row.kind] ?? row.kind },
        { key: 'status', label: '状态', children: <Tag>{labelOf(TASK_STATUS_LABELS, row.status)}</Tag> },
        { key: 'stage', label: '阶段', children: row.stage ?? '—' },
        { key: 'commit', label: 'Commit', children: short(row.commit_sha) },
        { key: 'artifact', label: 'Artifact', children: row.artifact_id ?? '—' },
        { key: 'error', label: '错误码', children: row.error_code ?? '—' },
        { key: 'attempts', label: '尝试次数', children: row.attempts },
        { key: 'created', label: '创建时间', children: formatDateTime(row.created_at) },
        ...(row.deployment ? [
          { key: 'd-status', label: '部署执行', children: row.deployment.status },
          { key: 'd-recovery', label: '恢复结果', children: row.deployment.recovery ?? '—' },
        ] : []),
      ]} />
      {row.build && <Card size="small" title="构建步骤">
        <Table<TaskStep> rowKey={(step) => step.name} size="small" pagination={false} dataSource={row.build.steps} columns={[
          { title: '步骤', dataIndex: 'name' },
          { title: '状态', dataIndex: 'status' },
          { title: '开始', dataIndex: 'started_at', render: formatDateTime },
          { title: '结束', dataIndex: 'at', render: formatDateTime },
        ]} />
      </Card>}
      <TaskLogViewer key={row.id} taskId={row.id} initialStatus={row.status} />
    </Space>
  );
}

export function TasksPage() {
  const role = useAuthStore((store) => store.user?.role);
  const writable = role === 'ADMIN' || role === 'DEVELOPER';
  const [params, setParams] = useSearchParams();
  const [page, setPage] = useState(1);
  const [projectId, setProjectId] = useState<string | undefined>();
  const selected = params.get('task');
  const projects = useQuery({ queryKey: ['projects', 'options'], queryFn: () => delivery.projects(1, 100) });
  const rows = useQuery({
    queryKey: ['tasks', projectId ?? 'all', page],
    queryFn: () => listTasks({ page, page_size: 20, project_id: projectId }),
    refetchInterval: 5000,
  });
  const names = new Map((projects.data?.items ?? []).map((project) => [project.id, project.name]));
  const open = (id: string | null) => setParams(id ? { task: id } : {});

  return (
    <Card title="任务中心" extra={
      <Select allowClear placeholder="全部项目" style={{ width: 220 }} value={projectId}
        loading={projects.isFetching} aria-label="项目筛选"
        options={(projects.data?.items ?? []).map((project) => ({ value: project.id, label: project.name }))}
        onChange={(value?: string) => { setProjectId(value); setPage(1); }} />
    }>
      {rows.error && <Alert showIcon type="error" message={errorMessage(rows.error)} />}
      <Table<Task> rowKey="id" loading={rows.isPending} dataSource={rows.data?.items}
        onRow={(row) => ({ onClick: () => open(row.id), style: { cursor: 'pointer' } })}
        pagination={{ current: page, pageSize: 20, total: rows.data?.total, onChange: setPage, showSizeChanger: false }}
        columns={[
          { title: '项目', dataIndex: 'project_id', render: (value: string) => names.get(value) ?? value.slice(0, 8) },
          { title: '类型', dataIndex: 'kind', render: (value: Task['kind']) => TASK_KIND_LABELS[value] ?? value },
          { title: 'Commit', dataIndex: 'commit_sha', render: short },
          { title: '状态', dataIndex: 'status', render: (value: string) => <Tag>{labelOf(TASK_STATUS_LABELS, value)}</Tag> },
          { title: '阶段', dataIndex: 'stage', render: (value: string | null) => value ?? '—' },
          { title: '错误码', dataIndex: 'error_code', render: (value: string | null) => value ?? '—' },
          { title: '尝试', dataIndex: 'attempts' },
          { title: '触发', dataIndex: 'trigger', render: (value: string) => value === 'MANUAL' ? '手动' : value === 'WEBHOOK' ? 'Webhook' : value },
          { title: '创建时间', dataIndex: 'created_at', render: formatDateTime },
        ]}
      />
      <Drawer title="任务详情" width={760} open={!!selected} destroyOnHidden onClose={() => open(null)}>
        {selected && <TaskDrawerBody key={selected} id={selected} writable={writable} />}
      </Drawer>
    </Card>
  );
}
