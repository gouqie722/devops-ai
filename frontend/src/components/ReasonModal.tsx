import { Button, Form, Input, Modal } from 'antd';

/** 需要填写原因的操作弹窗，原因必填且不超过 2000 字。 */
export function ReasonModal({ title, open, pending, onCancel, onSubmit }: {
  title: string;
  open: boolean;
  pending: boolean;
  onCancel: () => void;
  onSubmit: (reason: string) => unknown;
}) {
  return (
    <Modal title={title} open={open} destroyOnHidden footer={null} onCancel={onCancel}>
      <Form<{ reason: string }> layout="vertical" preserve={false} onFinish={({ reason }) => onSubmit(reason.trim())}>
        <Form.Item name="reason" label="原因" rules={[{ required: true, whitespace: true, message: '请填写原因' }]}>
          <Input.TextArea maxLength={2000} rows={4} />
        </Form.Item>
        <Button type="primary" htmlType="submit" loading={pending}>提交</Button>
      </Form>
    </Modal>
  );
}
