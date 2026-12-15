import type { Page } from '../types/api';
import type {
  ArtifactManifest, BuildConfig, BuildRecord, Deployment, Environment, EnvironmentConfig, InitializeProject,
  Iteration, IterationInput, Member, MergeRequest, PendingApproval, Project, ProjectType, Server, ServerInput,
  StageResult, Task,
} from '../types/delivery';
import { request } from './client';

const page = (number = 1, size = 20) => ({ page: number, page_size: size });
const seg = encodeURIComponent;

export const delivery = {
  projects: (number: number, size?: number) => request<Page<Project>>('/projects', { query: page(number, size) }),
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
  iteration: (id: string) => request<Iteration>(`/iterations/${seg(id)}`),
  /** 迭代阶段动作，path 如 `complete-development`、`pass-test`。 */
  iterationAction: (id: string, path: string, body?: { reason: string }) =>
    request<StageResult>(`/iterations/${seg(id)}/${path}`, { method: 'POST', body }),
  deployDev: (id: string) => request<Task>(`/iterations/${seg(id)}/deployments`, { method: 'POST' }),
  iterationDeployments: (id: string) => request<Deployment[]>(`/iterations/${seg(id)}/deployments`),
  deployment: (id: string) => request<Deployment>(`/deployments/${seg(id)}`),
  retryDeployment: (id: string) => request<StageResult>(`/deployments/${seg(id)}/retry`, { method: 'POST' }),
  approve: (id: string) => request<unknown>(`/deployments/${seg(id)}/approve`, { method: 'POST' }),
  rejectApproval: (id: string, reason: string) =>
    request<unknown>(`/deployments/${seg(id)}/reject`, { method: 'POST', body: { reason } }),
  approvals: (projectId?: string) => request<PendingApproval[]>('/approvals', { query: { project_id: projectId } }),
  mergeRequest: (id: string) => request<MergeRequest>(`/merge-requests/${seg(id)}`),
  mergeNow: (id: string) => request<unknown>(`/merge-requests/${seg(id)}/merge`, { method: 'POST' }),
  environmentDeployments: (id: string) => request<Deployment[]>(`/environments/${seg(id)}/deployments`),
  rollback: (envId: string, body: { artifact_id: string; reason: string }) =>
    request<unknown>(`/environments/${seg(envId)}/rollback`, { method: 'POST', body }),
  reconcile: (projectId: string, body: { confirm: true; reason: string }) =>
    request<Project>(`/projects/${seg(projectId)}/reconcile`, { method: 'POST', body }),
  builds: (projectId: string) => request<BuildRecord[]>(`/projects/${seg(projectId)}/builds`),
  artifacts: (projectId: string) => request<ArtifactManifest[]>(`/projects/${seg(projectId)}/artifacts`),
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
