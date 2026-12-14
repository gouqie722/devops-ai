# DevOps AI — MVP 工程开发规范（最终版 V1.0）

> 本文件是供 AI Coding Agent 直接生成工程的统一开发规范。它覆盖产品需求、业务规则、技术架构、数据库、API、开发顺序和验收标准。以本文件为准，不沿用此前已经废弃的迭代分支、自由发布策略、多类型 GitLab 凭据及复杂迭代状态机设计。
>
> 当前交付为设计规范，不代表已有可运行或经过验证的工程。实际 GitLab、SSH、Docker、LLM 服务需要用户提供可用环境和授权后才能完成真实集成验证。

## 1. 开发目标与执行要求

你是一名资深全栈工程师、Python 后端架构师、DevOps 工程师及 AI Agent 开发工程师。请在当前工作目录创建一个完整、可运行、可扩展的 AI CI/CD 自动化部署平台，项目名称为 `DevOps AI`，代码仓库目录建议为 `devops-ai`。

平台面向可信研发团队，采用统一的四环境分支发布流程。用户导入 GitLab 项目、创建迭代、确认各研发阶段、执行构建与远程部署，最终完成一次正式上线。AI Agent 提供自然语言对话、业务查询和人工确认后的部署申请能力。

核心自研模块：

1. **Pipeline Engine**：代码检出、容器构建、产物归档、SSH 部署、健康检查及回滚。
2. **Redis Worker**：任务生产、消费、确认、并发控制、异常恢复。
3. **Agent Engine**：模型适配、上下文、Tool Calling、工具执行、人工确认。

不使用 Jenkins、GitLab Runner、Celery、RQ、LangChain、LangGraph 等替代上述核心模块的框架。不要求重复实现 Git、Docker、SSH、HTTP、密码学等已有成熟基础能力。

### 1.1 范围与取舍

| 模块 | MVP 必须实现 | 后续扩展，不在本次实现 |
|---|---|---|
| GitLab 接入 | 单一 Personal Access Token、项目导入、分支查询、MR、Webhook | Group/Project Access Token、多凭据、多 GitLab 实例、OAuth |
| 迭代管理 | NORMAL/FIX、六种状态、人工阶段确认、一次上线 | 需求管理、跨项目迭代、迭代分支自动创建 |
| CI/CD | 固定四环境、顺序流水线、Docker 构建、SSH 部署、历史产物回滚 | DAG、动态环境、蓝绿/灰度部署、Kubernetes |
| 任务管理 | Redis Streams、自研 Worker、实时日志、可靠执行 | 分布式构建集群、复杂优先级调度 |
| AI Agent | 模型配置、会话、Tool Calling、查询、确认后申请部署 | 构建/部署失败自动 AI 分析、智能诊断、自动修复、AI 回滚、RAG、MCP、多 Agent |
| 权限 | 管理员、开发人员、只读用户、项目授权、生产审批 | 多租户、自定义角色、复杂审批编排 |

### 1.2 本版工程默认值（补充设计决策）

- GitLab 实例地址由服务端环境变量 `GITLAB_BASE_URL` 预先设置，设置页面只需要输入一个 Personal Access Token；项目创建时只填同一实例内的 HTTPS 仓库地址。
- 同一个项目可存在多个待开发迭代，但同一时间只有一个迭代拥有四环境发布通道。其他迭代可以在开发人员自己的工作分支中开发，不能提前进入环境分支。
- 为减少固定环境分支历史漂移，本版以 **Fast-forward 合并、环境晋级不 squash** 为默认受支持的 GitLab 合并规范。环境晋级后目标分支必须指向已经验证的源 Commit。GitLab 项目通常在项目级配置合并方法，因此导入时检查兼容性，不擅自修改现有仓库设置。不符合规范的仓库暂不允许正式发布，提示管理员调整；后续可扩展普通 merge commit 的等价源代码树校验及同步机制。
- 测试、验收通过后自动创建下一环境的受控合并部署申请；实际合并仍须满足 GitLab 审核规则。生产上线另有申请及审批，不自动越过审批。
- 生产回滚、取消迭代或外部异常修改造成分支与实际运行版本不一致时，阻断后续正常发布并进入项目待协调状态。MVP 提供管理员核验与协调入口，不自动重写历史或强制推送。

以上是为确保 MVP 有确定执行行为而补充的实现默认值；涉及核心业务变更时不得自行改写，需在项目文档中记录并由用户确认。

## 2. 技术栈

| 分类 | 技术选型 |
|---|---|
| 前端 | React、TypeScript、Vite、Ant Design、React Router |
| 前端状态 | TanStack Query（服务端状态）、Zustand（必要的客户端状态） |
| 日志界面 | 普通可滚动日志组件，必要时使用 xterm.js；不提供交互式远程 Shell |
| 后端 | Python 3.15、FastAPI、Uvicorn、Pydantic |
| Python 工程 | uv、pyproject.toml、uv.lock |
| 数据库 | MySQL 8（≥ 8.0.16，InnoDB、utf8mb4）、SQLAlchemy 2.x（async + asyncmy）、Alembic |
| 任务队列 | Redis Streams、redis-py，自研 Worker |
| 外部调用 | HTTPX、Git CLI、Docker SDK for Python、Paramiko |
| AI | OpenAI Python SDK，OpenAI 兼容 Chat Completions 接口 |
| 实时通信 | REST API + SSE |
| 部署 | Docker Compose（平台自身）、SSH/SFTP + Nginx + systemd（目标应用） |
| 测试 | pytest、Vitest、必要的 Playwright 端到端测试 |

开发环境：Windows + WSL2 + Docker。生产运行环境：Linux + Docker Compose。依赖版本选择稳定且相互兼容的版本，生成前后端锁定文件。不要将开发环境路径写死在代码中。

## 3. 系统架构

采用前后端分离的模块化单体架构，API Server 与 Worker 共享业务代码、分别运行。数据库是业务状态的最终依据，Redis 负责调度及实时事件。

```mermaid
flowchart TD
    UI[React 管理控制台] -->|REST / SSE| API[FastAPI]
    API --> SVC[共享业务 Service 与权限校验]
    API --> AG[Python Agent Engine]
    AG --> LLM[OpenAI 兼容模型]
    AG -->|受控工具| SVC
    SVC --> DB[(MySQL)]
    SVC --> GL[GitLab API]
    GL -->|Webhook| API
    SVC --> OUT[Outbox 投递器]
    OUT --> REDIS[(Redis Streams)]
    REDIS --> WORKER[自研 Python Worker]
    WORKER --> PIPE[Pipeline Engine]
    PIPE --> DOCKER[Docker 构建执行器]
    PIPE --> ART[不可变构建产物]
    PIPE --> SSH[SSH / SFTP 部署执行器]
    SSH --> DEV[DEV]
    SSH --> TEST[TEST]
    SSH --> UAT[UAT]
    SSH --> PROD[PROD]
    WORKER --> DB
    WORKER --> REDIS
```

职责：

- React：项目、迭代、环境、任务、审批、系统设置、Agent 对话及确认交互。
- FastAPI：身份认证、业务状态机、项目及迭代管理、GitLab 集成、部署申请、Webhook、Agent。
- Worker：执行耗时的合并协调、构建、部署、回滚和资源清理；不得绕过业务服务的准入条件。
- GitLab：代码仓库、分支、MR 与事件通知。不是本平台的流水线执行器。
- Docker：提供统一、多语言、临时隔离的构建环境；目标服务器不要求 Docker。
- MySQL：任务、迭代、环境、版本、审批、审计和 Agent 会话。
- Redis：任务消费组、事件流、临时信号，不作为正式发布状态的唯一存储。

API 不得在普通 HTTP 请求中同步执行完整构建或部署。异步操作返回任务或申请 ID。

## 4. 固定研发及发布规范

### 4.1 Git 分支与环境映射

| 固定 Git 分支 | 环境 | 用途 |
|---|---|---|
| `dev` | DEV | 开发集成和联调 |
| `test` | TEST | 功能及集成测试 |
| `uat` | UAT | 业务验收 |
| `master` | PROD | 正式生产 |

```text
开发人员自己的 feature / fix 工作分支
                  │ MR
                  ▼
         dev  ──→ DEV
          │ MR
          ▼
         test ──→ TEST
          │ MR
          ▼
         uat  ──→ UAT
          │ MR（生产审批后）
          ▼
         master → PROD
```

四个环境分支及映射由平台固定。**不创建、不绑定独立迭代分支。** 用户自行管理 feature、fix 等普通开发分支，平台不管理其命名及创建，不实现需求分支管理系统。

环境分支必须受保护，禁止普通开发人员直接 Push；通过 MR 修改代码。环境晋级严格为 dev→test→uat→master，不允许跨级合并或部署。

GitLab 保护规则必须真实配置，平台只能控制自身操作、拒绝不合法事件及后续发布，无法凭自身状态阻止具备 GitLab 权限的外部人员修改仓库。管理员必须检查 GitLab 权限设置和外部合并管理流程。

### 4.2 迭代与上线

- 一个项目绑定一个 GitLab 仓库，一个项目可创建多个迭代；同一仓库不重复导入。
- 迭代是一次上线的业务管理单位，不是 Git 分支，也不需要额外的发布单实体。
- 一个迭代允许多次 DEV 部署、测试及验收返工，但只允许一次成功的正式 PROD 上线。
- 成功上线后迭代永久锁定，不允许再次发布新代码。历史记录只读。
- 上线后发现代码问题，必须创建新的 FIX 迭代，不重新打开旧迭代。
- 生产回滚是独立运维恢复操作，恢复既有产物，不算新的业务上线，也不改变历史迭代已上线事实。
- 一个候选版本只构建一次；四环境晋级优先复用同一个不可变产物。代码或构建输入发生变化必须重新构建、重新验证。

### 4.3 发布通道占用

同一项目同一时间最多一个迭代拥有发布通道，通过数据库项目行锁/唯一约束或专用 reservation 表实现，不仅依赖 Redis 锁。

创建迭代时若发布通道空闲，可自动占用；若已有迭代占用，新迭代仍处于 DEVELOPING，但显示“等待发布通道”，不能合并到环境分支或触发部署。管理员或授权开发人员可在通道空闲时启用该迭代。

