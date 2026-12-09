import { LockOutlined, UserOutlined } from '@ant-design/icons';
import { useQueryClient } from '@tanstack/react-query';
import { Alert, Button, Card, Form, Input, Typography } from 'antd';
import { useState } from 'react';
import { useLocation, useNavigate, type Location } from 'react-router';
import { login } from '../api/auth';
import { ApiError, errorMessage } from '../api/client';
import { useAsyncAction } from '../hooks/useAsyncAction';
import { useAuthStore } from '../stores/auth';
import type { LoginRequest } from '../types/api';

interface LoginLocationState {
  from?: Location;
}

// 只允许跳回站内路径，避免开放重定向。
function resolveRedirect(state: unknown): string {
  const from = (state as LoginLocationState | null)?.from;
  if (!from || typeof from.pathname !== 'string') return '/';
  const target = `${from.pathname}${from.search ?? ''}${from.hash ?? ''}`;
  if (!target.startsWith('/') || target.startsWith('//') || target.startsWith('/login')) {
    return '/';
  }
  return target;
}

export function LoginPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const queryClient = useQueryClient();
  const setUser = useAuthStore((state) => state.setUser);
  const [error, setError] = useState<string | null>(null);
  const { run, pending } = useAsyncAction(login);

  const onFinish = async (values: LoginRequest) => {
    setError(null);
    try {
      const { user } = await run({ username: values.username.trim(), password: values.password });
      queryClient.clear();
      setUser(user);
      navigate(resolveRedirect(location.state), { replace: true });
    } catch (err) {
      if (err instanceof ApiError && err.code === 'INVALID_CREDENTIALS') {
        setError('用户名或密码错误');
      } else {
        setError(errorMessage(err, '登录失败，请稍后重试'));
      }
    }
  };

  return (
    <div
      style={{
        minHeight: '100vh',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        background: '#f0f2f5',
      }}
    >
      <Card style={{ width: 380 }}>
        <Typography.Title level={3} style={{ textAlign: 'center', marginBottom: 24 }}>
          DevOps AI
        </Typography.Title>
        {error && (
          <Alert type="error" showIcon message={error} style={{ marginBottom: 16 }} />
        )}
        <Form<LoginRequest> layout="vertical" onFinish={onFinish} requiredMark={false}>
          <Form.Item
            label="用户名"
            name="username"
            rules={[{ required: true, whitespace: true, message: '请输入用户名' }]}
          >
            <Input prefix={<UserOutlined />} autoComplete="username" placeholder="用户名" />
          </Form.Item>
          <Form.Item label="密码" name="password" rules={[{ required: true, message: '请输入密码' }]}>
            <Input.Password
              prefix={<LockOutlined />}
              autoComplete="current-password"
              placeholder="密码"
            />
          </Form.Item>
          <Button type="primary" htmlType="submit" block loading={pending}>
            登录
          </Button>
        </Form>
      </Card>
    </div>
  );
}
