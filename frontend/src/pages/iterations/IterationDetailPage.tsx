import { useState, type ReactNode } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Alert, App, Button, Card, Col, Descriptions, Form, Input, Modal, Row, Space, Spin, Table, Tag, Typography,
} from 'antd';
import { Link, useNavigate, useParams } from 'react-router';
import { errorMessage } from '../../api/client';
import { delivery } from '../../api/delivery';
import { ReasonModal } from '../../components/ReasonModal';
import { useAuthStore } from '../../stores/auth';
import type { Deployment, EnvName, Iteration, Stage, Validation } from '../../types/delivery';
import { formatDateTime } from '../../utils/format';
import {
  ACTION_LABELS, DEPLOYMENT_STATUS_LABELS, ITERATION_STATUS_LABELS, OPERATION_LABELS, labelOf,
} from '../../utils/labels';

const FINAL = new Set(['RELEASED', 'CANCELED']);
const RETRY: Record<EnvName, string | null> = { DEV: null, TEST: 'retry_test', UAT: 'retry_uat', PROD: 'retry_prod' };

const short = (value: string | null | undefined) =>
  value ? <code title={value}>{value.slice(0, 12)}</code> : '—';

function MergeRequestLink({ id }: { id: string }) {
  const result = useQuery({ queryKey: ['merge-request', id], queryFn: () => delivery.mergeRequest(id) });
  if (!result.data) return <span>{result.isError ? '读取失败' : '加载中'}</span>;
  return result.data.gitlab_url
    ? <a href={result.data.gitlab_url} target="_blank" rel="noreferrer">{result.data.status}</a>
    : <span>{result.data.status}</span>;
}

interface ReasonAction { title: string; send: (reason: string) => Promise<unknown> }

