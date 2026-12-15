export type ProjectType = 'STATIC' | 'PYTHON' | 'JAVA' | 'NODE';
export type EnvName = 'DEV' | 'TEST' | 'UAT' | 'PROD';

export interface BuildConfig {
  workdir?: string;
  image: string;
  install_command?: string;
  test_command?: string;
  build_command: string;
  artifact_path: string;
  timeout_seconds?: number;
  cpu_limit?: number;
  memory_mb?: number;
}

export interface Branch {
  environment: EnvName;
  name: string;
  head: string | null;
  protected: boolean;
  safe: boolean;
}

export interface Project {
  id: string;
  repository_url: string;
  name: string;
  description: string | null;
  default_branch: string | null;
  project_type: ProjectType | null;
  build_config: BuildConfig | null;
  repository_checks: { branches: Branch[]; issues: string[] } | null;
  readiness_status: 'PENDING' | 'READY' | 'BLOCKED';
  blocked_reason: string | null;
  release_baseline_sha: string | null;
  current_production_commit_sha: string | null;
  current_production_artifact_id: string | null;
  active_iteration_id: string | null;
  gitlab_hook_id: number | null;
}

export interface InitializeProject {
  confirm?: boolean;
  create_missing_branches?: boolean;
  configure_webhook?: boolean;
  baseline_sha?: string;
  baseline_mode?: 'NEW_PROJECT' | 'VERIFIED_PRODUCTION';
}

export interface EnvironmentConfig {
  server_id: string;
  deploy_path: string;
  health_url: string;
  runtime_config: {
    adapter: ProjectType;
    entrypoint?: string;
    port?: number;
    service_name?: string;
    external_config_ref?: string;
  };
}

export interface Environment {
  id: string;
  name: EnvName;
  branch_name: string;
  server_id: string | null;
  deploy_path: string | null;
  health_url: string | null;
  runtime_config: EnvironmentConfig['runtime_config'] | null;
  current_commit_sha: string | null;
  current_artifact_id: string | null;
}

export interface Server {
  id: string;
  name: string;
  host: string;
  port: number;
  username: string;
  host_key_fingerprint: string;
}

export type ServerInput = Omit<Server, 'id'> & { private_key?: string; passphrase?: string };

export type IterationStatus = 'DEVELOPING' | 'WAITING_TEST' | 'TESTING' | 'ACCEPTANCE' | 'RELEASED' | 'CANCELED';

export interface IterationInput {
  name: string;
  version: string;
  type: 'NORMAL' | 'FIX';
  description?: string;
  source_iteration_id?: string;
  fix_reason?: string;
}

export type DeploymentStatus =
  | 'AWAITING_APPROVAL' | 'PENDING' | 'WAITING_MERGE' | 'DEPLOYING' | 'SUCCESS'
  | 'FAILED' | 'UNKNOWN' | 'REJECTED' | 'SUPERSEDED' | 'CANCELED';

export type OperationType = 'NORMAL' | 'ROLLBACK';

export interface Approval {
  id: string;
  operation_type: OperationType;
  status: 'PENDING' | 'APPROVED' | 'REJECTED' | 'INVALIDATED';
  requested_by: string;
  approved_by: string | null;
  candidate_revision: number | null;
  artifact_id: string | null;
  expected_commit_sha: string | null;
  production_baseline_sha: string | null;
  production_artifact_id: string | null;
  expires_at: string | null;
  decided_at: string | null;
  reason: string | null;
}

export interface Deployment {
  id: string;
  project_id: string;
  iteration_id: string | null;
  environment_id: string;
  environment: EnvName;
  operation_type: OperationType;
  status: DeploymentStatus;
  candidate_revision: number | null;
  artifact_id: string | null;
  previous_artifact_id: string | null;
  expected_commit_sha: string | null;
  requested_by: string;
  reason: string | null;
  error_code: string | null;
  recovery_result: string | null;
  created_at: string;
  updated_at: string;
  task_id: string | null;
  merge_request_id: string | null;
  approval: Approval | null;
}

export interface PendingApproval extends Deployment {
  project_name: string;
  iteration_name: string | null;
  iteration_version: string | null;
  allowed_actions: string[];
}

export interface Stage {
  environment: EnvName;
  branch: string;
  current_artifact_id: string | null;
  current_commit_sha: string | null;
  deployment: Deployment | null;
}

export interface Validation {
  id: string;
  stage: 'TEST' | 'ACCEPTANCE';
  result: 'PASSED' | 'REJECTED';
  candidate_revision: number | null;
  commit_sha: string | null;
  artifact_id: string | null;
  confirmed_by: string;
  confirmed_at: string;
  reason: string | null;
}

export interface StageResult {
  iteration_id: string;
  iteration_status: IterationStatus;
  candidate_revision: number | null;
  deployment_id: string | null;
  deployment_status: DeploymentStatus | null;
  message: string | null;
}

export interface Iteration extends IterationInput {
  id: string;
  project_id: string;
  status: IterationStatus;
  has_channel: boolean;
  allowed_actions: string[];
  base_commit_sha: string | null;
  created_by: string;
  created_at: string;
  candidate_revision: number | null;
  candidate_commit_sha: string | null;
  candidate_artifact_id: string | null;
  released_commit_sha: string | null;
  released_artifact_id: string | null;
  released_at: string | null;
  stages: Stage[];
  validations: Validation[];
}

export interface MergeRequest {
  id: string;
  gitlab_url: string | null;
  status: string;
  source_branch: string;
  target_branch: string;
}

export type TaskKind = 'DEV' | 'PROMOTE' | 'DEPLOY';

export interface Task {
  id: string;
  project_id: string;
  iteration_id: string | null;
  deployment_id: string | null;
  kind: TaskKind;
  commit_sha: string;
  status: string;
  stage: string | null;
  trigger: string;
  attempts: number;
  error_code: string | null;
  artifact_id: string | null;
  created_at: string;
}

export interface TaskStep {
  name: string;
  status: string;
  at: string | null;
  started_at?: string | null;
}

export interface TaskDetail extends Task {
  build: { id: string; status: string; steps: TaskStep[] } | null;
  deployment: { id: string; attempt_id: string; status: string; recovery: string | null } | null;
}

export interface BuildRecord {
  id: string;
  task_id: string;
  status: string;
  commit_sha: string;
}

export interface ArtifactManifest {
  artifact_id: string;
  project_id: string;
  iteration_id: string | null;
  build_id: string;
  commit_sha: string;
  git_tree_sha: string | null;
  sha256: string;
  size: number;
  runtime: string | null;
  platform: string | null;
  created_at: string;
}

export interface Member {
  id: string;
  username: string;
}
