import type { Task, TaskDetail } from '../types/delivery';
import { API_BASE, request } from './client';

const taskPath = (id: string) => '/tasks/' + encodeURIComponent(id);

export function tasks(query: { page: number; page_size: number; project_id?: string }) {
  return request<{ items: Task[]; total: number }>('/tasks', { query });
}

export function task(id: string) {
  return request<TaskDetail>(taskPath(id));
}

export function cancelTask(id: string) {
  return request<unknown>(taskPath(id) + '/cancel', { method: 'POST' });
}

export function taskEventsUrl(id: string) {
  return API_BASE + taskPath(id) + '/events';
}
