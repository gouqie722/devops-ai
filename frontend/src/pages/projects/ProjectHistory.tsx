import { useQuery } from '@tanstack/react-query';
import { Alert, Card, Space, Table, Tag } from 'antd';
import { Link } from 'react-router';
import { errorMessage } from '../../api/client';
import { delivery } from '../../api/delivery';
import type { ArtifactManifest, BuildRecord } from '../../types/delivery';
import { formatDateTime } from '../../utils/format';
import { TASK_STATUS_LABELS, labelOf } from '../../utils/labels';

const short = (value: string | null | undefined) =>
  value ? <code title={value}>{value.slice(0, 12)}</code> : '—';

export function ProjectHistory({ id }: { id: string }) {
  const builds = useQuery({ queryKey: ['project', id, 'builds'], queryFn: () => delivery.builds(id) });
  const artifacts = useQuery({ queryKey: ['project', id, 'artifacts'], queryFn: () => delivery.artifacts(id) });
  return (
    <Space direction="vertical" size="middle" style={{ width: '100%' }}>
      <Card title="构建记录">
        {builds.error && <Alert showIcon type="error" message={errorMessage(builds.error)} />}
        <Table<BuildRecord> rowKey="id" size="small" loading={builds.isPending} dataSource={builds.data} columns={[
          { title: '状态', dataIndex: 'status', render: (value: string) => <Tag>{labelOf(TASK_STATUS_LABELS, value)}</Tag> },
          { title: 'Commit', dataIndex: 'commit_sha', render: short },
          { title: '任务', dataIndex: 'task_id', render: (task: string) => <Link to={`/tasks?task=${task}`}>查看任务</Link> },
        ]} />
      </Card>
      <Card title="产物">
        {artifacts.error && <Alert showIcon type="error" message={errorMessage(artifacts.error)} />}
        <Table<ArtifactManifest> rowKey="artifact_id" size="small" loading={artifacts.isPending}
          dataSource={artifacts.data} columns={[
            { title: 'Artifact', dataIndex: 'artifact_id' },
            { title: 'Commit', dataIndex: 'commit_sha', render: short },
            { title: '运行时', dataIndex: 'runtime', render: (value: string | null) => value ?? '—' },
            { title: '大小', dataIndex: 'size', render: (value: number) => `${(value / 1024).toFixed(1)} KB` },
            { title: 'SHA-256', dataIndex: 'sha256', render: short },
            { title: '时间', dataIndex: 'created_at', render: formatDateTime },
          ]} />
      </Card>
    </Space>
  );
}
