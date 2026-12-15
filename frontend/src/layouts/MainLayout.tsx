import {
  AuditOutlined, CloudServerOutlined, DashboardOutlined, FolderOutlined, LogoutOutlined, SettingOutlined,
  UnorderedListOutlined,
} from '@ant-design/icons';
import { useQueryClient } from '@tanstack/react-query';
import { App, Button, Layout, Menu, Space, Tag, Typography, type MenuProps } from 'antd';
import { Outlet, useLocation, useNavigate } from 'react-router';
import { logout } from '../api/auth';
import { errorMessage } from '../api/client';
import { useAsyncAction } from '../hooks/useAsyncAction';
import { useAuthStore } from '../stores/auth';
import { ROLE_LABELS } from '../utils/labels';

const { Header, Sider, Content } = Layout;

export function MainLayout() {
  const navigate = useNavigate();
  const location = useLocation();
  const queryClient = useQueryClient();
  const { message } = App.useApp();
  const user = useAuthStore((state) => state.user);
  const clearUser = useAuthStore((state) => state.clearUser);
  const { run: runLogout, pending: loggingOut } = useAsyncAction(logout);

  // 导航只包含已实现的页面；系统设置仅管理员可见。
  const items: MenuProps['items'] = [
    { key: '/', icon: <DashboardOutlined />, label: '工作台' },
    { key: '/projects', icon: <FolderOutlined />, label: '项目' },
    { key: '/tasks', icon: <UnorderedListOutlined />, label: '任务中心' },
    ...(user?.role === 'ADMIN'
      ? [
          { key: '/approvals', icon: <AuditOutlined />, label: '生产审批' },
          { key: '/servers', icon: <CloudServerOutlined />, label: '服务器管理' },
          { key: '/settings', icon: <SettingOutlined />, label: '系统设置' },
        ]
      : []),
  ];
  const selectedKey = '/' + (location.pathname.split('/')[1] ?? '');

  const onLogout = async () => {
    try {
      await runLogout();
    } catch (err) {
      message.error(errorMessage(err, '退出登录失败'));
      return;
    }
    queryClient.clear();
    clearUser();
    navigate('/login', { replace: true });
  };

  return (
    <Layout style={{ minHeight: '100vh' }}>
      <Sider width={208} theme="dark">
        <div
          style={{
            height: 64,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            color: '#fff',
            fontSize: 18,
            fontWeight: 600,
          }}
        >
          DevOps AI
        </div>
        <Menu
          theme="dark"
          mode="inline"
          selectedKeys={[selectedKey]}
          items={items}
          onClick={({ key }) => navigate(key)}
        />
      </Sider>
      <Layout>
        <Header
          style={{
            background: '#fff',
            padding: '0 24px',
            display: 'flex',
            justifyContent: 'flex-end',
            alignItems: 'center',
          }}
        >
          <Space size="middle">
            <Typography.Text strong data-testid="current-username">
              {user?.username}
            </Typography.Text>
            {user && <Tag color="blue">{ROLE_LABELS[user.role]}</Tag>}
            <Button icon={<LogoutOutlined />} onClick={() => void onLogout()} loading={loggingOut}>
              退出登录
            </Button>
          </Space>
        </Header>
        <Content style={{ margin: 24 }}>
          <Outlet />
        </Content>
      </Layout>
    </Layout>
  );
}
