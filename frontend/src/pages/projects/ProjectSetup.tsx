import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Alert, Button, Card, Checkbox, Form, Input, InputNumber, Popconfirm, Select, Space, Table, Tag } from 'antd';
import { errorMessage } from '../../api/client';
import { delivery } from '../../api/delivery';
import { listUsers } from '../../api/users';
import type {
  BuildConfig, Environment, EnvironmentConfig, InitializeProject, Member, Project, ProjectType,
} from '../../types/delivery';
import type { Submit } from './ProjectIterations';

const types = [
  { value: 'STATIC', label: '静态站点' },
  { value: 'PYTHON', label: 'Python' },
  { value: 'JAVA', label: 'Java' },
  { value: 'NODE', label: 'Node.js' },
];

export function Initialization({ project, submit, pending }: {
  project: Project; submit: Submit; pending: boolean;
}) {
  const [form] = Form.useForm<InitializeProject>();
  const save = async (values: InitializeProject) => {
    if (await submit(() => delivery.initialize(project.id, values), '已核验项目配置')) form.resetFields();
  };
  return (
    <Card title="仓库初始化">
      <Form<InitializeProject> form={form} layout="vertical" onFinish={save}>
        {!project.release_baseline_sha && <>
          <Form.Item name="baseline_sha" label="初始 master Commit"
            rules={[{ pattern: /^(?:[a-f0-9]{40}|[a-f0-9]{64})$/, message: '请输入完整 Commit SHA' }]}>
            <Input placeholder="留空时仅检查现有配置，或沿用已确认的基线" />
          </Form.Item>
          <Form.Item name="baseline_mode" label="生产基线确认方式">
            <Select allowClear options={[
              { label: '全新项目，尚未部署生产', value: 'NEW_PROJECT' },
              { label: '已核验生产实际运行版本与此 Commit 一致', value: 'VERIFIED_PRODUCTION' },
            ]} />
          </Form.Item>
        </>}
        <Form.Item name="create_missing_branches" valuePropName="checked">
          <Checkbox>从确认的基线创建缺失的环境分支</Checkbox>
        </Form.Item>
        <Form.Item name="configure_webhook" valuePropName="checked">
          <Checkbox>配置 GitLab Webhook</Checkbox>
        </Form.Item>
        <Form.Item name="confirm" valuePropName="checked">
          <Checkbox>确认以上初始化操作</Checkbox>
        </Form.Item>
        <Button htmlType="submit" type="primary" loading={pending}>核验并执行</Button>
      </Form>
    </Card>
  );
}

export function BuildSetup({ project, submit, pending }: { project: Project; submit: Submit; pending: boolean }) {
  return (
    <Card title="构建配置">
      <Form<{ project_type: ProjectType; build_config: BuildConfig }> layout="vertical"
        initialValues={{ project_type: project.project_type, build_config: project.build_config ?? { workdir: '.' } }}
        onFinish={(values) => submit(() => delivery.updateProject(project.id, values), '构建配置已保存')}>
        <Form.Item name="project_type" label="项目类型" rules={[{ required: true }]}><Select options={types} /></Form.Item>
        <Form.Item name={['build_config', 'workdir']} label="工作目录"><Input placeholder="." /></Form.Item>
        <Form.Item name={['build_config', 'image']} label="构建镜像" rules={[{ required: true }]}><Input /></Form.Item>
        <Form.Item name={['build_config', 'install_command']} label="安装命令"><Input /></Form.Item>
        <Form.Item name={['build_config', 'test_command']} label="测试命令"><Input /></Form.Item>
        <Form.Item name={['build_config', 'build_command']} label="构建命令" rules={[{ required: true }]}><Input /></Form.Item>
        <Form.Item name={['build_config', 'artifact_path']} label="产物路径" rules={[{ required: true }]}><Input /></Form.Item>
        <Space align="start" wrap>
          <Form.Item name={['build_config', 'timeout_seconds']} label="超时（秒）"><InputNumber min={1} max={86400} /></Form.Item>
          <Form.Item name={['build_config', 'cpu_limit']} label="CPU 上限"><InputNumber min={0.1} max={64} step={0.1} /></Form.Item>
          <Form.Item name={['build_config', 'memory_mb']} label="内存上限（MB）"><InputNumber min={1} max={131072} /></Form.Item>
        </Space>
        <div><Button htmlType="submit" type="primary" loading={pending}>保存</Button></div>
      </Form>
    </Card>
  );
}

