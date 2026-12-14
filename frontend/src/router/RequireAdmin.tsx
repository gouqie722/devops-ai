import { Outlet } from 'react-router';
import { ForbiddenPage } from '../pages/ForbiddenPage';
import { useAuthStore } from '../stores/auth';

// 前端仅做展示层拦截，真正的授权由服务端在每个请求中校验。
export function RequireAdmin() {
  const role = useAuthStore((state) => state.user?.role);
  if (role !== 'ADMIN') {
    return <ForbiddenPage />;
  }
  return <Outlet />;
}
