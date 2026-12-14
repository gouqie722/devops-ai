import { PlusOutlined } from '@ant-design/icons';
import { keepPreviousData, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Alert,
  App,
  Button,
  Form,
  Input,
  Modal,
  Select,
  Space,
  Switch,
  Table,
  Tag,
  type TableColumnsType,
} from 'antd';
import { useState } from 'react';
import { errorMessage } from '../../api/client';
import { queryKeys } from '../../api/queryKeys';
import { createUser, listUsers, updateUser } from '../../api/users';
import { useAsyncAction } from '../../hooks/useAsyncAction';
import type { CreateUserRequest, Role, UpdateUserRequest, User } from '../../types/api';
import { formatDateTime } from '../../utils/format';
import { ROLE_LABELS, ROLE_OPTIONS } from '../../utils/labels';

const USERNAME_PATTERN = /^[A-Za-z0-9_.-]+$/;
const PASSWORD_RULES = [
  { required: true, message: '请输入密码' },
  { min: 8, max: 128, message: '密码长度为 8–128 位' },
];

type CreateFormValues = CreateUserRequest;

interface EditFormValues {
  role: Role;
  enabled: boolean;
}

interface ResetFormValues {
  password: string;
  confirm: string;
}

function CreateUserModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  const queryClient = useQueryClient();
  const { message } = App.useApp();
  const [form] = Form.useForm<CreateFormValues>();
  const [error, setError] = useState<string | null>(null);
  const { run, pending } = useAsyncAction(createUser);

  const close = () => {
    form.resetFields();
    setError(null);
    onClose();
  };

  const onOk = async () => {
    const values = await form.validateFields().catch(() => null);
    if (!values) return;
    setError(null);
    try {
      await run({ username: values.username.trim(), password: values.password, role: values.role });
      message.success('用户已创建');
      await queryClient.invalidateQueries({ queryKey: queryKeys.usersAll });
      close();
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  return (
    <Modal
      title="新增用户"
      open={open}
      onOk={() => void onOk()}
      onCancel={close}
      confirmLoading={pending}
      okText="创建"
      cancelText="取消"
      destroyOnHidden
    >
      {error && <Alert type="error" showIcon message={error} style={{ marginBottom: 16 }} />}
      <Form<CreateFormValues>
        form={form}
        layout="vertical"
        initialValues={{ role: 'DEVELOPER' }}
        autoComplete="off"
      >
        <Form.Item
          label="用户名"
          name="username"
          rules={[
            { required: true, whitespace: true, message: '请输入用户名' },
            { min: 3, max: 64, message: '用户名长度为 3–64 位' },
            { pattern: USERNAME_PATTERN, message: '只能包含字母、数字、下划线、点和短横线' },
          ]}
        >
          <Input autoComplete="off" />
        </Form.Item>
        <Form.Item label="初始密码" name="password" rules={PASSWORD_RULES}>
          <Input.Password autoComplete="new-password" />
        </Form.Item>
        <Form.Item label="角色" name="role" rules={[{ required: true, message: '请选择角色' }]}>
          <Select options={ROLE_OPTIONS} />
        </Form.Item>
      </Form>
    </Modal>
  );
}

function EditUserModal({ user, onClose }: { user: User | null; onClose: () => void }) {
  const queryClient = useQueryClient();
  const { message } = App.useApp();
  const [form] = Form.useForm<EditFormValues>();
  const [error, setError] = useState<string | null>(null);
  const { run, pending } = useAsyncAction(updateUser);

  const close = () => {
    setError(null);
    onClose();
  };

  const onOk = async () => {
    if (!user) return;
    const values = await form.validateFields().catch(() => null);
    if (!values) return;
    setError(null);
    // 只提交实际变更的字段。
    const payload: UpdateUserRequest = {};
    if (values.role !== user.role) payload.role = values.role;
    if (values.enabled !== user.enabled) payload.enabled = values.enabled;
    if (Object.keys(payload).length === 0) {
      close();
      return;
    }
    try {
      await run(user.id, payload);
      message.success('用户已更新');
      await queryClient.invalidateQueries({ queryKey: queryKeys.usersAll });
      close();
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  return (
    <Modal
      title={`编辑用户：${user?.username ?? ''}`}
      open={user !== null}
      onOk={() => void onOk()}
      onCancel={close}
      confirmLoading={pending}
      okText="保存"
      cancelText="取消"
      destroyOnHidden
    >
      {error && <Alert type="error" showIcon message={error} style={{ marginBottom: 16 }} />}
      {user && (
        <Form<EditFormValues>
          form={form}
          layout="vertical"
          initialValues={{ role: user.role, enabled: user.enabled }}
        >
          <Form.Item label="角色" name="role" rules={[{ required: true, message: '请选择角色' }]}>
            <Select options={ROLE_OPTIONS} />
          </Form.Item>
          <Form.Item label="启用" name="enabled" valuePropName="checked">
            <Switch checkedChildren="启用" unCheckedChildren="禁用" />
          </Form.Item>
        </Form>
      )}
    </Modal>
  );
}

function ResetPasswordModal({ user, onClose }: { user: User | null; onClose: () => void }) {
  const { message } = App.useApp();
  const [form] = Form.useForm<ResetFormValues>();
  const [error, setError] = useState<string | null>(null);
  const { run, pending } = useAsyncAction(updateUser);

  const close = () => {
    form.resetFields();
    setError(null);
    onClose();
  };

  const onOk = async () => {
    if (!user) return;
    const values = await form.validateFields().catch(() => null);
    if (!values) return;
    setError(null);
    try {
      await run(user.id, { password: values.password });
      message.success('密码已重置');
      close();
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  return (
    <Modal
      title={`重置密码：${user?.username ?? ''}`}
      open={user !== null}
      onOk={() => void onOk()}
      onCancel={close}
      confirmLoading={pending}
      okText="重置"
      cancelText="取消"
      destroyOnHidden
    >
      {error && <Alert type="error" showIcon message={error} style={{ marginBottom: 16 }} />}
      <Form<ResetFormValues> form={form} layout="vertical" autoComplete="off">
        <Form.Item label="新密码" name="password" rules={PASSWORD_RULES}>
          <Input.Password autoComplete="new-password" />
        </Form.Item>
        <Form.Item
          label="确认新密码"
          name="confirm"
          dependencies={['password']}
          rules={[
            { required: true, message: '请再次输入新密码' },
            ({ getFieldValue }) => ({
              validator(_, value) {
                if (!value || getFieldValue('password') === value) return Promise.resolve();
                return Promise.reject(new Error('两次输入的密码不一致'));
              },
            }),
          ]}
        >
          <Input.Password autoComplete="new-password" />
        </Form.Item>
      </Form>
    </Modal>
  );
}

export function UserManagementTab() {
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [creating, setCreating] = useState(false);
  const [editing, setEditing] = useState<User | null>(null);
  const [resetting, setResetting] = useState<User | null>(null);

  const usersQuery = useQuery({
    queryKey: queryKeys.users(page, pageSize),
    queryFn: () => listUsers(page, pageSize),
    placeholderData: keepPreviousData,
  });

  const columns: TableColumnsType<User> = [
    { title: '用户名', dataIndex: 'username', key: 'username' },
    {
      title: '角色',
      dataIndex: 'role',
      key: 'role',
      render: (role: Role) => (
        <Tag color={role === 'ADMIN' ? 'red' : role === 'DEVELOPER' ? 'blue' : 'default'}>
          {ROLE_LABELS[role]}
        </Tag>
      ),
    },
    {
      title: '状态',
      dataIndex: 'enabled',
      key: 'enabled',
      render: (enabled: boolean) =>
        enabled ? <Tag color="success">启用</Tag> : <Tag color="default">禁用</Tag>,
    },
    {
      title: '创建时间',
      dataIndex: 'created_at',
      key: 'created_at',
      render: (value: string) => formatDateTime(value),
    },
    {
      title: '操作',
      key: 'actions',
      render: (_, record) => (
        <Space>
          <Button type="link" size="small" onClick={() => setEditing(record)}>
            编辑
          </Button>
          <Button type="link" size="small" onClick={() => setResetting(record)}>
            重置密码
          </Button>
        </Space>
      ),
    },
  ];

  return (
    <Space direction="vertical" size="middle" style={{ width: '100%' }}>
      <Button type="primary" icon={<PlusOutlined />} onClick={() => setCreating(true)}>
        新增用户
      </Button>
      {usersQuery.isError && (
        <Alert type="error" showIcon message={errorMessage(usersQuery.error)} />
      )}
      <Table<User>
        rowKey="id"
        columns={columns}
        dataSource={usersQuery.data?.items ?? []}
        loading={usersQuery.isFetching}
        pagination={{
          current: page,
          pageSize,
          total: usersQuery.data?.total ?? 0,
          showSizeChanger: true,
          pageSizeOptions: [10, 20, 50, 100],
          showTotal: (total) => `共 ${total} 个用户`,
          onChange: (nextPage, nextSize) => {
            if (nextSize !== pageSize) {
              setPageSize(nextSize);
              setPage(1);
            } else {
              setPage(nextPage);
            }
          },
        }}
      />
      <CreateUserModal open={creating} onClose={() => setCreating(false)} />
      {/* 以用户 ID 作为 key，切换编辑对象时重建表单，避免残留上一个用户的值。 */}
      <EditUserModal
        key={`edit-${editing?.id ?? 'none'}`}
        user={editing}
        onClose={() => setEditing(null)}
      />
      <ResetPasswordModal
        key={`reset-${resetting?.id ?? 'none'}`}
        user={resetting}
        onClose={() => setResetting(null)}
      />
    </Space>
  );
}
