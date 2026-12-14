// 与 docs/API.md「Phase 1 接口」保持一致的类型定义。

export type Role = 'ADMIN' | 'DEVELOPER' | 'VIEWER';

export interface User {
  id: string;
  username: string;
  role: Role;
  enabled: boolean;
  created_at: string;
  updated_at: string;
}

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

export interface ApiErrorBody {
  code: string;
  message: string;
  trace_id?: string;
  details?: { loc: (string | number)[]; msg: string }[];
}

export type ComponentStatus = 'ok' | 'error';

export interface HealthResponse {
  status: 'ok' | 'degraded';
  components: {
    database: ComponentStatus;
    redis: ComponentStatus;
  };
  version: string;
}

export interface LoginRequest {
  username: string;
  password: string;
}

export interface LoginResponse {
  user: User;
}

export interface CreateUserRequest {
  username: string;
  password: string;
  role: Role;
}

export interface UpdateUserRequest {
  role?: Role;
  enabled?: boolean;
  password?: string;
}

export type GitLabTestResultCode =
  | 'SUCCESS'
  | 'INVALID_TOKEN'
  | 'INSUFFICIENT_PERMISSION'
  | 'NETWORK_ERROR'
  | 'TIMEOUT'
  | 'TLS_ERROR'
  | 'UNEXPECTED_RESPONSE';

export interface GitLabSettings {
  base_url: string;
  configured: boolean;
  token_hint: string | null;
  last_test_at: string | null;
  last_test_result: GitLabTestResultCode | null;
  updated_by: string | null;
  updated_at: string | null;
}

export interface GitLabTestResponse {
  success: boolean;
  result: GitLabTestResultCode;
  message: string;
  gitlab_username?: string | null;
  tested_at: string;
}
