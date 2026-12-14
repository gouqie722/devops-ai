// React Query 缓存键集中定义；缓存键中不得包含任何令牌或密码。
export const queryKeys = {
  me: ['auth', 'me'] as const,
  health: ['health'] as const,
  users: (page: number, pageSize: number) => ['users', page, pageSize] as const,
  usersAll: ['users'] as const,
  gitlabSettings: ['settings', 'gitlab'] as const,
};