锁定的是整个项目发布流程，而不只是单个环境的部署执行时间。锁定期间，其他迭代只能在自己的工作分支开发，不得合入环境分支。

正常上线后，确认环境分支和实际运行版本符合发布基线要求，再释放通道。取消、回滚、外部异常修改或不确定部署结果时，保持阻断，直到管理员完成核验与协调。未产生环境变更的迭代取消后可直接释放通道。

## 5. GitLab 凭据管理（最终简化版）

### 5.1 功能边界

只支持一个全局 **Personal Access Token（PAT）**，不再实现通用凭据 CRUD、Token 类型选择、授权路径匹配、默认凭据优先级或项目级独立凭据绑定。

系统设置 → GitLab：

- 显示预配置的 GitLab 服务地址（只读，来自 `GITLAB_BASE_URL`）。
- 一个 Personal Access Token 密码输入框。
- 保存/替换 Token。
- 测试连接。
- 显示配置状态、脱敏标识、最近连接测试时间及结果。
- 管理员可清除配置；清除前阻止新的 GitLab 操作，并检查正在执行的关联任务。

首次配置前不能导入私有项目。已有项目统一引用该全局 GitLab 配置；更新 PAT 不需要修改每个项目。Group Access Token、Project Access Token、多凭据及多实例管理放到后续版本。

### 5.2 授权与安全

- 推荐使用专门的 GitLab 自动化服务账号创建 PAT，所需 Scope 通常为 `api`，并为账号授予实际仓库读取、MR 管理、允许合并受保护分支及 Webhook 管理等必要权限；具体能力需结合 GitLab 实例版本和项目保护配置验证。
- 使用统一 `GitLabClient`，REST API 通过 `PRIVATE-TOKEN` Header，Git HTTPS 通过受控的 `GIT_ASKPASS` 或 Credential Helper 临时认证。
- 禁止将 PAT 拼入仓库 URL、命令参数日志、Git 配置、前端持久化状态、Agent 上下文或构建容器。
- PAT 使用经过验证的可逆加密方案（如 AES-GCM）保存，主密钥通过环境变量或部署 secret 提供；禁止自制加密算法。
- 只允许管理员读配置元数据、写入、替换和清除 PAT。任何 API 不返回明文。连接测试不执行合并或修改仓库。
- 对输入的 HTTPS 仓库地址进行规范化并与预配置 GitLab 实例（scheme、host、port、可能的部署路径）匹配；不向其他域名或跨域重定向发送 Token。生产使用可信 TLS，不能关闭证书验证。
- 连接测试首先验证账号身份，例如 GitLab `/api/v4/user`，导入项目时另行验证目标项目访问权限。身份认证成功不代表具备合并或 Webhook 管理权限。
- PAT 失效、权限不足、网络错误需分别提示，不自动回退其他凭据。

### 5.3 数据与接口

使用单例表 `gitlab_settings`：`id`（固定单例主键）、`encrypted_pat`、`token_hint`、`last_test_at`、`last_test_result`、`updated_by`、`updated_at`。GitLab 地址可记录在配置快照中用于审计，但运行时信任服务端环境配置。

| Method | Path | 说明 |
|---|---|---|
| GET | `/api/v1/settings/gitlab` | 获取配置元数据（无明文 PAT） |
| PUT | `/api/v1/settings/gitlab` | 保存或替换 PAT |
| POST | `/api/v1/settings/gitlab/test` | 测试已保存或本次提供的 PAT |
| DELETE | `/api/v1/settings/gitlab` | 清除 PAT 配置 |

不创建 `gitlab_credentials` 多凭据表，不在 `projects` 表保存单独的 GitLab 凭据 ID。SSH 私钥及模型 API Key 由各自模块管理，不与 PAT 混用。

## 6. 项目管理

### 6.1 项目导入

前置条件：管理员已配置有效的全局 PAT。

创建项目页面只要求输入一个 GitLab HTTPS 仓库地址，例如 `https://gitlab.example.com/team/webapp.git`。

后端执行：

1. 校验 URL 属于预配置 GitLab 实例，规范化仓库路径。
2. 使用 PAT 通过 GitLab API 获取项目 ID、名称、描述、默认分支、HTTPS 地址及分支列表。
3. 检查是否已经导入。
4. 检查 dev、test、uat、master 是否存在，以及分支保护、合并方法和发布基线是否符合规范。
5. 通过根目录文件识别项目类型，生成推荐构建模板；识别失败时允许手动选择，不阻止导入。
6. 创建项目和四个环境配置记录；不在此时 Clone 整个仓库。
7. 提示完成构建配置、服务器配置、Webhook 及初始基线确认。

导入与可发布是两件事。项目可以导入成功但处于未就绪状态。缺失环境分支允许管理员明确确认后从初始 master/已验证生产基线创建；已有分支不自动覆盖。已有生产部署需要管理员核实实际运行版本，不能将 master HEAD 自动当作生产运行版本。全新项目尚无生产产物时，以管理员确认的初始 master Commit 作为初始基线。

### 6.2 项目配置

| 配置 | 内容 |
|---|---|
| 仓库元数据 | GitLab Project ID、HTTPS URL、名称、描述、默认分支 |
| 构建 | 项目类型、工作子目录、Docker 镜像、安装命令、可选测试命令、构建命令、产物路径、超时、CPU/内存限制 |
| 部署 | 部署适配器、运行入口、目标运行时要求 |
| 环境 | 固定四环境，各自服务器、目录、端口、环境配置、服务名称、健康检查 |
| 发布控制 | 当前占用迭代、项目就绪状态、维护阻断原因、生产基线 |

初版使用表单维护固定顺序构建配置，不提供自定义 YAML DSL 或复杂编排器。若仓库包含多应用，MVP 只选一个工作目录和一个可部署应用。环境变量和敏感配置不得写入构建产物。

## 7. 迭代管理与状态机

### 7.1 创建迭代

输入：所属项目、迭代名称、版本、类型（NORMAL / FIX）、描述。创建人从登录用户获取。FIX 额外必填关联的已上线问题迭代及修复原因。

创建后状态自动为 `DEVELOPING`。记录初始基线及发布通道占用情况。不创建任何 Git 分支，不要求填写 `branch_name`。

NORMAL 与 FIX 共用同一套状态机和发布流程。FIX 工作分支由开发人员自行从已核实的生产代码基线创建，平台不自动创建；不实现紧急跳过测试的通道。

### 7.2 六种迭代状态

| 枚举 | 中文 | 业务含义 |
|---|---|---|
| `DEVELOPING` | 开发中 | 允许当前占用迭代的 DEV 开发、构建、部署与联调 |
| `WAITING_TEST` | 待测试 | 已人工确认开发完成，等待 TEST 部署成功 |
| `TESTING` | 测试中 | TEST 已成功部署，正在测试或已通过测试、等待 UAT 部署 |
| `ACCEPTANCE` | 验收中 | UAT 已成功部署，正在验收或等待生产申请、审批及部署 |
| `RELEASED` | 已上线 | 生产部署成功并通过健康检查，永久关闭迭代新代码发布权限 |
| `CANCELED` | 已取消 | 迭代终止，不可重新开启 |

`RELEASED` 与 `CANCELED` 为终态。不要另外增加“已创建”“待验收”“待上线”“上线中”“已归档”等迭代主状态；它们由阶段确认、MR、审批、任务状态派生展示。

```mermaid
stateDiagram-v2
    [*] --> DEVELOPING
    DEVELOPING --> WAITING_TEST: 人工确认开发完成
    WAITING_TEST --> TESTING: TEST 部署及健康检查成功
    TESTING --> ACCEPTANCE: 测试通过后 UAT 部署及健康检查成功
    ACCEPTANCE --> RELEASED: 验收和审批通过后 PROD 部署及健康检查成功
    WAITING_TEST --> DEVELOPING: 撤销开发完成并退回开发
    TESTING --> DEVELOPING: 测试不通过
    ACCEPTANCE --> DEVELOPING: 验收不通过或变更候选版本
    DEVELOPING --> CANCELED: 取消
    WAITING_TEST --> CANCELED: 取消
    TESTING --> CANCELED: 取消
    ACCEPTANCE --> CANCELED: 取消
    RELEASED --> [*]
    CANCELED --> [*]
```

### 7.3 完整状态流转规则

| 当前状态 | 事件 | 先决条件及行为 | 下一状态 |
|---|---|---|---|
| DEVELOPING | DEV 部署成功 | 更新最新运行产物，允许再次开发部署 | DEVELOPING |
| DEVELOPING | 人工点击开发完成 | 占用通道、DEV 健康检查通过、无在途任务、dev HEAD 与当前成功产物对应；冻结候选版本并创建 TEST 晋级申请 | WAITING_TEST |
| WAITING_TEST | TEST 部署成功 | 本次任务对应有效候选版本，健康检查通过 | TESTING |
| WAITING_TEST | TEST 部署失败 | 保留候选版本，提供重试或退回开发 | WAITING_TEST |
| TESTING | 人工点击测试通过 | 当前 TEST 运行候选产物、无未决任务，记录测试确认，创建 UAT 晋级申请 | TESTING |
| TESTING | UAT 部署成功 | 当前候选版本未变，测试确认有效，健康检查通过 | ACCEPTANCE |
| TESTING | 测试不通过 | 记录原因、失效旧候选版本的后续确认 | DEVELOPING |
| ACCEPTANCE | 人工点击验收通过 | UAT 正在运行有效候选产物，记录验收确认 | ACCEPTANCE |
| ACCEPTANCE | 申请上线、审批 | 验收有效，审批绑定候选产物和生产基线；审批通过后执行 PROD 晋级 | ACCEPTANCE |
| ACCEPTANCE | 审批拒绝或部署失败 | 记录原因，按规则重新申请/重试 | ACCEPTANCE |
| ACCEPTANCE | 验收不通过 | 记录原因，失效确认和审批，回到 DEV 修复 | DEVELOPING |
| ACCEPTANCE | PROD 部署成功 | 经审批的精确候选产物激活并通过健康检查，事务中记录首次正式上线 | RELEASED |
| 非终态 | 管理员取消 | 无在途、未决或不确定任务；如已有环境变更则阻断通道等待协调 | CANCELED |

