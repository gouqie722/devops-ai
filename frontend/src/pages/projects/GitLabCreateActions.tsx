import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Alert, App, Button, Form, Input, Modal, Select, Space, Typography } from 'antd';
import { useNavigate } from 'react-router';
import { errorMessage, request } from '../../api/client';
import { delivery } from '../../api/delivery';
import type { Project } from '../../types/delivery';

type Resource = 'group' | 'project';

interface Group {
  id: number;
  full_path: string;
}

interface CreatedRepository {
  repository_url: string;
  project: Project | null;
  import_error: string | null;
}

interface CreateInput {
  name: string;
  path?: string;
  description?: string;
  visibility: 'private' | 'internal' | 'public';
  namespace_id?: number;
  parent_id?: number;
}

export function GitLabCreateActions() {
  const [resource, setResource] = useState<Resource | null>(null);
  const [pending, setPending] = useState(false);
  const [created, setCreated] = useState<CreatedRepository | null>(null);
  const { message } = App.useApp();
  const client = useQueryClient();
  const navigate = useNavigate();
  const groups = useQuery({
    queryKey: ['gitlab', 'groups'],
    queryFn: () => request<Group[]>('/gitlab/groups'),
    enabled: resource !== null,
  });

  async function create(values: CreateInput) {
    setPending(true);
    try {
      if (resource === 'group') {
        const group = await request<Group>('/gitlab/groups', { method: 'POST', body: values });
        void client.invalidateQueries({ queryKey: ['gitlab', 'groups'] });
        message.success('已创建群组 ' + group.full_path);
        setResource(null);
        return;
      }
      const repo = await request<CreatedRepository>('/gitlab/projects', {
        method: 'POST',
        body: { ...values, path: values.path || undefined },
      });
      if (repo.project) {
        void client.invalidateQueries({ queryKey: ['projects'] });
        navigate('/projects/' + repo.project.id);
      } else {
        setCreated(repo);
      }
    } catch (error) {
      message.error(errorMessage(error));
    } finally {
      setPending(false);
    }
  }

  async function retryImport(url: string) {
    setPending(true);
    try {
      const imported = await delivery.importProject(url);
      void client.invalidateQueries({ queryKey: ['projects'] });
      navigate('/projects/' + imported.id);
    } catch (error) {
      message.error(errorMessage(error));
    } finally {
      setPending(false);
    }
  }

  return (
    <Space wrap>
      <Button onClick={() => setResource('group')}>新建群组</Button>
      <Button onClick={() => setResource('project')}>新建 GitLab 项目</Button>
      <Modal
        title={resource === 'group' ? '新建 GitLab 群组' : '新建 GitLab 项目'}
        open={resource !== null}
        footer={null}
        destroyOnHidden
        maskClosable={!pending}
        closable={!pending}
        onCancel={() => { setCreated(null); setResource(null); }}
      >
        {created ? (
          <Space direction="vertical" style={{ width: '100%' }}>
            <Alert type="warning" showIcon message="仓库已创建，导入还需要处理" description={created.import_error} />
            <Typography.Text copyable>{created.repository_url}</Typography.Text>
            <Button type="primary" loading={pending} onClick={() => void retryImport(created.repository_url)}>重试导入</Button>
          </Space>
        ) : (
          <Form<CreateInput>
            key={resource}
            layout="vertical"
            preserve={false}
            onFinish={create}
            initialValues={{ visibility: 'private' }}
          >
            {groups.error && <Alert type="warning" showIcon message={errorMessage(groups.error)} />}
            <Form.Item
              name="name"
              label={resource === 'project' ? '项目名' : '名称'}
              rules={[{ required: true, whitespace: true }]}
            >
              <Input maxLength={255} />
            </Form.Item>
            <Form.Item
              name="path"
              label={resource === 'project' ? '项目路径（选填）' : 'URL 路径'}
              rules={[
                { required: resource === 'group' },
                {
                  pattern: /^[A-Za-z0-9][A-Za-z0-9_.-]*$/,
                  message: resource === 'project'
                    ? '项目路径须以字母或数字开头，可使用字母、数字、连字符、下划线和点'
                    : '请输入 GitLab URL 路径',
                },
              ]}
            >
              <Input maxLength={255} placeholder={resource === 'project' ? '留空由 GitLab 根据项目名生成' : undefined} />
            </Form.Item>
            <Form.Item
              name={resource === 'group' ? 'parent_id' : 'namespace_id'}
              label={resource === 'group' ? '父群组' : '所属群组'}
            >
              <Select
                allowClear
                showSearch
                optionFilterProp="label"
                loading={groups.isPending}
                options={(groups.data ?? []).map((group) => ({ label: group.full_path, value: group.id }))}
                placeholder={resource === 'group' ? '留空创建顶级群组' : '留空使用个人命名空间'}
              />
            </Form.Item>
            <Form.Item name="visibility" label="可见性" rules={[{ required: true }]}>
              <Select options={[
                { label: '私有', value: 'private' },
                { label: '内部', value: 'internal' },
                { label: '公开', value: 'public' },
              ]} />
            </Form.Item>
            <Form.Item name="description" label="描述">
              <Input.TextArea maxLength={500} />
            </Form.Item>
            <Button type="primary" htmlType="submit" loading={pending}>创建</Button>
          </Form>
        )}
      </Modal>
    </Space>
  );
}
