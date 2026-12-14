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

export interface Iteration extends IterationInput {
  id: string;
  status: IterationStatus;
  has_channel: boolean;
  allowed_actions: string[];
  base_commit_sha: string | null;
}

export interface Member {
  id: string;
  username: string;
}