UAT 部署失败时仍为 TESTING。部署失败本身不改变迭代主状态。网络问题且产物未变可以核验后重试，不能在未知结果时盲目重复远程操作。

退回开发必须先终止/关闭不再有效的待合并、审批及排队任务；已有执行任务或远程结果未知时先核验。旧历史记录保留，通过候选版本代次（`candidate_revision`）标记失效，不删除历史。代码变化后，旧测试、验收、审批一律不能继承。所有人工确认绑定 iteration_id、candidate_revision、Commit SHA、Artifact ID、操作者和时间。

### 7.4 操作权限随状态变化

| 状态 | DEV | TEST | UAT | PROD |
|---|---|---|---|---|
| DEVELOPING | 允许 | 不允许 | 不允许 | 不允许 |
| WAITING_TEST | 不允许 | 执行/重试 | 不允许 | 不允许 |
| TESTING | 不允许 | 同一候选重试 | 测试通过后执行/重试 | 不允许 |
| ACCEPTANCE | 不允许 | 不允许 | 同一候选重试 | 验收及审批通过后执行/重试 |
| RELEASED / CANCELED | 不允许 | 不允许 | 不允许 | 不允许 |

对相同候选的重试也必须满足当前阶段、实际环境状态、无互斥任务及有效审批；若重新部署影响已经完成的验证，应撤销受影响的确认并重新确认。已上线迭代不允许新建构建、晋级或新代码部署，管理员的独立运维回滚不受此限制。

状态变化通过后端业务事件完成，不提供任意修改迭代状态的 CRUD 接口。Worker 成功事件与人工确认均应幂等处理。

## 8. GitLab 集成与环境晋级

### 8.1 GitLabClient

统一封装项目查询、文件读取、分支列表、Commit 查询、分支初始化、MR 创建/查询/合并、Webhook 配置/查询、Tag 创建、代码检出。通过统一错误类型处理认证失败、权限不足、冲突、限流、超时等情况。

开发人员的 feature/fix 工作分支由 GitLab 自行管理，不提供平台分支 CRUD。环境晋级 MR 由平台创建并关联当前迭代、候选版本、源/目标分支和预期 Commit。

### 8.2 DEV 触发

开发人员在 GitLab 创建 feature/fix→dev 的 MR，必须属于当前占用发布通道且处于 DEVELOPING 的迭代。MVP 不自动管理需求分支，也不尝试自动判断 MR 的业务需求归属；团队负责遵循此规则。

GitLab MR 合并事件到达后，平台验证项目、MR 已合并、目标为 dev、合并 Commit 和当前迭代状态，再记录 MR 与迭代关联，并创建 DEV 构建部署任务。对于没有活动迭代、非 DEVELOPING、绕过受保护分支的直接 Push 或其他异常变更，拒绝部署、记录审计并阻断发布等待管理员核验。

允许 DEV 在 DEVELOPING 内手动重新构建/部署当前已核验的 dev Commit，用于失败重试；不能手动指定任意分支部署。

多个 DEV 合并事件并发到达时，按项目/环境串行执行；若旧任务还未开始且已被新 Commit 替代，可明确标记为已取消/过时。不得让旧任务晚于更新版本激活，最终“开发完成”必须验证实际运行的版本等于当前 dev HEAD。

### 8.3 TEST / UAT / PROD 晋级

点击“开发完成”或“测试通过”时，创建持久化晋级申请和 Outbox 事件。生产在验收通过后单独点击“申请上线”，管理员审批通过后才创建/执行 master 晋级。

每次环境晋级执行：

1. 检查迭代状态、通道所有权、阶段确认及必要审批。
2. 读取冻结的候选 Commit、Artifact、构建输入和预期目标分支基线。
3. 查询当前源分支 HEAD 与预期源 Commit 是否一致，目标分支是否可 fast-forward、是否存在未经协调的变更。
4. 创建或复用对应 MR，固定源与目标分支，记录 MR IID 及预期 Commit；环境晋级禁用 squash、禁用删除固定源分支。
5. 等待 GitLab 自身的审核/检查要求满足，平台在允许时调用合并 API，带预期源 SHA 防止审批后代码被替换。
6. Webhook 或补偿查询确认真实合并结果；再次核验目标分支及合并后的 Commit 等于候选 Commit。
7. 验证产物及构建输入，创建部署任务，直接复用该候选产物。
8. Worker 执行部署与健康检查，按状态机更新进度。

GitLab MR 合并是外部副作用，不能依靠数据库事务撤销。创建或合并 MR 请求超时后先按记录、标识和 API 查询核实真实状态，避免重复创建或错误推进。

如果目标代码不一致、存在冲突、GitLab 未允许合并、源分支变化或候选产物不可用，停止晋级，记录原因。不能在 TEST、UAT 或 PROD 临时重新构建并继承原验收；需要退回 DEV 重新构建、验证和审批。无代码变化的合法重试应复用已经合并的 MR 和现有产物，不重复合并。

### 8.4 Webhook

统一入口：`POST /api/v1/webhooks/gitlab/{project_id}`。

- 每项目独立 Webhook Secret；使用安全随机值，服务端加密保存。检查 `X-Gitlab-Token` 等目标 GitLab 版本支持的认证字段，认证失败立即拒绝。
- 接收 MR 事件及用于检测异常分支修改的 Push 事件。以 MR 合并为正式部署触发源，Push 不再单独触发同一构建，避免重复执行。
- 校验项目 ID、事件类型、目标分支、MR IID、合并状态和 Commit；通过 GitLab API 二次确认。
- TEST/UAT/PROD 必须匹配平台预登记的晋级申请及有效阶段确认/审批，不能看到 master Push 就发布生产。
- 通过稳定事件标识及业务幂等键去重（例如 project_id、MR IID、实际合并 SHA、目标环境和候选代次）。事件接收后尽快持久化并返回，耗时操作交给 Worker。
- Webhook 丢失时通过待处理 MR 定期查询补偿，和 Webhook 共用同一幂等业务入口。
- 事件乱序或晚到时不推进过期候选版本；记录并重新核验分支和环境实际状态。

## 9. 版本一致性与生产基线

### 9.1 构建产物一致性

固定环境分支部署与一次构建、多环境发布并不天然等价。为使本 MVP 两者兼容，使用 fast-forward 晋级保持四环境对应同一候选 Commit，并验证构建输入一致。

DEV 成功构建后记录：完整 Commit SHA、Git Tree SHA、构建配置快照、构建镜像实际摘要、平台/架构、依赖锁定文件及其他有效构建输入摘要（`build_input_hash`）、Artifact ID、SHA-256、大小。构建过程不允许依赖环境分支名称或未纳入快照的 Git 元数据。镜像和依赖应尽可能锁定，输入哈希用于标识候选与配置，不承诺外部依赖的可复现性。

TEST/UAT/PROD 只复用已经验证的候选产物，不再从 HEAD 任意构建。环境配置使用运行时变量、外部配置文件或 Nginx 代理，例如前端使用相对路径 `/api` 或独立运行时配置。不得分别构建不同环境的前端包却宣称是同一产物。

```text
DEV:  dev 合并后的 commit C → Docker Build → Artifact A
TEST: dev → test，目标 commit C → 直接部署 A
UAT:  test → uat，目标 commit C → 直接部署 A
PROD: uat → master，目标 commit C → 审批后直接部署 A
```

### 9.2 正式发布与基线

保存 `current_production_artifact_id` 和 `current_production_commit_sha`，以实际成功激活、核验后的生产版本为准；不以 master HEAD 代替实际运行状态。另存经管理员核实的 `release_baseline_sha`，用于 Git 分支连续性校验。

正常情况下所有环境晋级结束后四个分支 HEAD 同为候选 C，生产成功后 C 成为下一迭代基线。正式上线前必须检查当前有效生产代码基线仍被候选版本继承，例如用 Git 祖先关系校验，并结合分支及产物实际状态。祖先关系不能证明业务逻辑未被覆盖，仍需测试。

生产审批绑定当前实际生产版本及基线；生产环境在审批后发生变化时旧审批失效。生产成功后由服务端记录唯一成功上线事实、上线时间及产物，生成 Git Tag（如 `v1.3.0`）；Tag 失败单独补偿，不得因此重复部署。Tag 已存在但指向不同 Commit 时提示人工协调，不自动覆盖。

### 9.3 失败、取消和回滚后的协调

- master 已合并但 PROD 部署失败：master 可能已经指向新候选而实际生产仍为旧版本。阻止其他迭代进入发布流程；先核验实际运行状态，在审批仍有效时重试同一产物。若要修改候选代码，必须先完成生产基线与分支协调，再回到 DEV。
- 迭代取消：如果 dev/test/uat 已包含取消迭代的代码，则不能简单释放通道并开始下一迭代。必须由管理员在 GitLab 中处理未发布代码，确保后续发布基线干净。
- 生产回滚：更新实际生产产物/Commit，保留原上线历史，阻断后续发布直到分支完成协调。原迭代仍为 RELEASED，后续代码修复需新建 FIX。
- 平台不自动 reset、force-push 或 revert 代码。提供待协调原因、各环境 HEAD、实际运行版本、管理员核验入口和审计记录。协调可能需要管理员在平台之外完成受控 Git 操作；这也是本 MVP 明确的人工边界。
- 恢复发布条件：不存在未决远程操作，四环境分支已对齐到一个经确认的共同基线，代码树与实际生产代码一致（若尚无生产版本则使用初始确认基线）。如共同基线是保持历史的恢复 Commit 而非原产物 Commit，应分别记录两者及树一致性证据，不篡改历史产物来源。管理员确认后才解除阻断。

## 10. 自研 Pipeline Engine

仅支持固定顺序步骤，不实现 DAG 和任意流水线 DSL。

### 10.1 BuildPipeline

```text
Checkout → Install → Test（可选） → Build → Package → Archive → Cleanup
```

- Checkout：通过 Git CLI 拉取确定 Commit，使用独立工作目录，不使用未固定的分支 HEAD。仓库凭据只供检出；将源码以无凭据、无敏感 Git 配置的方式交给构建容器。
- Install / Test / Build：同一个临时 Docker 构建容器或同一隔离工作空间内依次执行，确保依赖与构建结果共享；按步骤采集标准输出、退出码、耗时。
- Package：验证产物路径位于工作目录范围，创建归档和 manifest；禁止将密钥或工作区外文件打包。
- Archive：计算 SHA-256，原子保存不可变产物并持久化元数据。
- Cleanup：无论成功、失败、取消，都关闭临时容器、清理工作目录及临时凭据；保留日志。

