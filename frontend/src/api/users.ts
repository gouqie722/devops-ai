import type { CreateUserRequest, Page, UpdateUserRequest, User } from '../types/api';
import { request } from './client';

export function listUsers(page: number, pageSize: number): Promise<Page<User>> {
  return request<Page<User>>('/users', { query: { page, page_size: pageSize } });
}

export function createUser(payload: CreateUserRequest): Promise<User> {
  return request<User>('/users', { method: 'POST', body: payload });
}

export function updateUser(id: string, payload: UpdateUserRequest): Promise<User> {
  return request<User>(`/users/${encodeURIComponent(id)}`, { method: 'PUT', body: payload });
}