export function IterationDetailPage() {
  const { iterationId = '' } = useParams();
  const role = useAuthStore((store) => store.user?.role);
  const writer = role === 'ADMIN' || role === 'DEVELOPER';
  const client = useQueryClient();
  const navigate = useNavigate();
  const { message, modal } = App.useApp();
  const [pending, setPending] = useState(false);
  const [reasonAction, setReasonAction] = useState<ReasonAction | null>(null);
  const [fixOpen, setFixOpen] = useState(false);

  const result = useQuery({
    queryKey: ['iteration', iterationId],
    queryFn: () => delivery.iteration(iterationId),
    refetchInterval: (query) => (query.state.data && FINAL.has(query.state.data.status) ? false : 5000),
  });
  const projectId = result.data?.project_id ?? '';
  const project = useQuery({
    queryKey: ['project', projectId], queryFn: () => delivery.project(projectId), enabled: !!projectId,
  });
  const deployments = useQuery({
    queryKey: ['iteration', iterationId, 'deployments'], queryFn: () => delivery.iterationDeployments(iterationId),
  });

  const run = async (send: () => Promise<unknown>, success: string) => {
    setPending(true);
    try {
      const output = await send();
      await Promise.all([
        client.invalidateQueries({ queryKey: ['iteration', iterationId] }),
        client.invalidateQueries({ queryKey: ['project', projectId] }),
      ]);
      const text = output && typeof output === 'object' && 'message' in output ? output.message : null;
      message.success(typeof text === 'string' && text ? text : success);
      return true;
    } catch (error) {
      message.error(errorMessage(error));
      return false;
    } finally {
      setPending(false);
    }
  };

  const askReason = (title: string, send: (reason: string) => Promise<unknown>) => setReasonAction({ title, send });
  const confirm = (title: string, send: () => Promise<unknown>, success: string) =>
    modal.confirm({ title, onOk: () => run(send, success) });

  if (result.isPending) return <Spin />;
  if (result.isError) return <Alert showIcon type="error" message={errorMessage(result.error)} />;
  const iteration: Iteration = result.data;
  const id = iteration.id;
  const allowed = new Set(iteration.allowed_actions);
  const action = (path: string, success: string) => () => run(() => delivery.iterationAction(id, path), success);
  const button = (name: string, onClick: () => unknown, extra: { danger?: boolean; primary?: boolean } = {}) =>
    allowed.has(name) && (
      <Button key={name} danger={extra.danger} type={extra.primary ? 'primary' : 'default'} loading={pending}
        onClick={() => void onClick()}>
        {ACTION_LABELS[name]}
      </Button>
    );

  const headerActions = [
    button('activate', () => run(() => delivery.activate(id), '已占用发布通道'), { primary: true }),
    button('return_to_development', () => askReason(ACTION_LABELS.return_to_development,
      (reason) => delivery.iterationAction(id, 'return-to-development', { reason }))),
    button('create_fix', () => setFixOpen(true)),
    button('cancel', () => askReason(ACTION_LABELS.cancel,
      (reason) => delivery.iterationAction(id, 'cancel', { reason })), { danger: true }),
  ];

  const stageActions = (stage: Stage): ReactNode[] => {
    const deployment = stage.deployment;
    const retry = RETRY[stage.environment];
    const list: ReactNode[] = [];
    if (stage.environment === 'DEV') {
      list.push(button('deploy_dev', () => run(() => delivery.deployDev(id), '已提交 DEV 部署'), { primary: true }));
      list.push(button('complete_development', action('complete-development', '已提交开发完成')));
    }
    if (retry && deployment) {
      list.push(button(retry, () => run(() => delivery.retryDeployment(deployment.id), '已提交重试')));
    }
    if (stage.environment === 'TEST') {
      list.push(button('pass_test', action('pass-test', '已确认测试通过'), { primary: true }));
      list.push(button('reject_test', () => askReason(ACTION_LABELS.reject_test,
        (reason) => delivery.iterationAction(id, 'reject-test', { reason })), { danger: true }));
    }
    if (stage.environment === 'UAT') {
      list.push(button('pass_acceptance', action('pass-acceptance', '已确认验收通过'), { primary: true }));
      list.push(button('reject_acceptance', () => askReason(ACTION_LABELS.reject_acceptance,
        (reason) => delivery.iterationAction(id, 'reject-acceptance', { reason })), { danger: true }));
    }
    if (stage.environment === 'PROD') {
      list.push(button('request_release', () => confirm('确认申请生产上线？',
        () => delivery.iterationAction(id, 'request-release'), '已提交上线申请'), { primary: true }));
      if (deployment && allowed.has('approve_release')) {
        list.push(button('approve_release', () => confirm('确认审批通过并部署生产？',
          () => delivery.approve(deployment.id), '已审批通过'), { primary: true }));
        list.push(<Button key="reject_release" danger loading={pending} onClick={() => askReason('审批拒绝',
          (reason) => delivery.rejectApproval(deployment.id, reason))}>审批拒绝</Button>);
      }
    }
    if (writer && deployment?.status === 'WAITING_MERGE' && deployment.merge_request_id) {
      const mr = deployment.merge_request_id;
      list.push(<Button key="merge" loading={pending}
        onClick={() => void run(() => delivery.mergeNow(mr), '已重新检查合并')}>重新检查合并</Button>);
    }
    return list.filter(Boolean);
  };

  const deploymentInfo = (deployment: Deployment | null) => deployment ? [
    { key: 'status', label: '申请状态', children: <Tag>{labelOf(DEPLOYMENT_STATUS_LABELS, deployment.status)}</Tag> },
    { key: 'type', label: '类型', children: OPERATION_LABELS[deployment.operation_type] },
    ...(deployment.error_code ? [{ key: 'error', label: '错误', children: deployment.error_code }] : []),
    ...(deployment.recovery_result ? [{ key: 'recovery', label: '恢复结果', children: deployment.recovery_result }] : []),
    ...(deployment.approval ? [{
      key: 'approval', label: '审批',
      children: <Space wrap>{deployment.approval.status}<span>有效期至 {formatDateTime(deployment.approval.expires_at)}</span></Space>,
    }] : []),
    ...(deployment.merge_request_id ? [{ key: 'mr', label: 'MR', children: <MergeRequestLink id={deployment.merge_request_id} /> }] : []),
    ...(deployment.task_id ? [{ key: 'task', label: '任务', children: <Link to={`/tasks?task=${deployment.task_id}`}>查看任务</Link> }] : []),
  ] : [{ key: 'none', label: '申请状态', children: '暂无' }];

  return (
    <Space direction="vertical" size="middle" style={{ width: '100%' }}>
      <Link to={`/projects/${iteration.project_id}`}>返回项目 {project.data?.name ?? ''}</Link>
      {project.data?.blocked_reason && <Alert showIcon type="error" message={project.data.blocked_reason} />}
      <Card title={<Space>{iteration.name}<Tag color="blue">{ITERATION_STATUS_LABELS[iteration.status]}</Tag></Space>}
        extra={<Space wrap>{headerActions.filter(Boolean)}</Space>}>
        <Descriptions column={3} items={[
          { key: 'version', label: '版本', children: iteration.version },
          { key: 'type', label: '类型', children: iteration.type === 'FIX' ? '修复迭代' : '常规迭代' },
          { key: 'channel', label: '发布通道', children: iteration.has_channel ? '已占用' : '未占用' },
          { key: 'revision', label: '候选代次', children: iteration.candidate_revision ?? '—' },
          { key: 'commit', label: '候选 Commit', children: short(iteration.candidate_commit_sha) },
          { key: 'artifact', label: '候选 Artifact', children: iteration.candidate_artifact_id ?? '—' },
          ...(iteration.status === 'RELEASED' ? [
            { key: 'r-commit', label: '上线 Commit', children: short(iteration.released_commit_sha) },
            { key: 'r-artifact', label: '上线产物', children: iteration.released_artifact_id ?? '—' },
            { key: 'r-at', label: '上线时间', children: formatDateTime(iteration.released_at) },
          ] : []),
          ...(iteration.source_iteration_id ? [{
            key: 'source', label: '原迭代', children: <Link to={`/iterations/${iteration.source_iteration_id}`}>{iteration.source_iteration_id}</Link>,
          }] : []),
          ...(iteration.fix_reason ? [{ key: 'fix', label: '修复原因', children: iteration.fix_reason }] : []),
          ...(iteration.description ? [{ key: 'desc', label: '描述', children: iteration.description }] : []),
        ]} />
      </Card>
      <Row gutter={[16, 16]}>
        {iteration.stages.map((stage) => {
          const actions = stageActions(stage);
          const isCandidate = !!stage.current_artifact_id && stage.current_artifact_id === iteration.candidate_artifact_id;
          return (
            <Col key={stage.environment} xs={24} md={12} xl={6}>
              <Card size="small" title={`${stage.environment} · ${stage.branch}`}
                actions={actions.length ? [<Space key="actions" wrap>{actions}</Space>] : undefined}>
                <Descriptions size="small" column={1} items={[
                  { key: 'commit', label: '当前 Commit', children: short(stage.current_commit_sha) },
                  { key: 'artifact', label: '当前 Artifact', children: stage.current_artifact_id ?? '—' },
                  { key: 'candidate', label: '候选产物', children: stage.current_artifact_id ? (isCandidate ? <Tag color="green">运行中</Tag> : <Tag>未运行</Tag>) : '—' },
                  ...deploymentInfo(stage.deployment),
                ]} />
              </Card>
            </Col>
          );
        })}
      </Row>
      <Card title="验证记录">
        <Table<Validation> rowKey="id" size="small" pagination={false} dataSource={iteration.validations} columns={[
          { title: '阶段', dataIndex: 'stage', render: (stage: Validation['stage']) => stage === 'TEST' ? '测试' : '验收' },
          { title: '结果', dataIndex: 'result', render: (value: Validation['result']) => <Tag color={value === 'PASSED' ? 'green' : 'red'}>{value === 'PASSED' ? '通过' : '不通过'}</Tag> },
          { title: '候选代次', dataIndex: 'candidate_revision' },
          { title: 'Commit', dataIndex: 'commit_sha', render: short },
          { title: '原因', dataIndex: 'reason' },
          { title: '时间', dataIndex: 'confirmed_at', render: formatDateTime },
        ]} />
      </Card>
      <Card title="部署申请">
        {deployments.error && <Alert showIcon type="error" message={errorMessage(deployments.error)} />}
        <Table<Deployment> rowKey="id" size="small" pagination={false} loading={deployments.isPending}
          dataSource={deployments.data} columns={[
            { title: '环境', dataIndex: 'environment' },
            { title: '类型', dataIndex: 'operation_type', render: (value: Deployment['operation_type']) => OPERATION_LABELS[value] },
            { title: '状态', dataIndex: 'status', render: (value: string) => labelOf(DEPLOYMENT_STATUS_LABELS, value) },
            { title: '审批', render: (_, row) => row.approval?.status ?? '—' },
            { title: '错误', dataIndex: 'error_code', render: (value: string | null) => value ?? '—' },
            { title: '时间', dataIndex: 'created_at', render: formatDateTime },
          ]} />
      </Card>
      <ReasonModal title={reasonAction?.title ?? ''} open={!!reasonAction} pending={pending}
        onCancel={() => setReasonAction(null)}
        onSubmit={async (reason) => {
          if (!reasonAction) return;
          const send = reasonAction.send;
          if (await run(() => send(reason), '已提交')) setReasonAction(null);
        }} />
      <Modal title="创建修复迭代" open={fixOpen} destroyOnHidden footer={null} onCancel={() => setFixOpen(false)}>
        <Typography.Paragraph type="secondary">修复迭代基于本迭代上线版本创建。</Typography.Paragraph>
        <Form<{ name: string; version: string; fix_reason: string; description?: string }> layout="vertical"
          preserve={false} onFinish={async (values) => {
            let createdId = '';
            const ok = await run(async () => {
              createdId = (await delivery.createIteration(iteration.project_id, {
                ...values, type: 'FIX', source_iteration_id: id,
              })).id;
            }, '修复迭代已创建');
            if (ok) {
              setFixOpen(false);
              navigate(`/iterations/${createdId}`);
            }
          }}>
          <Form.Item name="name" label="名称" rules={[{ required: true, whitespace: true }]}><Input maxLength={255} /></Form.Item>
          <Form.Item name="version" label="版本" rules={[{ required: true, whitespace: true }]}><Input maxLength={64} /></Form.Item>
          <Form.Item name="fix_reason" label="修复原因" rules={[{ required: true, whitespace: true }]}><Input.TextArea maxLength={2000} /></Form.Item>
          <Form.Item name="description" label="描述"><Input.TextArea /></Form.Item>
          <Button type="primary" htmlType="submit" loading={pending}>创建</Button>
        </Form>
      </Modal>
    </Space>
  );
}