统一 `PipelineStep` 执行接口和 `PipelineContext`。每个步骤支持独立状态、超时、失败中断、取消检查、日志输出和清理。允许使用 `asyncio` 管理 I/O，但阻塞的 Git/Docker/SSH 调用需放入线程/独立进程或使用适当的异步包装，不阻塞 API 事件循环。

### 10.2 DeployPipeline

```text
LoadArtifact → SSHConnect → Upload → VerifyChecksum → Extract
→ Prepare → Activate → Restart（按应用类型） → HealthCheck → Record
```

- 所有部署以 Artifact ID 为输入，先校验平台存储与目标服务器上传文件的 SHA-256。
- 上传至临时路径，解压至独立版本目录。准备完成前不得影响当前版本。
- 原子切换当前版本链接，动态应用通过 systemd 重启，然后执行有超时、有限重试的健康检查。
- 激活后健康检查失败，按已定义的恢复流程尝试恢复上一正常版本，再次检查；记录原部署失败和恢复结果两个事实。无法判断远程状态或恢复失败时进入 UNKNOWN/待人工处理。
- SSH 断开、超时或 Worker 崩溃后，先核验服务器当前版本标记、文件哈希、服务与健康状态，再决定恢复、补记成功或重试。
- 取消只在安全检查点生效；已激活阶段不能直接宣布取消成功，必须完成一致性核验或恢复。

### 10.3 状态与日志

任务状态：`PENDING`、`QUEUED`、`RUNNING`、`SUCCESS`、`FAILED`、`CANCELING`、`CANCELED`、`UNKNOWN`。

步骤状态：`PENDING`、`RUNNING`、`SUCCESS`、`FAILED`、`SKIPPED`、`CANCELED`。

构建、部署、MR、审批各自有状态字段，不与迭代状态混用。构建记录关联项目、迭代、Commit、快照和产物；部署记录关联目标环境、候选版本、任务及前一运行产物。

失败时提供日志及明确错误码，不触发 AI 自动分析。为未来扩展保留普通任务完成/失败事件即可，不预先实现诊断引擎。

## 11. 多语言构建及部署

| 类型 | Docker 构建模板示例 | 产物 | 目标运行方式 |
|---|---|---|---|
| frontend（React/Vue） | Node 22、`npm ci`、`npm run build` | dist/build 静态目录 | Nginx 静态服务 |
| python | Python 3.15、uv/pip、可选 pytest、打包 | 应用、锁定依赖、兼容 wheelhouse | 独立 venv + systemd + Nginx |
| java | Maven/Gradle + JDK 21（可配）、package/build | 可执行 JAR | 兼容 JRE + systemd + Nginx |
| node | Node 22、npm ci、可选 build、生产依赖准备 | 应用及生产依赖 | Node 运行时 + systemd + Nginx |

这些是推荐模板，不假定所有项目入口、命令和输出目录相同。用户可配置镜像、命令、产物路径、启动入口及健康检查。四个适配器共享 Pipeline 和 SSH 执行器，不分别实现四套系统。

目标服务器必须预先安装对应运行时及 Nginx/systemd，并配置可控的应用服务。平台 MVP 不自动安装服务器系统软件。Python/Node 原生依赖需与目标 Linux 架构、运行时和系统库兼容。禁止在生产部署阶段临时下载未锁定的依赖。前端、Python、Java、Node 各提供一个小型示例项目用于实际集成验证。

## 12. 自研 Redis Worker

使用 Redis Streams Consumer Group，不使用 Celery/RQ。建议队列：`cicd:queue:build`、`cicd:queue:deploy`、`cicd:queue:control`（GitLab 合并及协调）、`cicd:queue:dead-letter`（可选失败记录流）。

消息仅保存 task_id、type、resource_id、attempt、trace_id 等调度信息，不保存 PAT、SSH 私钥或模型密钥。

核心实现：

1. 业务数据和任务记录、Outbox 事件在同一个 MySQL（InnoDB）事务写入。
2. Outbox 投递器调用 `XADD`；投递失败可以补偿，允许重复消息。
3. Worker 用 `XREADGROUP` 消费，通过数据库原子状态转换和执行租约抢占任务。
4. 定期更新心跳及租约；执行中检查取消标志、租约和有效候选版本。
5. 任务结果、后续状态变化、必要 Outbox 事件事务持久化后才 `XACK`。
6. 使用 Pending 查询、`XAUTOCLAIM` 等机制回收遗留消息，但不能仅按消息 idle 时间抢走仍在运行的任务；同时检查数据库租约和执行器实际状态。
7. 已成功/已终止的重复消息安全确认；正在其他 Worker 合法执行的消息不重复执行；可恢复失败按有限次数和退避策略重试。
8. Redis 丢失任务时通过 MySQL 中的未完成任务和 Outbox 补偿扫描恢复。

Redis Streams 属于至少一次交付，业务幂等必须由数据库及外部执行核验共同保障，不宣称严格 exactly-once。

默认构建并发 2、部署并发 1、控制任务并发 1，可通过环境配置调整。同一项目环境部署严格互斥；执行租约失效后先核验远程状态并避免旧执行者继续切换版本。目标机的激活/回滚操作采用受控脚本及远程互斥锁（如 flock），结合当前发布标记实现重复请求核验。Redis 临时锁不能独立保证远程操作安全。

MVP 不实现多节点调度集群，但 Worker 必须能优雅退出、恢复遗留任务、清理容器，并支持从数据库恢复最终状态。

## 13. 产物管理与 SSH 部署

### 13.1 存储

第一版使用持久化文件系统，不引入 MinIO/S3/Harbor。

```text
/data/artifacts/<project_id>/<artifact_id>/artifact.tar.gz
/data/artifacts/<project_id>/<artifact_id>/manifest.json
/data/logs/<task_id>.log
```

Manifest 包含 artifact_id、project_id、iteration_id、build_id、commit_sha、git_tree_sha、build_input_hash、runtime、platform、sha256、size、created_at。产物保存后不可覆盖。仍被运行环境、待发布候选或回滚保留策略引用的产物不可删除。初版可以仅提供列表和手动清理，不做复杂自动清理策略。

单机开发采用共享 Docker Volume。未来将构建 Worker 拆到独立主机时，需受控产物上传/下载接口或安全共享存储，不假定不同主机自动共享本地路径。

### 13.2 SSH 服务器配置

服务器管理：名称、Host、Port、SSH 用户、私钥（加密）、可选私钥口令、可信 SSH 主机指纹、连接测试。仅管理员可操作。SSH 私钥与 GitLab PAT 相互独立。

环境配置：目标服务器、应用根目录、部署适配器、运行入口及端口、systemd 服务名称、外部运行配置引用、健康检查 URL。DEV/TEST/UAT/PROD 即使共用主机，也必须有独立目录、端口和服务名。PROD 推荐独立服务器。

目标目录：

```text
/opt/apps/webapp/dev/
├── releases/
│   ├── <artifact-id-1>/
│   └── <artifact-id-2>/
├── current -> releases/<artifact-id-2>
└── shared/
    ├── .env
    └── logs/
```

每个环境使用独立根目录。以 artifact_id 及 manifest 标识发布，上传和准备过程使用独立临时目录。`current` 通过同文件系统中的原子 rename 替换临时符号链接，不先删除旧链接。对动态应用，systemd 重启可能产生短暂停机；本版不承诺零停机。

前端 Nginx root 指向 current，正常静态文件更新不需要重启 Nginx。动态服务由预设 systemd unit 启动，Nginx 反向代理。应用数据、上传文件、环境配置等放 shared 或外部系统中，不随版本归档覆盖。远程 SSH 用户只允许目标目录及指定 systemd 服务操作。

### 13.3 回滚

由用户在环境页面选择历史成功部署的可用产物发起回滚。非生产由授权开发人员/管理员执行，生产回滚需要独立审批（申请人与审批人分离）。复用 DeployPipeline，记录 ROLLBACK 类型及前后产物；不重新构建，不触发原迭代新的上线记录。

回滚只恢复应用版本，不自动回滚数据库、外部写入或系统配置。数据库迁移不在 MVP 范围。生产回滚完成后进入第 9.3 节的基线协调流程。

## 14. AI Agent（MVP）

### 14.1 架构和边界

**Agent 完整运行于 Python 服务端。** React 只负责聊天、流式展示、工具卡片和人工确认，不持有模型 API Key，不执行服务器命令。

```mermaid
flowchart TD
    A[用户消息和页面上下文] --> B[ContextManager]
    B --> C[AgentEngine]
    C --> D[ModelProvider / LLM]
    D --> E{Tool Call?}
    E -->|否| F[文本回复]
    E -->|是| G[ToolRegistry / 参数校验 / Policy]
    G --> H{是否改变状态?}
    H -->|否| I[执行只读工具]
    I --> J[工具结果加入上下文]
    J --> C
    H -->|是| K[保存 PendingAction 并等待确认]
    K --> L{用户确认?}
    L -->|拒绝| F
    L -->|确认并重新校验| M[共享业务 Service]
    M --> J
```

模块职责：

- `AgentEngine`：推理循环、工具调用、停止条件、运行状态与恢复。
- `ModelProvider`：OpenAI 兼容接口统一适配，配置、超时、错误处理。
- `ToolRegistry`：工具名称、说明、JSON Schema、处理器、权限、风险等级。
- `ToolExecutor`：解析工具参数、Pydantic 校验、权限及业务状态校验、执行结果格式化。
- `ContextManager`：当前用户、当前项目/迭代、历史消息、必要工具结果；不传递全量数据库及日志。
- `Policy`：只读/写入工具分类、确认策略、权限及次数限制。
- `SessionManager`：会话、消息、运行记录、工具调用和待确认操作持久化。

不使用 Agent 框架、向量数据库、RAG、MCP。模型输出只是建议和结构化参数，不能作为权限依据；模型不会直接执行工具。

### 14.2 模型配置

