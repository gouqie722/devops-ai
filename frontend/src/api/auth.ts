import type { LoginRequest, LoginResponse, User } from '../types/api';
import { request } from './client';

export function login(payload: LoginRequest): Promise<LoginResponse> {
  return request<LoginResponse>('/auth/login', { method: 'POST', body: payload });
}

export function logout(): Promise<void> {
  return request<void>('/auth/logout', { method: 'POST' });
}

export function getMe(): Promise<User> {
  return request<User>('/auth/me');
}
