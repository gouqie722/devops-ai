import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Alert, App, Button, Card, Form, Input, InputNumber, Modal, Space, Table } from 'antd';
import { errorMessage } from '../../api/client';
import { delivery } from '../../api/delivery';
import { useAsyncAction } from '../../hooks/useAsyncAction';
import type { Server, ServerInput } from '../../types/delivery';

export function ServersPage() {
  const [page, setPage] = useState(1);
  const [editing, setEditing] = useState<Server | 'new' | null>(null);
  const result = useQuery({ queryKey: ['servers', page], queryFn: () => delivery.servers(page) });
  const client = useQueryClient();
  const { message } = App.useApp();
  const save = useAsyncAction(delivery.saveServer);
  const test = useAsyncAction(delivery.testServer);

  const onSave = async (values: ServerInput) => {
    try {
      await save.run({
        ...values, private_key: values.private_key || undefined, passphrase: values.passphrase || undefined,
      }, editing && editing !== 'new' ? editing.id : undefined);
      setEditing(null);
      await client.invalidateQueries({ queryKey: ['servers'] });
      message.success('服务器已保存');
    } catch (error) {
      message.error(errorMessage(error));
    }
  };

  const onTest = async (id: string) => {
    try {
      await test.run(id);
      message.success('SSH 指纹和认证验证成功');
    } catch (error) {
      message.error(errorMessage(error));
    }
  };

  return (
    <Card title="服务器管理" extra={<Button type="primary" onClick={() => setEditing('new')}>新增服务器</Button>}>
      {result.error && <Alert showIcon type="error" message={errorMessage(result.error)} />}
      <Table<Server> rowKey="id" dataSource={result.data?.items} loading={result.isPending}
        pagination={{ current: page, pageSize: 20, total: result.data?.total, onChange: setPage, showSizeChanger: false }}
        columns={[
          { title: '名称', dataIndex: 'name' },
          { title: '主机', dataIndex: 'host' },
          { title: '端口', dataIndex: 'port' },
          { title: 'SSH 用户', dataIndex: 'username' },
          { title: '操作', render: (_, row) => <Space>
            <Button onClick={() => setEditing(row)}>编辑</Button>
            <Button loading={test.pending} onClick={() => void onTest(row.id)}>测试连接</Button>
          </Space> },
        ]}
      />
      <Modal title={editing === 'new' ? '新增服务器' : '编辑服务器'} open={editing !== null}
        destroyOnHidden footer={null} onCancel={() => setEditing(null)}>
        <Form<ServerInput> layout="vertical" preserve={false} initialValues={editing === 'new' ? { port: 22 } : editing ?? {}}
          onFinish={onSave}>
          <Form.Item name="name" label="名称" rules={[{ required: true }]}><Input /></Form.Item>
          <Form.Item name="host" label="主机" rules={[{ required: true }]}><Input /></Form.Item>
          <Form.Item name="port" label="端口" rules={[{ required: true }]}><InputNumber min={1} max={65535} /></Form.Item>
          <Form.Item name="username" label="SSH 用户" rules={[{ required: true }]}><Input /></Form.Item>
          <Form.Item name="host_key_fingerprint" label="主机 SHA256 指纹" rules={[{ required: true }]}><Input placeholder="SHA256:…" /></Form.Item>
          <Form.Item name="private_key" label="SSH 私钥" rules={[{ required: editing === 'new' }]}>
            <Input.TextArea rows={4} autoComplete="off" spellCheck={false} placeholder={editing === 'new' ? undefined : '留空保留已保存的凭据'} />
          </Form.Item>
          <Form.Item name="passphrase" label="私钥口令"><Input.Password autoComplete="new-password" /></Form.Item>
          <Button htmlType="submit" type="primary" loading={save.pending}>保存</Button>
        </Form>
      </Modal>
    </Card>
  );
}