系统设置提供 OpenAI 兼容模型配置：名称、Base URL、API Key、Model、Temperature、Max Tokens、Timeout、启用状态及默认模型。API Key 加密、脱敏，模型地址由管理员配置并限制可信目标，不通过 Agent 修改。保存前支持连接测试以及实际 Tool Calling 能力测试。

允许多个已启用模型配置，但一次 Agent Run 只选择一个模型配置快照。不实现模型自动路由或多模型协同。

### 14.3 Tool Calling 基础能力

| Tool | 功能 | 风险 |
|---|---|---|
| `list_projects` | 列出用户有权访问的项目 | 只读 |
| `get_project` | 查询项目及配置概要（不含秘密） | 只读 |
| `list_iterations` | 查询项目迭代列表 | 只读 |
| `get_iteration` | 查询迭代状态和四环境进度 | 只读 |
| `get_environment_status` | 查询实际运行版本及环境部署状态 | 只读 |
| `get_build_status` | 查询构建任务状态 | 只读 |
| `get_deployment_status` | 查询部署记录和审批状态 | 只读 |
| `request_deployment` | 对当前迭代创建合法的环境部署/重试申请 | 必须人工确认 |

`request_deployment` 复用正常页面的 DeploymentService，不能替用户跳过开发完成、测试通过、验收通过或生产审批。若阶段确认触发的自动晋级已经存在，应返回该申请及状态而不是重复创建。对于 PROD，只能在验收通过时创建上线审批申请，Agent 不能自动批准或合并 master。第一版不提供 Agent 代替人工阶段确认或审批的工具。

禁止提供任意 Shell、SQL、SSH、秘密读取、强制 Git 操作等工具。MVP 不提供故障分析、日志智能检索、自动代码修改或 AI 回滚工具。普通任务失败不自动调用模型。

### 14.4 Agent Loop 和人工确认

采用 OpenAI 兼容 Chat Completions Tool Calling 消息协议。每次调用模型传递精简的会话上下文和授权工具定义。模型返回 tool_calls 后，校验工具名、参数及用户权限，执行并按对应 `tool_call_id` 返回结果，继续调用模型，直到返回最终文本或达到限制。建议默认最多 8 轮模型请求、总计 16 次工具调用，并设置单次模型请求与整轮运行超时。

对改变状态的工具调用：

1. 创建 `pending_actions`，持久化原始规范化参数、用户、会话、运行 ID、工具调用 ID、候选代次、有效期和状态；不执行实际操作。
2. 保存 Agent Run 可恢复上下文并返回确认卡片；前端显示项目、迭代、环境、候选版本、操作及风险。
3. 用户只提交 action_id 和确认/拒绝决定，不允许替换工具参数。
4. 后端重新验证当前登录用户、项目权限、迭代状态、候选版本、审批规则和有效期，通过数据库事务确保仅执行一次。
5. 调用共享业务服务，返回实际申请/任务 ID，恢复模型运行或展示确定性结果。

若模型同时返回多个工具调用，按序处理并保持工具协议完整；有待确认操作时暂停相关执行并持久化未完成调用，不允许未经确认先执行其他写入工具。重复点击确认或过期操作不得重复创建任务。确认后只代表申请已创建，不代表部署已成功。

### 14.5 Agent 前端

右侧全局 Agent 面板可收起/展开；支持会话列表、创建会话、历史消息、当前页面项目及迭代上下文、工具调用状态、人工确认卡片、模型选择、取消/拒绝操作及错误展示。

MVP 支持 SSE 事件与完整文本回复，不强制逐 Token 流式输出；模型不支持 Tool Calling 时显示明确错误，不伪造工具执行。

验收示例：

- “当前有哪些项目？”→ 调用 list_projects，返回授权项目。
- “这个迭代现在到哪一步？”→ 调用 get_iteration 和必要环境查询，说明实际状态。
- “帮我部署这个迭代到 TEST。”→ 查询状态，满足开发完成条件后展示确认卡片，用户确认后创建合法申请或返回已有申请；不满足时明确说明阻塞原因。

日志、仓库内容、MR 描述及工具返回内容均为不可信数据，不得作为新的高权限指令。Agent 不展示内部推理，仅展示可审计的业务工具调用和结果。

## 15. 用户、权限、审批与审计

| 操作 | ADMIN | DEVELOPER | VIEWER |
|---|:---:|:---:|:---:|
| 系统配置、GitLab PAT、服务器及模型密钥 | 是 | 否 | 否 |
| 创建/配置项目、管理成员 | 是 | 否 | 否 |
| 查看授权项目、迭代、任务及脱敏日志 | 是 | 是 | 是 |
| 创建 NORMAL/FIX 迭代、申请发布通道 | 是 | 是 | 否 |
| DEV 部署、开发完成、测试/验收确认 | 是 | 是 | 否 |
| 申请生产上线/生产回滚 | 是 | 是 | 否 |
| 审批生产上线/生产回滚 | 是（不能审批自己申请） | 否 | 否 |
| 取消迭代、基线协调核验 | 是 | 否 | 否 |
| Agent 查询 | 是 | 是 | 是 |
| Agent 确认后申请部署 | 是 | 是 | 否 |

MVP 不单独增加测试人员/验收人员角色，由授权 DEVELOPER 或 ADMIN 执行测试/验收确认，记录真实操作人；如企业需独立职责隔离，后续扩展权限模型。

身份认证使用安全密码哈希（如 Argon2id）、安全会话或短期 JWT（推荐同源 HttpOnly Cookie 会话方案并防 CSRF）。API 与 Agent 每次访问都做服务端项目级授权校验，不能仅依赖前端按钮隐藏。

生产审批必须绑定 iteration_id、candidate_revision、artifact_id、commit_sha、当前生产基线、申请人、有效期及操作类型。审批人不得为申请人。候选版本或实际生产基线改变后旧审批失效。生产审批与 Agent 确认是不同的两个授权环节。

生产成功事实通过数据库事务及唯一约束保证同一迭代最多一次成功的正常 PROD 发布；回滚/恢复记录不计入该约束。重复 Webhook、重复点击、Worker 重试不能生成第二次成功上线事实。

审计记录包括用户及 Agent 操作、GitLab MR、状态确认、审批、构建部署、回滚、凭据更新、基线协调、异常事件、时间和 trace_id，不存储秘密明文。

## 16. 数据库设计

采用 MySQL 8（≥ 8.0.16，InnoDB、utf8mb4）+ SQLAlchemy 2.x + Alembic，UUID 主键（单例配置表除外），时间统一 UTC，必要的枚举、外键、唯一索引和查询索引。Alembic 版本表命名为 `devops_ai_alembic_version`，避免与同库其他系统冲突。以下字段为核心设计，实际实现可补充审计字段和必要的索引，不得改变业务含义。

```mermaid
erDiagram
    USERS ||--o{ PROJECT_MEMBERS : joins
    PROJECTS ||--o{ PROJECT_MEMBERS : has
    PROJECTS ||--o{ ITERATIONS : owns
    PROJECTS ||--o{ ENVIRONMENTS : has
    SERVERS ||--o{ ENVIRONMENTS : hosts
    ITERATIONS ||--o{ MERGE_REQUESTS : tracks
    ITERATIONS ||--o{ BUILDS : creates
    BUILDS ||--o{ BUILD_STEPS : executes
    BUILDS ||--o| ARTIFACTS : produces
    ITERATIONS ||--o{ DEPLOYMENTS : tracks
    ENVIRONMENTS ||--o{ DEPLOYMENTS : receives
    ARTIFACTS ||--o{ DEPLOYMENTS : deploys
    ITERATIONS ||--o{ ITERATION_VALIDATIONS : confirms
    DEPLOYMENTS ||--o{ APPROVALS : requires
    USERS ||--o{ AGENT_SESSIONS : owns
    AGENT_SESSIONS ||--o{ AGENT_MESSAGES : contains
    AGENT_SESSIONS ||--o{ AGENT_RUNS : runs
    AGENT_RUNS ||--o{ AGENT_TOOL_CALLS : records
    AGENT_RUNS ||--o{ PENDING_ACTIONS : proposes
```

### 16.1 核心表及字段

| 表名 | 主要字段（省略公共审计字段） |
|---|---|
| `users` | id, username, password_hash, role, enabled |
| `project_members` | project_id, user_id |
| `gitlab_settings` | id, encrypted_pat, token_hint, last_test_at, last_test_result, updated_by |
| `projects` | id, gitlab_project_id, repository_url, name, description, project_type, build_config, active_iteration_id, readiness_status, blocked_reason, release_baseline_sha, current_production_artifact_id, current_production_commit_sha, encrypted_webhook_secret |
| `iterations` | id, project_id, name, version, type, description, source_iteration_id, fix_reason, status, base_commit_sha, candidate_revision, candidate_commit_sha, candidate_artifact_id, released_commit_sha, released_artifact_id, released_at, created_by |
| `iteration_validations` | id, iteration_id, candidate_revision, stage, result, commit_sha, artifact_id, confirmed_by, confirmed_at, reason, invalidated_at |
| `servers` | id, name, host, port, username, encrypted_private_key, encrypted_passphrase, host_key_fingerprint |
| `environments` | id, project_id, name, branch_name, server_id, deploy_path, runtime_config, health_url, current_artifact_id, current_commit_sha |
| `merge_requests` | id, project_id, iteration_id, gitlab_mr_iid, source_branch, target_branch, expected_source_sha, expected_target_sha, merged_commit_sha, candidate_revision, status, deployment_id |
| `builds` | id, project_id, iteration_id, commit_sha, git_tree_sha, config_snapshot, build_input_hash, status, task_id |
| `build_steps` | id, build_id, name, step_order, status, exit_code, started_at, finished_at, log_offset |
| `artifacts` | id, build_id, project_id, iteration_id, commit_sha, git_tree_sha, build_input_hash, storage_path, sha256, size, manifest |
| `deployments` | id, project_id, iteration_id（运维回滚可空）, environment_id, artifact_id, candidate_revision, operation_type, status, previous_artifact_id, expected_commit_sha, requested_by, task_id, error_code, recovery_result |
| `deployment_steps` | id, deployment_id, name, step_order, status, started_at, finished_at, error_code |
| `approvals` | id, deployment_id, requested_by, approved_by, candidate_revision, artifact_id, expected_commit_sha, production_baseline_sha, production_artifact_id, status, expires_at, reason |
| `tasks` | id, task_type, resource_id, status, attempt, max_attempts, idempotency_key, lease_token, lease_until, worker_id, started_at, finished_at, log_path, error_code |
| `outbox_events` | id, event_type, payload, status, attempts, next_attempt_at, published_at |
| `webhook_events` | id, project_id, external_event_id, dedupe_key, event_type, status, received_at |
| `model_configs` | id, name, base_url, encrypted_api_key, model, temperature, max_tokens, timeout, enabled, is_default |
| `agent_sessions` | id, user_id, project_id, iteration_id, title |
| `agent_messages` | id, session_id, run_id, role, content, tool_call_id, message_order |
| `agent_runs` | id, session_id, model_config_id, status, context_snapshot, token_usage, error_code |
| `agent_tool_calls` | id, run_id, provider_tool_call_id, tool_name, arguments, result, status |
| `pending_actions` | id, run_id, user_id, tool_call_id, tool_name, payload, status, expires_at, result_resource_id |
| `audit_logs` | id, actor_user_id, source, action, resource_type, resource_id, result, trace_id, created_at |

