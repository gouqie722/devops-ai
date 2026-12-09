import type { GitLabSettings, GitLabTestResponse } from '../types/api';
import { request } from './client';

export function getGitLabSettings(): Promise<GitLabSettings> {
  return request<GitLabSettings>('/settings/gitlab');
}

export function saveGitLabToken(token: string): Promise<GitLabSettings> {
  return request<GitLabSettings>('/settings/gitlab', { method: 'PUT', body: { token } });
}

/** 传入 token 时测试本次输入；省略时测试已保存的 PAT。 */
export function testGitLabConnection(token?: string): Promise<GitLabTestResponse> {
  return request<GitLabTestResponse>('/settings/gitlab/test', {
    method: 'POST',
    body: token ? { token } : {},
  });
}

export function clearGitLabSettings(): Promise<void> {
  return request<void>('/settings/gitlab', { method: 'DELETE' });
}
