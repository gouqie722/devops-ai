import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Alert, App, Button, Card, Form, Input, Modal, Space, Table, Tag, Typography } from 'antd';
import { Link, useNavigate } from 'react-router';
import { errorMessage } from '../../api/client';
import { delivery } from '../../api/delivery';
import { useAsyncAction } from '../../hooks/useAsyncAction';
import { useAuthStore } from '../../stores/auth';
import type { Project } from '../../types/delivery';
import { GitLabCreateActions } from './GitLabCreateActions';

export function ReadinessTag({ status }: { status: Project['readiness_status'] }) {
  const labels = { READY: '已就绪', PENDING: '待配置', BLOCKED: '已阻断' };
  return <Tag color={status === 'READY' ? 'green' : status === 'BLOCKED' ? 'red' : 'gold'}>{labels[status]}</Tag>;
}

export function ProjectsPage() {
  const [page, setPage] = useState(1);
  const [showImport, setShowImport] = useState(false);
  const admin = useAuthStore((store) => store.user?.role === 'ADMIN');
  const projects = useQuery({ queryKey: ['projects', page], queryFn: () => delivery.projects(page) });
  const { run, pending } = useAsyncAction(delivery.importProject);
  const { message } = App.useApp();
  const navigate = useNavigate();

  const importProject = async ({ repository_url }: { repository_url: string }) => {
    try {
      const project = await run(repository_url);
      if (project) navigate(`/projects/${project.id}`);
    } catch (error) {
      message.error(errorMessage(error));
    }
  };

  return (
    <Space direction="vertical" size="large" style={{ width: '100%' }}>
      <Card title="项目" extra={admin && (
        <Space wrap>
          <GitLabCreateActions />
          <Button type="primary" onClick={() => setShowImport(true)}>导入项目</Button>
        </Space>
      )}>
        {projects.error && <Alert showIcon type="error" message={errorMessage(projects.error)} />}
        <Table<Project> rowKey="id" loading={projects.isPending} dataSource={projects.data?.items}
          pagination={{ current: page, pageSize: 20, total: projects.data?.total, onChange: setPage, showSizeChanger: false }}
          columns={[
            { title: '项目名称', dataIndex: 'name', render: (name: string, row) => <Link to={row.id}>{name}</Link> },
            { title: '仓库', dataIndex: 'repository_url', ellipsis: true },
            { title: '状态', dataIndex: 'readiness_status', render: (status: Project['readiness_status']) => <ReadinessTag status={status} /> },
          ]}
        />
      </Card>
      <Modal title="导入 GitLab 项目" open={showImport} destroyOnHidden footer={null} onCancel={() => setShowImport(false)}>
        <Typography.Paragraph type="secondary">使用已配置的全局 GitLab PAT 读取仓库。</Typography.Paragraph>
        <Form layout="vertical" preserve={false} onFinish={importProject}>
          <Form.Item name="repository_url" label="GitLab 仓库 HTTPS 地址"
            rules={[{ required: true, type: 'url', whitespace: true }]}>
            <Input placeholder="https://gitlab.example.com/team/webapp.git" />
          </Form.Item>
          <Button type="primary" htmlType="submit" loading={pending}>导入</Button>
        </Form>
      </Modal>
    </Space>
  );
}