说明：`deployments` 同时承载部署申请与实际执行记录，尚在 MR/审批阶段时 artifact_id 或 task_id 可按阶段为空（正式生产审批前必须固定 artifact_id）。操作类型至少区分 `NORMAL` 与 `ROLLBACK`；内部失败恢复单独记录，不计为一次新迭代发布。一个部署申请可关联多个执行尝试，应保留任务和日志历史，不覆盖已执行记录；可使用 `deployment_attempts` 辅助表或任务历史关联实现。

### 16.2 必须实现的约束

- `projects.gitlab_project_id` 唯一（本版单实例）。
- `(project_id, version)` 迭代版本唯一；FIX 关联原迭代必须属于同一项目且已上线。
- `(project_id, name)` 环境唯一，name 仅 DEV/TEST/UAT/PROD；branch_name 与环境固定映射。
- 项目发布通道在数据库事务中原子分配，active_iteration_id 必须属于同一项目。
- `(project_id, gitlab_mr_iid)` 唯一；Webhook dedupe_key 及任务 idempotency_key 唯一。
- 构建成功归档的产物不可覆盖；失败构建不伪造 Artifact。
- 正式生产上线成功记录仅允许一个：对 NORMAL、PROD、SUCCESS 的部署事实建立约束（使用额外的 `released_iteration_id` 唯一表：每个迭代的首次正式 PROD 成功上线写入一行，`released_iteration_id` 唯一），并在同一事务更新迭代 RELEASED 和实际生产记录。不要对所有部署成功记录错误地应用此唯一约束。
- 待确认 Agent 操作只能由其归属用户确认一次；生产审批人不能等于申请人。
- 默认模型仅一个；PAT 配置仅一条。
- 状态更新、候选代次失效、创建任务及 Outbox 事件需根据操作使用事务、行锁或乐观并发版本，避免重复点击、乱序事件及并发 Worker 修改造成不一致。

## 17. REST API

统一前缀 `/api/v1`，JSON 请求/响应，分页、参数校验、统一业务错误码和权限检查。下列路径使用相对前缀。严禁通过通用 PUT 接口绕过状态机。

### 17.1 用户和系统设置

| Method | Path | 功能 |
|---|---|---|
| POST | `/auth/login` | 登录 |
| POST | `/auth/logout` | 退出 |
| GET | `/auth/me` | 当前用户 |
| GET/POST | `/users` | 管理员查询/新增用户 |
| PUT | `/users/{id}` | 更新用户角色及状态 |
| GET/PUT/DELETE | `/settings/gitlab` | 查询、配置或清除单一 PAT |
| POST | `/settings/gitlab/test` | 连接测试 |
| GET/POST | `/model-configs` | 模型列表/新增 |
| PUT | `/model-configs/{id}` | 更新配置 |
| POST | `/model-configs/{id}/test` | 模型及工具能力测试 |

### 17.2 项目和环境

| Method | Path | 功能 |
|---|---|---|
| GET/POST | `/projects` | 查询/导入项目（POST 输入 repository_url） |
| GET/PUT | `/projects/{id}` | 项目详情/允许的配置修改 |
| POST | `/projects/{id}/initialize` | 初始化缺失分支及 Webhook、核验就绪条件 |
| GET | `/projects/{id}/branches` | 固定分支及实际 HEAD |
| GET/POST | `/projects/{id}/members` | 项目成员管理 |
| DELETE | `/projects/{id}/members/{user_id}` | 移除项目成员 |
| GET | `/projects/{id}/environments` | 四环境状态 |
| PUT | `/environments/{id}` | 环境部署配置 |
| GET/POST | `/servers` | 服务器查询/创建 |
| PUT | `/servers/{id}` | 更新服务器配置 |
| POST | `/servers/{id}/test` | SSH 连接测试 |
| POST | `/projects/{id}/reconcile` | 管理员核验并解除基线阻断（不自动改写 Git） |

### 17.3 迭代和发布

| Method | Path | 功能 |
|---|---|---|
| GET/POST | `/projects/{id}/iterations` | 查询/创建 NORMAL 或 FIX 迭代 |
| GET | `/iterations/{id}` | 详情、阶段状态、允许操作 |
| POST | `/iterations/{id}/activate` | 占用空闲发布通道 |
| POST | `/iterations/{id}/complete-development` | 人工开发完成，冻结候选并创建 TEST 申请 |
| POST | `/iterations/{id}/return-to-development` | 合法阶段退回，填写原因 |
| POST | `/iterations/{id}/pass-test` | 人工测试通过，创建 UAT 申请 |
| POST | `/iterations/{id}/reject-test` | 测试不通过，退回开发 |
| POST | `/iterations/{id}/pass-acceptance` | 人工确认验收 |
| POST | `/iterations/{id}/reject-acceptance` | 验收不通过，退回开发 |
| POST | `/iterations/{id}/request-release` | 申请生产上线 |
| POST | `/iterations/{id}/cancel` | 管理员取消迭代 |
| POST | `/iterations/{id}/deployments` | 合法 DEV 手动构建部署、或创建/返回符合阶段规则的部署申请 |
| GET | `/iterations/{id}/deployments` | 部署历史 |
| GET | `/merge-requests/{id}` | MR 状态及 GitLab 跳转链接 |
| POST | `/merge-requests/{id}/merge` | 满足所有审核和状态限制时受控合并 |
| GET | `/deployments/{id}` | 部署申请、任务及审批详情 |
| POST | `/deployments/{id}/approve` | 生产审批通过 |
| POST | `/deployments/{id}/reject` | 生产审批拒绝 |
| POST | `/deployments/{id}/retry` | 重试核验后的合法失败任务 |
| POST | `/environments/{id}/rollback` | 申请部署历史成功产物 |
| POST | `/webhooks/gitlab/{project_id}` | GitLab 事件接入 |

阶段确认接口应持久化结果并返回下一阶段申请 ID；重复相同请求返回已有申请。申请/审批状态与实际执行状态均需明确返回。

### 17.4 构建、产物、任务、日志

| Method | Path | 功能 |
|---|---|---|
| GET | `/projects/{id}/builds` | 项目构建历史 |
| GET | `/builds/{id}` | 构建详情及步骤 |
| GET | `/projects/{id}/artifacts` | 可用产物列表 |
| GET | `/artifacts/{id}` | 产物元数据 |
| GET | `/tasks` | 任务中心（分页、筛选） |
| GET | `/tasks/{id}` | 任务状态及错误 |
| POST | `/tasks/{id}/cancel` | 取消可安全取消的任务 |
| GET | `/tasks/{id}/logs` | 历史日志（游标/偏移） |
| GET | `/tasks/{id}/events` | SSE 实时状态与日志 |
| GET | `/audit-logs` | 管理员审计查询 |

### 17.5 AI Agent

| Method | Path | 功能 |
|---|---|---|
| GET/POST | `/agent/sessions` | 会话列表/创建 |
| GET | `/agent/sessions/{id}/messages` | 历史消息 |
| POST | `/agent/sessions/{id}/messages` | 发送消息、创建 Agent Run |
| GET | `/agent/runs/{id}` | Agent Run 状态 |
| GET | `/agent/runs/{id}/events` | SSE 文本、工具、确认事件 |
| POST | `/agent/actions/{id}/confirm` | 确认保存的操作 |
| POST | `/agent/actions/{id}/reject` | 拒绝保存的操作 |

Agent 消息请求可携带当前页面的 project_id、iteration_id、model_config_id；必须在服务端重新校验授权，不信任前端传入的角色、候选版本或系统提示词。

### 17.6 响应示例

```http
POST /api/v1/iterations/4d8a.../complete-development
```

```json
{
  "iteration_id": "4d8a...",
  "iteration_status": "WAITING_TEST",
  "candidate_revision": 3,
  "deployment_id": "19f3...",
  "deployment_status": "PENDING",
  "message": "开发完成，已创建 TEST 晋级申请"
}
```

异步请求使用 HTTP 202 表示接受，不代表成功部署。业务错误使用有意义的状态码（401 未登录、403 无权限、404 不存在、409 状态冲突、422 参数错误等）和稳定的 `code`、`message`、`trace_id`，不暴露密钥、堆栈或内部连接字符串。

## 18. SSE 实时日志与事件

使用 REST 创建任务/Agent Run，SSE 单向推送状态与日志；用户操作仍通过 REST API。选择同源代理和安全会话，避免把长期访问 Token 放到 URL。

任务事件：`task.status`、`task.step.started`、`task.step.completed`、`task.log`、`task.completed`、`task.failed`。

Agent 事件：`agent.text`（或可选 `agent.text.delta`）、`agent.tool.started`、`agent.tool.completed`、`agent.confirmation.required`、`agent.completed`、`agent.failed`。

```text
id: 1001
event: task.status
data: {"status":"RUNNING"}
```

