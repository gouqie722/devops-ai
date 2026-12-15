import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Alert, App, Button, Card, Col, Collapse, Descriptions, Form, Input, Modal, Row, Select, Table, Tag, Typography } from 'antd';
import { errorMessage } from '../../api/client';
import { delivery } from '../../api/delivery';
import { useAuthStore } from '../../stores/auth';
import type { Deployment, Environment, Project } from '../../types/delivery';
import { formatDateTime } from '../../utils/format';
import { DEPLOYMENT_STATUS_LABELS, OPERATION_LABELS, labelOf } from '../../utils/labels';

const short = (value: string | null | undefined) =>
  value ? <code title={value}>{value.slice(0, 12)}</code> : '—';

/** 回滚候选：历史中成功且非当前运行的产物，按时间倒序去重；服务端仍做最终校验。 */
function rollbackCandidates(history: Deployment[], current: string | null): string[] {
  const seen = new Set<string>();
  for (const row of history) {
    if (row.status === 'SUCCESS' && row.artifact_id && row.artifact_id !== current) seen.add(row.artifact_id);
  }
  return [...seen];
}

function EnvironmentCard({ project, environment, writable }: {
  project: Project; environment: Environment; writable: boolean;
}) {
  const client = useQueryClient();
  const { message } = App.useApp();
  const [open, setOpen] = useState(false);
  const [pending, setPending] = useState(false);
  const history = useQuery({
    queryKey: ['environment', environment.id, 'deployments'],
    queryFn: () => delivery.environmentDeployments(environment.id),
  });
  const candidates = rollbackCandidates(history.data ?? [], environment.current_artifact_id);
  const prod = environment.name === 'PROD';

  const rollback = async (body: { artifact_id: string; reason: string }) => {
    setPending(true);
    try {
      await delivery.rollback(environment.id, { artifact_id: body.artifact_id, reason: body.reason.trim() });
      await Promise.all([
        client.invalidateQueries({ queryKey: ['environment', environment.id] }),
        client.invalidateQueries({ queryKey: ['project', project.id] }),
      ]);
      message.success(prod ? '已提交生产回滚申请，等待审批' : '已提交回滚');
      setOpen(false);
    } catch (error) {
      message.error(errorMessage(error));
    } finally {
      setPending(false);
    }
  };

  return (
    <Card size="small" title={`${environment.name} · ${environment.branch_name}`} extra={writable && (
      <Button size="small" disabled={!candidates.length} title={candidates.length ? undefined : '没有可回滚的历史成功产物'}
        onClick={() => setOpen(true)}>回滚</Button>
    )}>
      <Descriptions size="small" column={1} items={[
        { key: 'server', label: '服务器', children: environment.server_id ?? '未配置' },
        { key: 'path', label: '部署目录', children: environment.deploy_path ?? '—' },
        { key: 'health', label: '健康检查', children: environment.health_url ?? '—' },
        { key: 'adapter', label: '适配器', children: environment.runtime_config?.adapter ?? '—' },
        { key: 'commit', label: '当前 Commit', children: short(environment.current_commit_sha) },
        { key: 'artifact', label: '当前 Artifact', children: environment.current_artifact_id ?? '—' },
        ...(prod ? [
          { key: 'p-commit', label: '生产 Commit', children: short(project.current_production_commit_sha) },
          { key: 'p-artifact', label: '生产产物', children: project.current_production_artifact_id ?? '—' },
        ] : []),
      ]} />
      {writable && !candidates.length && history.isSuccess &&
        <Typography.Text type="secondary">没有可回滚的历史成功产物</Typography.Text>}
      <Collapse size="small" ghost items={[{
        key: 'history', label: '部署历史', children: <>
          {history.error && <Alert showIcon type="error" message={errorMessage(history.error)} />}
          <Table<Deployment> rowKey="id" size="small" pagination={false} loading={history.isPending}
            dataSource={history.data} columns={[
              { title: '类型', dataIndex: 'operation_type', render: (value: Deployment['operation_type']) => OPERATION_LABELS[value] },
              { title: '状态', dataIndex: 'status', render: (value: string) => <Tag>{labelOf(DEPLOYMENT_STATUS_LABELS, value)}</Tag> },
              { title: '产物', dataIndex: 'artifact_id', render: (value: string | null) => value ?? '—' },
              { title: '错误', dataIndex: 'error_code', render: (value: string | null) => value ?? '—' },
              { title: '时间', dataIndex: 'created_at', render: formatDateTime },
            ]} />
        </>,
      }]} />
      <Modal title={`回滚 ${environment.name}`} open={open} destroyOnHidden footer={null} onCancel={() => setOpen(false)}>
        {prod && <Alert showIcon type="warning" message="生产回滚需要其他管理员审批后执行" style={{ marginBottom: 16 }} />}
        <Form<{ artifact_id: string; reason: string }> layout="vertical" preserve={false} onFinish={rollback}>
          <Form.Item name="artifact_id" label="目标产物" rules={[{ required: true, message: '请选择产物' }]}>
            <Select options={candidates.map((value) => ({ value, label: value }))} />
          </Form.Item>
          <Form.Item name="reason" label="原因" rules={[{ required: true, whitespace: true, message: '请填写原因' }]}>
            <Input.TextArea maxLength={2000} rows={3} />
          </Form.Item>
          <Button type="primary" htmlType="submit" loading={pending}>提交回滚</Button>
        </Form>
      </Modal>
    </Card>
  );
}

export function EnvironmentCards({ project }: { project: Project }) {
  const role = useAuthStore((store) => store.user?.role);
  const writable = role === 'ADMIN' || role === 'DEVELOPER';
  const result = useQuery({
    queryKey: ['project', project.id, 'environments'], queryFn: () => delivery.environments(project.id),
  });
  if (result.error) return <Alert showIcon type="error" message={errorMessage(result.error)} />;
  return (
    <Row gutter={[16, 16]}>
      {(result.data ?? []).map((environment) => (
        <Col key={environment.id} xs={24} md={12} xl={6}>
          <EnvironmentCard project={project} environment={environment} writable={writable} />
        </Col>
      ))}
    </Row>
  );
}
