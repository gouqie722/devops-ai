import { useQuery } from '@tanstack/react-query';
import { Button, Result, Spin } from 'antd';
import { Navigate, Outlet, useLocation } from 'react-router';
import { getMe } from '../api/auth';
import { ApiError, errorMessage } from '../api/client';
import { queryKeys } from '../api/queryKeys';
import { useAuthStore } from '../stores/auth';

// 启动时调用 /auth/me 确认会话；401 时由 API 客户端清除用户，这里跳转登录页。
export function RequireAuth() {
  const location = useLocation();
  const status = useAuthStore((state) => state.status);
  const setUser = useAuthStore((state) => state.setUser);

  const meQuery = useQuery({
    queryKey: queryKeys.me,
    queryFn: async () => {
      const user = await getMe();
      setUser(user);
      return user;
    },
    enabled: status === 'unknown',
    retry: false,
    staleTime: Infinity,
  });

  if (status === 'anonymous') {
    return <Navigate to="/login" replace state={{ from: location }} />;
  }

  if (status === 'unknown') {
    if (meQuery.isError && !(meQuery.error instanceof ApiError && meQuery.error.status === 401)) {
      return (
        <Result
          status="error"
          title="无法获取登录状态"
          subTitle={errorMessage(meQuery.error)}
          extra={
            <Button type="primary" onClick={() => void meQuery.refetch()}>
              重试
            </Button>
          }
        />
      );
    }
    return (
      <div style={{ display: 'flex', justifyContent: 'center', padding: 96 }}>
        <Spin size="large" tip="加载中…">
          <div style={{ width: 120, height: 60 }} />
        </Spin>
      </div>
    );
  }

  return <Outlet />;
}