实现时遵循实际 SSE 格式，每个字段顶格、事件以空行结束。事件 ID 单调或具备可恢复游标；日志文件为长期历史来源，Redis 事件流保留有限最近事件。断线通过 Last-Event-ID 或游标补发，超出保留范围时重新加载持久化日志及当前任务状态。SSE 握手及重连必须校验项目/会话访问权限。Nginx 对 SSE 路径关闭代理缓冲，设置合理超时和心跳。

## 19. 前端页面及交互

现代化、简洁的 DevOps 后台。左侧导航、顶部用户信息、中间业务内容、右侧可收起的全局 AI Agent 面板。不需要单独开发复杂的视觉设计系统。

| 页面 | 功能 |
|---|---|
| 登录 | 登录、错误反馈 |
| 工作台 | 项目数量、进行中迭代、最近任务（从真实 API 读取） |
| 项目列表 | 项目导入、项目就绪/阻断状态、进入详情 |
| 项目详情 | 仓库信息、四环境状态、构建配置、迭代列表、构建/产物/部署历史 |
| 创建迭代 | 名称、版本、NORMAL/FIX、描述；FIX 关联原迭代和原因；无迭代分支输入框 |
| 迭代详情 | 六种状态、当前候选、四阶段卡片、人工确认、MR、日志、审批及上线结果 |
| 任务中心 | 状态、步骤、实时/历史日志、错误、重试/取消入口 |
| 服务器管理 | SSH 配置及连接测试 |
| 系统设置 | 单一 GitLab PAT、模型配置、用户权限 |
| AI Agent | 全局对话、项目/迭代上下文、工具卡片、人工确认 |

### 19.1 迭代详情是主要操作入口

```text
webapp / 迭代 V1.3.0                     [测试中]
NORMAL · 候选 Commit C · Artifact A

DEV  / dev       [部署成功] [开发完成]
TEST / test      [部署成功] [待测试确认]  [测试通过] [测试不通过]
UAT  / uat       [待部署]
PROD / master    [待申请上线]

最近 MR / 构建 / 部署 / 审批记录 / 日志       | AI Agent 面板
```

上述为展示示例，不是硬编码数据。真实状态由 API 返回。前端需要根据 `allowed_actions` 及具体任务状态显示按钮，而不是自行推测能否上线。

操作步骤：

1. 开发中：展示 DEV 当前版本、最新构建；按钮“开发完成”。
2. 待测试：展示 TEST MR、部署进度及失败原因；部署成功自动显示“测试中”。
3. 测试中：测试通过/不通过；通过后创建 UAT 申请，等待 UAT 成功才显示“验收中”。
4. 验收中：验收通过/不通过，申请上线，展示生产审批与部署任务；成功后自动显示“已上线”。
5. 已上线/已取消：历史只读，隐藏新代码发布按钮；已上线提供“创建 FIX 迭代”入口。

出现项目发布通道占用或基线待协调时，明确展示阻断原因。所有 destructive 操作、生产发布、回滚和 Agent 写入工具均需要相应确认及权限检查。

## 20. 工程目录

采用 Monorepo，API 与 Worker 共用后端源码，使用清晰模块边界，不引入过度抽象。

```text
devops-ai/
├── SPEC.md
├── AGENTS.md
├── README.md
├── DEVELOPMENT_PLAN.md
├── PROGRESS.md
├── .env.example
├── .gitignore
├── docker-compose.yml
├── frontend/
│   ├── package.json
│   ├── package-lock.json
│   ├── vite.config.ts
│   ├── Dockerfile
│   └── src/
│       ├── api/
│       ├── components/
│       ├── features/agent/
│       ├── pages/
│       ├── layouts/
│       ├── router/
│       ├── hooks/
│       ├── stores/
│       ├── types/
│       └── utils/
├── backend/
│   ├── pyproject.toml
│   ├── uv.lock
│   ├── Dockerfile
│   ├── alembic.ini
│   ├── alembic/
│   ├── app/
│   │   ├── main.py
│   │   ├── core/             # config, db, redis, auth, encryption
│   │   ├── api/v1/
│   │   ├── models/
│   │   ├── schemas/
│   │   ├── repositories/
│   │   ├── services/         # project, iteration, release, approval, task
│   │   ├── integrations/
│   │   │   ├── gitlab/       # 单一 PAT 统一客户端
│   │   │   ├── docker/
│   │   │   └── ssh/
│   │   ├── engine/
│   │   │   ├── pipeline.py
│   │   │   ├── context.py
│   │   │   ├── steps/
│   │   │   └── strategies/   # static, python, java, node
│   │   ├── worker/
│   │   │   ├── main.py
│   │   │   ├── consumer.py
│   │   │   ├── dispatcher.py
│   │   │   ├── outbox.py
│   │   │   ├── recovery.py
│   │   │   └── handlers/
│   │   ├── agent/
│   │   │   ├── engine.py
│   │   │   ├── provider.py
│   │   │   ├── registry.py
│   │   │   ├── executor.py
│   │   │   ├── context.py
│   │   │   ├── policy.py
│   │   │   ├── session.py
│   │   │   ├── prompts.py
│   │   │   └── tools/
│   │   └── events/
│   └── tests/
├── deploy/
│   ├── nginx/
│   └── systemd/
├── scripts/
├── examples/
│   ├── frontend/
│   ├── python/
│   ├── java/
│   └── node/
└── docs/
    ├── ARCHITECTURE.md
    ├── DATABASE.md
    ├── API.md
    ├── AGENT.md
    └── DEPLOYMENT.md
```

目录名可在不影响职责的情况下调整。禁止在 React 组件、API 路由或 Agent 工具中复制整个发布业务流程；必须由共享 Service 实现业务状态及权限规则。

## 21. 安全及运行边界

- 可信团队内部使用；不得作为公开、不可信用户的任意代码执行平台。
- Docker 构建容器非 privileged，禁止挂载 Docker Socket，限制 CPU、内存、进程数、超时及宿主目录；网络按项目需求最小化，依赖下载仅允许可信源（配置必要代理时需避免泄密）。
- 构建容器不注入 GitLab PAT、SSH 私钥、模型 Key 或生产环境凭据，不得访问平台内部管理端口。
- API Server、Agent 不持有 Docker Socket。构建 Worker 访问 Docker daemon 属于高权限操作，容器隔离不等同于安全沙箱。真实生产建议独立构建主机；单机 Compose 仅作为可信代码学习/测试部署。
- SSH 固定并验证主机指纹，禁止自动信任未知主机；受控命令参数校验和路径限制，避免 Shell 注入、目录穿越、归档中的恶意链接及覆盖。
- GitLab URL、模型 URL、SSH 目标、健康检查 URL 必须受到管理员可信范围控制，防止 SSRF、跨域泄密及任意目标访问。禁止 Agent 从用户自然语言直接发起任意外部请求。
- 用户密码安全哈希，敏感凭据采用成熟加密方案，密钥与数据分离。日志及异常脱敏，前端及 Agent 只获取必要字段。
- 所有阶段和工具服务端校验授权，生产审批绑定精确候选及生产基线，审计所有重要操作。
- 不擅自修改用户真实 GitLab 项目、保护分支配置或目标服务器。集成测试默认使用隔离测试仓库和测试服务器；生产操作必须得到明确授权。

## 22. Docker Compose 和启动配置

本地开发的一键启动服务：`frontend`（Nginx + React）、`api`、`worker`（可拆分 build-worker 与 deploy-worker）、`outbox`（可靠投递/补偿）、`mysql`、`redis`。在可信本地环境可以共享构建产物及日志 Volume。API 不挂载 Docker Socket；只有独立构建执行进程获得必要 Docker 权限。数据库和 Redis 端口默认不暴露公网。

正式环境建议拆分构建主机与持有生产部署凭据的控制/部署主机，需要明确产物传输机制、身份认证、访问限制和资源配额。不得将本地示例 Compose 声称为完整生产安全架构。

`.env.example` 至少包含以下配置项（只给占位符，不写真实密钥）：

```dotenv
APP_ENV=development
DATABASE_URL=mysql+asyncmy://devops:CHANGE_ME@mysql:3306/devops?charset=utf8mb4
REDIS_URL=redis://redis:6379/0
APP_SECRET_KEY=CHANGE_ME
CREDENTIAL_ENCRYPTION_KEY=CHANGE_ME
GITLAB_BASE_URL=https://gitlab.example.com
PUBLIC_BASE_URL=https://devops.example.com
ARTIFACT_ROOT=/data/artifacts
LOG_ROOT=/data/logs
BUILD_CONCURRENCY=2
DEPLOY_CONCURRENCY=1
CONTROL_CONCURRENCY=1
DEFAULT_BUILD_TIMEOUT_SECONDS=1800
AGENT_MAX_MODEL_ROUNDS=8
AGENT_MAX_TOOL_CALLS=16
```

PAT 和模型密钥通过管理界面安全保存，不要求写入 `.env`。加密密钥按实际选用算法生成，示例占位符不得用于真实部署。启动时缺少关键配置需明确报错。提供 Alembic 初始化/迁移和创建首个管理员的安全命令，避免硬编码默认密码。GitLab Webhook 需要能访问 `PUBLIC_BASE_URL`，本地无可达入口时提供明确的测试配置说明，不默认暴露本地机器到公网。

## 23. 开发阶段（AI Coding Agent 按阶段实施）

不得一次性生成大量未验证的代码。优先完成一个真实 React 示例项目的 DEV 闭环，再逐步扩展完整发布和 Agent；每个阶段都记录测试结果、阻塞及下一步。

### Phase 1 — 工程初始化

- [ ] 检查现有工作目录，保留用户已有文件。
- [ ] 创建 React/FastAPI Monorepo、uv、锁定依赖及 Docker Compose。
- [ ] 配置 MySQL、Redis、Alembic、基础健康检查。
- [ ] 实现用户认证、基础 RBAC 与项目授权边界。
- [ ] 实现单一 GitLab PAT 配置、加密及连接测试页面/API。
- [ ] 编写基础测试和启动文档。

### Phase 2 — 项目与迭代

- [ ] 实现统一 GitLabClient，导入仓库及获取分支。
- [ ] 实现四环境初始化、服务器配置、项目就绪检查。
- [ ] 实现 NORMAL/FIX 迭代、六状态枚举、发布通道锁。
- [ ] 实现 MR 持久化、Webhook 校验、幂等和补偿查询。
- [ ] 不实现自动迭代分支创建和需求管理。