function EnvironmentForm({ environment, submit, pending }: { environment: Environment; submit: Submit; pending: boolean }) {
  const [page, setPage] = useState(1);
  const servers = useQuery({ queryKey: ['servers', 'options', page], queryFn: () => delivery.servers(page, 100) });
  const [form] = Form.useForm<EnvironmentConfig>();
  const values = servers.data?.items ?? [];
  const selected = environment.server_id;
  const options = values.map((server) => ({ label: server.name, value: server.id }));
  if (selected && !options.some((server) => server.value === selected)) {
    options.unshift({ label: selected, value: selected });
  }
  return (
    <Form<EnvironmentConfig> form={form} layout="vertical" initialValues={environment}
      onFinish={(body) => submit(() => delivery.updateEnvironment(environment.id, body), '环境配置已保存')}>
      {servers.error && <Alert type="error" message={errorMessage(servers.error)} />}
      <Form.Item name="server_id" label="服务器" rules={[{ required: true }]}>
        <Select loading={servers.isFetching} options={options} />
      </Form.Item>
      {(servers.data?.total ?? 0) > 100 && <Space style={{ marginBottom: 16 }}>
        <Button disabled={page === 1} onClick={() => setPage(page - 1)}>上一页</Button>
        <Button disabled={page * 100 >= (servers.data?.total ?? 0)} onClick={() => setPage(page + 1)}>下一页</Button>
      </Space>}
      <Form.Item name="deploy_path" label="应用根目录" rules={[{ required: true }]}><Input /></Form.Item>
      <Form.Item name="health_url" label="健康检查 URL" rules={[{ required: true, type: 'url' }]}><Input /></Form.Item>
      <Form.Item name={['runtime_config', 'adapter']} label="部署适配器" rules={[{ required: true }]}><Select options={types} /></Form.Item>
      <Form.Item name={['runtime_config', 'entrypoint']} label="运行入口"><Input /></Form.Item>
      <Form.Item name={['runtime_config', 'port']} label="应用端口"><InputNumber min={1} max={65535} /></Form.Item>
      <Form.Item name={['runtime_config', 'service_name']} label="systemd 服务名"><Input placeholder="app-dev.service" /></Form.Item>
      <Form.Item name={['runtime_config', 'external_config_ref']} label="外部配置引用"><Input /></Form.Item>
      <Button htmlType="submit" type="primary" loading={pending}>保存环境</Button>
    </Form>
  );
}

export function ProjectEnvironments({ project, admin, submit, pending }: {
  project: Project; admin: boolean; submit: Submit; pending: boolean;
}) {
  const result = useQuery({
    queryKey: ['project', project.id, 'environments'], queryFn: () => delivery.environments(project.id),
  });
  const branches = project.repository_checks?.branches ?? [];
  return (
    <Card title="固定环境">
      {result.error && <Alert type="error" showIcon message={errorMessage(result.error)} />}
      <Table<Environment> rowKey="id" pagination={false} loading={result.isPending} dataSource={result.data}
        columns={[
          { title: '环境', dataIndex: 'name' },
          { title: '分支', dataIndex: 'branch_name' },
          { title: 'GitLab HEAD', render: (_, row) => {
            const branch = branches.find((item) => item.name === row.branch_name);
            return branch?.head ? <code title={branch.head}>{branch.head.slice(0, 12)}</code> : '—';
          } },
          { title: '部署配置', render: (_, row) => row.server_id && row.deploy_path ? <Tag color="green">已配置</Tag> : <Tag>待配置</Tag> },
        ]}
        expandable={admin ? { expandedRowRender: (row) => <EnvironmentForm environment={row} submit={submit} pending={pending} /> } : undefined}
      />
    </Card>
  );
}

export function ProjectMembers({ id, submit, pending }: { id: string; submit: Submit; pending: boolean }) {
  const [page, setPage] = useState(1);
  const [userPage, setUserPage] = useState(1);
  const [form] = Form.useForm<{ user_id: string }>();
  const members = useQuery({ queryKey: ['project', id, 'members', page], queryFn: () => delivery.members(id, page) });
  const users = useQuery({ queryKey: ['users', 'member-options', userPage], queryFn: () => listUsers(userPage, 100) });
  const add = async ({ user_id }: { user_id: string }) => {
    if (await submit(() => delivery.addMember(id, user_id), '项目成员已添加')) form.resetFields();
  };
  return (
    <Card title="项目成员">
      {(members.error || users.error) && <Alert type="error" showIcon message={errorMessage(members.error || users.error)} />}
      <Form form={form} layout="inline" onFinish={add}>
        <Form.Item name="user_id" label="用户" rules={[{ required: true }]}>
          <Select showSearch optionFilterProp="label" style={{ width: 220 }} loading={users.isFetching}
            options={users.data?.items.filter((user) => user.enabled).map((user) => ({ label: user.username, value: user.id }))}
          />
        </Form.Item>
        <Button type="primary" htmlType="submit" loading={pending}>添加成员</Button>
        {(users.data?.total ?? 0) > 100 && <Space>
          <Button disabled={userPage === 1} onClick={() => setUserPage(userPage - 1)}>上一页用户</Button>
          <Button disabled={userPage * 100 >= (users.data?.total ?? 0)} onClick={() => setUserPage(userPage + 1)}>下一页用户</Button>
        </Space>}
      </Form>
      <Table<Member> rowKey="id" loading={members.isPending} dataSource={members.data?.items}
        pagination={{ current: page, total: members.data?.total, pageSize: 20, onChange: setPage, showSizeChanger: false }}
        columns={[
          { title: '用户名', dataIndex: 'username' },
          { title: '操作', render: (_, member) => <Popconfirm title="移除此项目成员？"
            onConfirm={() => submit(() => delivery.removeMember(id, member.id), '项目成员已移除')}>
            <Button danger type="link" disabled={pending}>移除</Button>
          </Popconfirm> },
        ]}
      />
    </Card>
  );
}
