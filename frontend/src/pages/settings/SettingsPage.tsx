import { Card, Tabs } from 'antd';
import { GitLabSettingsTab } from './GitLabSettingsTab';
import { UserManagementTab } from './UserManagementTab';

export function SettingsPage() {
  return (
    <Card title="系统设置">
      <Tabs
        destroyOnHidden
        items={[
          { key: 'gitlab', label: 'GitLab', children: <GitLabSettingsTab /> },
          { key: 'users', label: '用户管理', children: <UserManagementTab /> },
        ]}
      />
    </Card>
  );
}