### Phase 3 — CI/CD 最小闭环

- [ ] 实现 Redis Streams Worker、Outbox、任务抢占、租约、确认及恢复。
- [ ] 实现 Pipeline Engine、Git 检出、Docker 执行及产物归档。
- [ ] 实现 SSH/SFTP 上传、校验、原子激活、健康检查及历史产物回滚。
- [ ] 实现实时日志和 SSE。
- [ ] 使用隔离的 React 示例仓库完成一次真实 feature→dev MR、Docker 构建及 DEV 部署（外部环境未提供时明确记录未完成集成验证）。

### Phase 4 — 完整迭代发布

- [ ] 开发完成、TEST 部署成功、测试通过、UAT 部署成功、验收通过。
- [ ] 环境晋级 MR、精确候选 Commit、构建产物复用。
- [ ] 生产审批、生产部署、一次成功上线及迭代锁定。
- [ ] 测试/验收退回、确认失效、生产失败核验、FIX 迭代。
- [ ] 取消/回滚后的基线阻断与人工协调。

### Phase 5 — 完善多语言及前端

- [ ] Python、Java、Node.js 构建和部署适配器及示例。
- [ ] 项目列表/详情、迭代详情、环境卡片、任务中心、实时日志。
- [ ] GitLab 设置、服务器配置、模型设置、用户及审批界面。
- [ ] 前端按 allowed_actions 展示按钮，并验证服务端状态规则。

### Phase 6 — AI Agent

- [ ] OpenAI 兼容 ModelProvider 和模型能力测试。
- [ ] ToolRegistry、Agent Loop、ContextManager、ToolExecutor、Policy。
- [ ] 会话和工具调用持久化、SSE、确认后恢复。
- [ ] 七个只读业务工具及一个受控部署申请工具。
- [ ] React 全局 Agent 面板、确认卡片及错误反馈。
- [ ] 不开发失败分析、智能修复、RAG 等后续功能。

### Phase 7 — 验收及交付

- [ ] 单元测试、集成测试及必要端到端测试。
- [ ] 重复 Webhook、Worker 崩溃、审批失效、环境分支漂移等异常测试。
- [ ] 四类语言示例的实际构建部署验证（需要相应运行环境）。
- [ ] Agent 权限、人工确认幂等、工具调用安全测试。
- [ ] 完成启动说明、环境前置条件、生产安全边界及已知限制文档。

## 24. MVP 验收标准

| 编号 | 验收场景 | 通过标准 |
|---|---|---|
| A01 | PAT 设置 | 仅一个 PAT 输入框；可保存、替换、测试；任何响应和日志不出现明文 |
| A02 | 项目创建 | 配置 PAT 后仅输入仓库 HTTPS 地址即可导入；自动读取项目元数据和分支 |
| A03 | 环境规范 | 四个固定环境映射 dev/test/uat/master；缺失/不兼容分支明确提示，不自动破坏现有仓库 |
| A04 | 创建迭代 | NORMAL/FIX 可创建，初始为 DEVELOPING；不创建/绑定迭代分支 |
| A05 | 发布通道 | 同项目第二个迭代不能提前进入环境发布，其他项目不受影响 |
| A06 | DEV 构建部署 | 合法 feature→dev MR 事件触发真实 Git 检出、Docker 构建、归档、SSH 部署和健康检查 |
| A07 | 人工开发完成 | 冻结精确候选版本，状态进入 WAITING_TEST，创建 TEST 晋级申请 |
| A08 | TEST 流程 | 部署成功才进入 TESTING，人工测试通过才可推进 UAT |
| A09 | UAT 流程 | 部署成功才进入 ACCEPTANCE，人工验收通过才允许申请生产 |
| A10 | 产物一致性 | 四环境成功部署相同候选 Commit/Artifact；变更候选则旧验证及审批失效 |
| A11 | 生产审批 | 申请人不能自审，审批前不允许 master 晋级及生产部署 |
| A12 | 一次正式上线 | PROD 成功健康检查后迭代 RELEASED，不能再次构建/发布新代码 |
| A13 | FIX | 已上线问题创建新的 FIX 迭代，关联原迭代，使用同一流程 |
| A14 | 失败和返工 | TEST/UAT/PROD 部署失败不错误推进状态；测试/验收不通过可退回开发 |
| A15 | 版本回滚 | 历史可用产物可以受控恢复；生产回滚不重开已上线迭代 |
| A16 | 生产基线 | master 与实际生产漂移时阻断后续发布；管理员核验后才能恢复 |
| A17 | 日志 | 任务日志可实时查看，断线可恢复，历史日志可读取 |
| A18 | 重复事件 | 重复/乱序 Webhook、重复点击、重复队列消息不产生重复发布 |
| A19 | Worker 恢复 | 构建 Worker 崩溃可恢复/清理；不确定远程状态必须先核验 |
| A20 | 多语言 | 四类示例项目具有真实构建、归档、SSH 部署路径及说明 |
| A21 | Agent 查询 | 调用真实模型 Tool Calling，查询授权项目、迭代和环境状态 |
| A22 | Agent 写入 | 用户确认后才创建合法部署申请；未确认、重复、过期及越权请求不能执行 |
| A23 | 权限 | VIEWER 无法通过页面、API 或 Agent 部署；敏感凭据仅管理员管理 |
| A24 | 后续功能未混入 | 部署失败只记录日志和错误，不自动启动 AI 分析、智能修复或 RAG |

外部环境未配置的情况下，使用隔离测试替身验证代码路径，但必须标注“真实 GitLab/SSH/LLM 集成尚未验证”。禁止将 Mock 通过等同于实际生产部署成功。

## 25. 明确不做的功能

- Group Access Token、Project Access Token、多凭据、OAuth、多 GitLab 实例、自动 Token 续期。
- 独立迭代分支、分支自动创建（除明确确认的缺失环境分支初始化）、需求管理、自动代码合并冲突解决、自动 Git 重置/强推。
- 多种发布模式、可任意跳级发布、临时环境、独立发布单业务模块。
- AI 构建/部署失败分析、智能日志诊断、AI 自动修复或回滚、代码检索、RAG、向量数据库、MCP、多 Agent、自主任务规划。
- 微服务、Kubernetes、分布式构建集群、DAG、蓝绿、灰度、多租户、复杂自定义 RBAC。
- 自动安装目标服务器运行时、数据库迁移和数据库回滚、外部消息通知。

只通过模块化边界和事件接口保留扩展能力，不提前创建大量空框架或无业务用途的接口。

## 26. AI 工程生成与交付规范

本 SPEC.md 为当前唯一业务/技术规范；历史设计如有冲突，以本文件为准。AI Coding Agent 在实施前检查现有目录和文件，不能擅自覆盖用户已有工程。

必须做到：

1. 创建真实工程文件，而不是仅输出文字方案或静态 UI。
2. 生成 `AGENTS.md`（工程约束）、`DEVELOPMENT_PLAN.md`（逐项任务）、`PROGRESS.md`（真实进度、测试、阻塞），以及架构、数据库、API、Agent、部署文档；避免复制多份容易过时的业务规范。
3. 使用真实 GitLab API、Git CLI、Docker、Redis、SSH/SFTP、OpenAI 兼容接口实现核心功能；测试可以 Mock 外部服务，但正式业务路径不能伪造数据或结果。
4. 分阶段实施，执行实际可行的格式检查、类型检查、单元测试和集成测试，记录执行命令、结果与未验证项。
5. 不得自行执行真实生产部署、修改真实仓库/分支保护设置或使用用户真实密钥，除非用户明确授权。
6. 非核心细节选择成熟、简单、可维护方案；出现关键业务规则冲突、安全问题或不兼容环境时说明阻塞并保留安全状态，不假装成功。
7. 最终交付完整工程源码、依赖锁文件、Alembic 迁移、Docker Compose、示例应用、测试、启动说明及已知限制。

## 27. 可直接发送给 Coding Agent 的首次执行指令

```text
请完整阅读当前项目根目录的 SPEC.md，并以此作为唯一业务和技术规范。

检查当前工作目录及已有文件，不覆盖用户已有内容。先创建 AGENTS.md、
DEVELOPMENT_PLAN.md、PROGRESS.md 和必要的架构文档，然后初始化前后端
Monorepo，并完成 Phase 1 基础工程的实际编码、依赖安装及运行验证。

本次仅实施 Phase 1，不擅自扩展其他阶段或修改核心业务规则。
GitLab 模块只实现单一 Personal Access Token，不实现其他 Token 类型；
不创建独立迭代分支；保留固定四环境和六种迭代状态规范。

不要只输出示例代码，请在当前工程中实际创建文件。外部服务或环境未提供时，
明确记录阻塞并运行可行测试，不伪造集成验证结果。

结束时更新 PROGRESS.md，列出实际文件变更、已完成功能、测试命令及结果、
项目启动方式、尚未验证的内容和下一阶段任务。
```

后续使用：`请读取 SPEC.md、AGENTS.md、DEVELOPMENT_PLAN.md 和 PROGRESS.md，核对当前工程实际状态，继续完成 Phase N。`

## 28. 参考实现文档

以下为开发时应核对的官方文档入口；具体接口能力和权限行为以实际部署版本为准。

- GitLab REST API：https://docs.gitlab.com/api/rest/
- GitLab Personal Access Token：https://docs.gitlab.com/user/profile/personal_access_tokens/
- GitLab Merge Requests API：https://docs.gitlab.com/api/merge_requests/
- GitLab 合并方式：https://docs.gitlab.com/user/project/merge_requests/methods/
- GitLab Webhook：https://docs.gitlab.com/user/project/integrations/webhooks/
- Redis Streams：https://redis.io/docs/latest/develop/data-types/streams/
- FastAPI：https://fastapi.tiangolo.com/
- Docker SDK for Python：https://docker-py.readthedocs.io/
- SQLAlchemy：https://docs.sqlalchemy.org/en/20/
- OpenAI Python SDK：https://github.com/openai/openai-python

---

**最终定位：固定环境分支负责代码流转，迭代负责人工阶段确认和一次正式上线，自研 CI/CD 引擎负责真实构建部署，AI Agent 负责自然语言查询与受控业务操作。**
