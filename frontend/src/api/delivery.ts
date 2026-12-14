import type { Page } from '../types/api';
import type {
  BuildConfig, Environment, EnvironmentConfig, InitializeProject, Iteration, IterationInput,
  Member, Project, ProjectType, Server, ServerInput,
} from '../types/delivery';
import { request } from './client';

const page = (number = 1, size = 20) => ({ page: number, page_size: size });

export const delivery = {
  projects: (number: number) => request<Page<Project>>('/projects', { query: page(number) }),
  project: (id: string) => request<Project>(`/projects/${id}`),
  importProject: (repository_url: string) =>
    request<Project>('/projects', { method: 'POST', body: { repository_url } }),
  updateProject: (id: string, body: { project_type: ProjectType; build_config: BuildConfig }) =>
    request<Project>(`/projects/${id}`, { method: 'PUT', body }),
  initialize: (id: string, body: InitializeProject) =>
    request<Project>(`/projects/${id}/initialize`, { method: 'POST', body }),
  environments: (id: string) => request<Environment[]>(`/projects/${id}/environments`),
  updateEnvironment: (id: string, body: EnvironmentConfig) =>
    request<Environment>(`/environments/${id}`, { method: 'PUT', body }),
  iterations: (id: string, number: number) =>
    request<Page<Iteration>>(`/projects/${id}/iterations`, { query: page(number) }),
  createIteration: (id: string, body: IterationInput) =>
    request<Iteration>(`/projects/${id}/iterations`, { method: 'POST', body }),
  activate: (id: string) => request<Iteration>(`/iterations/${id}/activate`, { method: 'POST' }),
  servers: (number: number, size?: number) => request<Page<Server>>('/servers', { query: page(number, size) }),
  saveServer: (body: ServerInput, id?: string) =>
    id ? request<Server>(`/servers/${id}`, { method: 'PUT', body })
      : request<Server>('/servers', { method: 'POST', body }),
  testServer: (id: string) => request<void>(`/servers/${id}/test`, { method: 'POST' }),
  members: (id: string, number: number) =>
    request<Page<Member>>(`/projects/${id}/members`, { query: page(number) }),
  addMember: (id: string, user_id: string) =>
    request<void>(`/projects/${id}/members`, { method: 'POST', body: { user_id } }),
  removeMember: (id: string, userId: string) =>
    request<void>(`/projects/${id}/members/${userId}`, { method: 'DELETE' }),
};
