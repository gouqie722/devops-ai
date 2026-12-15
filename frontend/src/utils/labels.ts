import type { GitLabTestResultCode, Role } from '../types/api';
import type { DeploymentStatus, IterationStatus, OperationType, TaskKind } from '../types/delivery';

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

export const ITERATION_STATUS_LABELS: Record<IterationStatus, string> = {
  DEVELOPING: '开发中', WAITING_TEST: '待测试', TESTING: '测试中',
  ACCEPTANCE: '验收中', RELEASED: '已上线', CANCELED: '已取消',
};

export const DEPLOYMENT_STATUS_LABELS: Record<DeploymentStatus, string> = {
  AWAITING_APPROVAL: '待审批', PENDING: '排队中', WAITING_MERGE: '等待合并', DEPLOYING: '部署中',
  SUCCESS: '成功', FAILED: '失败', UNKNOWN: '结果未知', REJECTED: '已拒绝', SUPERSEDED: '已作废', CANCELED: '已取消',
};

export const TASK_STATUS_LABELS: Record<string, string> = {
  PENDING: '等待中', QUEUED: '已排队', RUNNING: '运行中', CANCELING: '取消中',
  SUCCESS: '成功', FAILED: '失败', CANCELED: '已取消', UNKNOWN: '结果未知',
};

export const TASK_KIND_LABELS: Record<TaskKind, string> = {
  DEV: 'DEV 构建部署', PROMOTE: '晋级部署', DEPLOY: '部署',
};

export const OPERATION_LABELS: Record<OperationType, string> = { NORMAL: '上线', ROLLBACK: '回滚' };

export const ACTION_LABELS: Record<string, string> = {
  activate: '启用',
  deploy_dev: '部署到 DEV',
  complete_development: '开发完成',
  return_to_development: '退回开发',
  retry_test: '重试 TEST 部署',
  retry_uat: '重试 UAT 部署',
  retry_prod: '重试生产部署',
  pass_test: '测试通过',
  reject_test: '测试不通过',
  pass_acceptance: '验收通过',
  reject_acceptance: '验收不通过',
  request_release: '申请上线',
  approve_release: '审批通过',
  cancel: '取消迭代',
  create_fix: '创建修复迭代',
};

/** 未知状态码原样显示。 */
export function labelOf(labels: Record<string, string>, value: string | null | undefined): string {
  if (!value) return '—';
  return labels[value] ?? value;
}