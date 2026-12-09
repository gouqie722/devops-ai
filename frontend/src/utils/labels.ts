import type { GitLabTestResultCode, Role } from '../types/api';

export const ROLE_LABELS: Record<Role, string> = {
  ADMIN: '管理员',
  DEVELOPER: '开发人员',
  VIEWER: '只读用户',
};

export const ROLE_OPTIONS = (Object.keys(ROLE_LABELS) as Role[]).map((role) => ({
  value: role,
  label: ROLE_LABELS[role],
}));

export const GITLAB_TEST_RESULT_LABELS: Record<GitLabTestResultCode, string> = {
  SUCCESS: '连接成功',
  INVALID_TOKEN: 'Token 无效或已过期',
  INSUFFICIENT_PERMISSION: '权限不足',
  NETWORK_ERROR: '网络错误',
  TIMEOUT: '连接超时',
  TLS_ERROR: 'TLS 证书校验失败',
  UNEXPECTED_RESPONSE: 'GitLab 响应异常',
};

export function gitlabResultLabel(code: string | null | undefined): string {
  if (!code) return '未测试';
  return GITLAB_TEST_RESULT_LABELS[code as GitLabTestResultCode] ?? code;
}
