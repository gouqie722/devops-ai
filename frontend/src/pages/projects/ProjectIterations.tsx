import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Alert, Button, Card, Form, Input, Modal, Select, Space, Table, Tag } from 'antd';
import { Link } from 'react-router';
import { delivery } from '../../api/delivery';
import { errorMessage } from '../../api/client';
import type { Iteration, IterationInput } from '../../types/delivery';
import { ITERATION_STATUS_LABELS } from '../../utils/labels';

export type Submit = (request: () => Promise<unknown>, success?: string) => Promise<boolean>;

export function ProjectIterations({ id, writable, submit, pending }: {
  id: string; writable: boolean; submit: Submit; pending: boolean;
}) {
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState(false);
  const [form] = Form.useForm<IterationInput>();
  const type = Form.useWatch('type', form);
  const rows = useQuery({ queryKey: ['project', id, 'iterations', page], queryFn: () => delivery.iterations(id, page) });

  const create = async (values: IterationInput) => {
    if (await submit(() => delivery.createIteration(id, values), '迭代已创建')) {
      setOpen(false);
      setPage(1);
    }
  };

  return (
    <Card title="迭代" extra={writable && <Button type="primary" onClick={() => setOpen(true)}>创建迭代</Button>}>
      {rows.error && <Alert type="error" showIcon message={errorMessage(rows.error)} />}
      <Table<Iteration> rowKey="id" loading={rows.isPending} dataSource={rows.data?.items}
        pagination={{ current: page, total: rows.data?.total, pageSize: 20, onChange: setPage, showSizeChanger: false }}
        columns={[
          { title: '名称', dataIndex: 'name' },
          { title: '版本', dataIndex: 'version' },
          { title: '类型', dataIndex: 'type' },
          { title: '状态', render: (_, row) => <Tag>{ITERATION_STATUS_LABELS[row.status]}</Tag> },
          { title: '发布通道', render: (_, row) => row.has_channel ? '已占用' : row.status === 'DEVELOPING' ? '等待发布通道' : '—' },
          { title: '操作', render: (_, row) => <Space>
            <Link to={`/iterations/${row.id}`}>详情</Link>
            {row.allowed_actions.includes('activate') &&
              <Button loading={pending} onClick={() => void submit(() => delivery.activate(row.id), '已占用发布通道')}>启用</Button>}
          </Space> },
        ]}
        expandable={{ expandedRowRender: (row) => <div>
          <div>迭代 ID {row.id}</div>
          {row.description && <div>{row.description}</div>}
          {row.source_iteration_id && <div>原迭代 {row.source_iteration_id}</div>}
          {row.fix_reason && <div>修复原因 {row.fix_reason}</div>}
        </div> }}
      />
      <Modal title="创建迭代" open={open} destroyOnHidden footer={null} onCancel={() => setOpen(false)}>
        <Form form={form} preserve={false} layout="vertical" initialValues={{ type: 'NORMAL' }} onFinish={create}>
          <Form.Item name="name" label="名称" rules={[{ required: true, whitespace: true }]}><Input maxLength={255} /></Form.Item>
          <Form.Item name="version" label="版本" rules={[{ required: true, whitespace: true }]}><Input maxLength={64} /></Form.Item>
          <Form.Item name="type" label="类型" rules={[{ required: true }]}>
            <Select options={[{ label: '常规迭代', value: 'NORMAL' }, { label: '修复迭代', value: 'FIX' }]} />
          </Form.Item>
          {type === 'FIX' && <>
            <Form.Item name="source_iteration_id" label="已上线原迭代 ID" rules={[{ required: true }]}><Input /></Form.Item>
            <Form.Item name="fix_reason" label="修复原因" rules={[{ required: true, whitespace: true }]}><Input.TextArea /></Form.Item>
          </>}
          <Form.Item name="description" label="描述"><Input.TextArea /></Form.Item>
          <Button type="primary" loading={pending} htmlType="submit">创建</Button>
        </Form>
      </Modal>
    </Card>
  );
}
