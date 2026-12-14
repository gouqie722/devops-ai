import { useQuery } from '@tanstack/react-query';
import { Alert, Badge, Card, Descriptions, Space, Tag, Typography } from 'antd';
import { getHealth } from '../api/health';
import { errorMessage } from '../api/client';
import { queryKeys } from '../api/queryKeys';
import { useAuthStore } from '../stores/auth';
import type { ComponentStatus } from '../types/api';
import { ROLE_LABELS } from '../utils/labels';

function ComponentBadge({ status }: { status: ComponentStatus }) {
  return status === 'ok' ? (
    <Badge status="success" text="正常" />
  ) : (
    <Badge status="error" text="异常" />
  );
}

function HealthCard() {
  const healthQuery = useQuery({
    queryKey: queryKeys.health,
    queryFn: getHealth,
    refetchInterval: 30_000,
  });
  const health = healthQuery.data;

  return (
    <Card
      title="系统健康状态"
      loading={healthQuery.isPending}
      extra={
        health &&
        (health.status === 'ok' ? (
          <Tag color="success">运行正常</Tag>
        ) : (
          <Tag color="error">服务降级（degraded）</Tag>
        ))
      }
    >
      {healthQuery.isError && (
        <Alert type="error" showIcon message={errorMessage(healthQuery.error, '无法获取健康状态')} />
      )}
      {health && (
        <Descriptions column={1} size="small">
          <Descriptions.Item label="数据库（PostgreSQL）">
            <ComponentBadge status={health.components.database} />
          </Descriptions.Item>
          <Descriptions.Item label="Redis">
            <ComponentBadge status={health.components.redis} />
          </Descriptions.Item>
          <Descriptions.Item label="版本">{health.version}</Descriptions.Item>
        </Descriptions>
      )}
    </Card>
  );
}

export function DashboardPage() {
  const user = useAuthStore((state) => state.user);

  return (
    <Space direction="vertical" size="large" style={{ width: '100%' }}>
      <Card>
        <Typography.Title level={4} style={{ margin: 0 }}>
          欢迎，{user?.username}
        </Typography.Title>
        {user && (
          <Typography.Text type="secondary">当前角色：{ROLE_LABELS[user.role]}</Typography.Text>
        )}
      </Card>
      <HealthCard />
    </Space>
  );
}
