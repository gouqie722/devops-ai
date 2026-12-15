import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Alert, App, Button, Card, Descriptions, Space, Spin, Tabs } from 'antd';
import { Link, useParams } from 'react-router';
import { errorMessage } from '../../api/client';
import { delivery } from '../../api/delivery';
import { ReasonModal } from '../../components/ReasonModal';
import { useAuthStore } from '../../stores/auth';
import { DevPipelinePanel } from './DevPipelinePanel';
import { EnvironmentCards } from './EnvironmentCards';
import { ProjectHistory } from './ProjectHistory';
import { ProjectIterations, type Submit } from './ProjectIterations';
import { ReadinessTag } from './ProjectsPage';
import { BuildSetup, Initialization, ProjectEnvironments, ProjectMembers } from './ProjectSetup';

export function ProjectPage() {
  const { projectId = '' } = useParams();
  const role = useAuthStore((store) => store.user?.role);
  const admin = role === 'ADMIN';
  const result = useQuery({ queryKey: ['project', projectId], queryFn: () => delivery.project(projectId) });
  const client = useQueryClient();
  const { message } = App.useApp();
  const [pending, setPending] = useState(false);
  const [reconciling, setReconciling] = useState(false);

  const submit: Submit = async (send, success) => {
    setPending(true);
    try {
      await send();
      await Promise.all([
        client.invalidateQueries({ queryKey: ['project', projectId] }),
        client.invalidateQueries({ queryKey: ['projects'] }),
      ]);
      if (success) message.success(success);
      return true;
    } catch (error) {
      message.error(errorMessage(error));
      return false;
    } finally {
      setPending(false);
    }
  };

  if (result.isPending) return <Spin />;
  if (result.isError) return <Alert showIcon type="error" message={errorMessage(result.error)} />;
  const project = result.data;
  const issues = project.repository_checks?.issues ?? [];

  return (
    <Space direction="vertical" size="middle" style={{ width: '100%' }}>
      <Link to="/projects">返回项目列表</Link>
      <Card title={project.name} extra={<ReadinessTag status={project.readiness_status} />}>
        <Descriptions column={2} items={[
          { key: 'url', label: 'GitLab 仓库', children: <a href={project.repository_url} target="_blank" rel="noreferrer">{project.repository_url}</a> },
          { key: 'default', label: '默认分支', children: project.default_branch ?? '—' },
          { key: 'baseline', label: '确认的基线', children: project.release_baseline_sha ?? '待确认' },
          { key: 'hook', label: 'Webhook', children: project.gitlab_hook_id ? '已配置' : '待配置' },
          ...(project.description ? [{ key: 'description', label: '描述', children: project.description }] : []),
        ]} />
        {project.blocked_reason && <Alert showIcon type="error" message={project.blocked_reason}
          action={admin && <Button size="small" danger onClick={() => setReconciling(true)}>核验并解除阻断</Button>} />}
        {issues.length > 0 && <Alert showIcon type="warning" message="仓库检查" description={<ul>{issues.map((issue) => <li key={issue}>{issue}</li>)}</ul>} />}
      </Card>
      <Tabs key={projectId} items={[
        { key: 'iterations', label: '迭代', children: <ProjectIterations id={projectId} writable={admin || role === 'DEVELOPER'} submit={submit} pending={pending} /> },
        { key: 'environments', label: '环境', children: <Space direction="vertical" size="middle" style={{ width: '100%' }}>
          <EnvironmentCards project={project} />
          <ProjectEnvironments project={project} admin={admin} submit={submit} pending={pending} />
        </Space> },
        { key: 'dev-pipeline', label: 'DEV 部署', children: <DevPipelinePanel projectId={projectId} iterationId={project.active_iteration_id} writable={admin || role === 'DEVELOPER'} submit={submit} pending={pending} /> },
        { key: 'history', label: '构建与产物', children: <ProjectHistory id={projectId} /> },
        ...(admin ? [
          { key: 'build', label: '构建', children: <BuildSetup project={project} submit={submit} pending={pending} /> },
          { key: 'initialize', label: '初始化', children: <Initialization project={project} submit={submit} pending={pending} /> },
          { key: 'members', label: '成员', children: <ProjectMembers id={projectId} submit={submit} pending={pending} /> },
        ] : []),
      ]} />
      <ReasonModal title="核验生产基线并解除阻断" open={reconciling} pending={pending}
        onCancel={() => setReconciling(false)}
        onSubmit={async (reason) => {
          if (await submit(() => delivery.reconcile(projectId, { confirm: true, reason }), '已提交基线核验')) {
            setReconciling(false);
          }
        }} />
    </Space>
  );
}
