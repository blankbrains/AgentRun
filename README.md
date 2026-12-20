# AgentRun

**长周期 Agent 异步执行引擎与 Harness 治理平台**

面向长周期、多轮工具调用的 Agent 任务，提供服务端异步执行与持久化、上下文预算硬约束、Docker 沙箱隔离与自动验证、长期记忆 / 任务计划 / 人工审批等 **Harness 治理能力**，以及可回放、可对照实验的 **评估闭环**。

![Python](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-async-009688?logo=fastapi&logoColor=white)
![Kafka](https://img.shields.io/badge/Kafka-KRaft-231F20?logo=apachekafka&logoColor=white)
![Redis](https://img.shields.io/badge/Redis-Lua%20rate%20limit-DC382D?logo=redis&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-Sandbox-2496ED?logo=docker&logoColor=white)
![MCP](https://img.shields.io/badge/MCP-Tools-6E56CF)
![React](https://img.shields.io/badge/React%2018-Vite%20%2B%20TS-61DAFB?logo=react&logoColor=black)
![License](https://img.shields.io/badge/License-MIT-green)

> 架构总览（矢量图）：[`docs/assets/architecture.svg`](docs/assets/architecture.svg)。设计思路：**极简内核只做编排，治理与业务能力全部以 Profile / 策略 / Hook / 插件形式外置**，换业务不改核心。

---

## 目录

- [为什么需要 AgentRun](#为什么需要-agentrun)
- [核心特性](#核心特性)
- [Harness 架构：精简内核 + 可插拔治理层](#harness-架构精简内核--可插拔治理层)
- [系统架构](#系统架构)
- [可改造适配的业务场景](#可改造适配的业务场景)
- [快速开始](#快速开始)
- [配置说明](#配置说明)
- [Provider 适配：OpenAI 风格与自定义接口](#provider-适配openai-风格与自定义接口)
- [上下文管理算法](#上下文管理算法)
- [Benchmark 与分层评估](#benchmark-与分层评估)
- [API 一览](#api-一览)
- [目录结构](#目录结构)
- [测试与验证](#测试与验证)
- [已知限制与路线图](#已知限制与路线图)

---

## 为什么需要 AgentRun

让一个 Agent 在笔记本上跑通一次 Demo 很容易；让它作为**服务端任务**可靠地跑上几分钟、几十步、上百次工具调用，是另一回事。真实业务会遇到四类硬问题：

| 问题 | 朴素实现的后果 | AgentRun 的做法 |
|---|---|---|
| 长耗时同步请求超时、中断丢进度 | HTTP 超时、任务重提、状态丢失 | 接入与执行解耦（Kafka + Worker 池）；运行态与检查点持久化；支持取消与续跑 |
| 多轮工具调用撑爆上下文 | 直接报错，或盲目截断丢掉关键状态 | 五阶段上下文预算压缩；完整工具轮次回收；关键运行态独立恢复注入 |
| 模型直接改代码/执行命令不安全 | 误删文件、命令注入、资源打满 | MCP 工具代理层校验 + Docker 沙箱（禁网 / 只读根 / 限额 / 超时强杀）+ 自动测试验证闭环 |
| 调优全靠感觉、改动无法量化回归 | 换个模型/改个 prompt 不知道有没有变差 | 轨迹录制、确定性回放、双层评估、A/B 对照实验 |

一句话：**它继承 "极简核心循环 + 扩展解耦" 的 Agent 设计思想，补上了生产化必需的四类系统能力——并发持久化、上下文硬约束、沙箱隔离验证、可回放评估。**

---

## 核心特性

### 1. 接入与执行解耦的异步链路

- FastAPI 只做参数校验、幂等、落库与派发；任务经 Kafka `agentrun.runs` 进入 Worker 消费池，按 `WORKER_MAX_CONCURRENCY` 控速。
- `Idempotency-Key` 请求头防重复提交（Redis 幂等键 + 返回已创建任务）。
- Redis 租约锁 + 终态复查防止多 Worker 重复执行；`reconcile_once` 周期对账，把失联的 `running` 任务与滞留的 `queued` 任务重新派发。
- 无法解析 / 找不到任务 / 内部异常的派发消息统一隔离到 `agentrun.runs.dlq`（死信队列），不阻塞正常任务。

### 2. 可恢复执行：检查点、续跑、取消

- 每步结束保存检查点（`checkpoints`）：规范消息、运行态（已改文件、执行过的命令、上次验证结果、计划、工具调用日志）、Token 统计等；**增量编码**（`engine/checkpoint.py`）：消息列表是上一步严格前缀扩展时只存 `messages_delta` + `_messages_ref`，历史被改写（如模型摘要压缩）或首次才存全量，读取时沿链回放，写入量从 O(步数²) 降为 O(步数)。
- `POST /runs/{id}/resume` 从最新检查点续跑，支持 `{config}` 覆盖配置；默认自动放宽导致失败的上限（步数 +6 / Token 预算翻倍 / 时长翻倍）。
- `POST /runs/{id}/cancel`：排队或等待审批直接取消；运行中通过 Redis 取消标记 + DB `cancel_requested_at` 在步骤边界停止，保留检查点可续跑。
- 失败原因细分为 14 类（`test_failed` / `step_limit` / `context_overflow` / `budget_exceeded` / `rate_limited` / `llm_error` / `auth_error` / `invalid_request` / `provider_config` / `sandbox_error` / `circuit_breaker` / `timeout` / `cancelled` / `internal_error`），便于统计与调优。

![审批与状态机](docs/assets/approval.svg)

### 3. 上下文工程：五阶段预算压缩

- **结构分组**：保护 `system` 与初始 `user` 任务描述，把 `assistant(tool_calls) + tool...` 打包为完整轮次组。
- **分档裁剪**：超长工具输出按阈值分级保留头尾（tier1 → tier2 → hard）。
- **完整轮次回收**：超预算时从最旧轮次整组回收并生成有预算上限的摘要，**绝不产生孤儿 tool 消息**。
- **强制深压缩重试**：Provider 返回上下文超限时自动降低保留窗口重试一次。
- **关键运行态恢复**：修改过的文件、命令、上次验证失败日志尾部、失败次数从检查点恢复并重新注入 system prompt——摘要可以丢，工作状态不丢。
- `strategy=naive` 可一键切回朴素策略，用于对照实验。

![上下文工程](docs/assets/context.svg)

### 4. Harness 治理能力

![记忆系统设计](docs/assets/memory.svg)

| 能力 | 说明 |
|---|---|
| **长期记忆** | 按 `category / task / global` 作用域隔离（可选 `project:<id>` 项目前缀）；仅沉淀「验证通过的成功经验（置信度 0.8）」与「任务级失败教训（0.55）」，基础设施错误不写入避免记忆污染；**BM25 检索**（Okapi BM25 + 标识符拆分/中文二元组，候选池 200，`memory.retrieval=bm25|lexical` 可切回旧关键词打分）+ 置信度/命中次数加权，350 token 预算内注入 Top3；**hash 去重 + 近似重复合并**（Jaccard ≥ `memory.merge_threshold` 默认 0.8 时合并而非重复写入）；**TTL**（`memory.ttl_days>0` 写 `expires_at`，过期过滤 + 保留期任务停用）；**审计**（`memory_audit` 表记录 created / merged / reactivated / deactivated / expired，`GET /memories/audit` 查询）；支持 `DELETE /memories/{id}` 软停用 |
| **Agent 记忆工具（memory）** | 提供 Anthropic 风格 `memory` 工具操作 `/memories` 虚拟文件系统（`view / create / str_replace / insert / delete`），路径穿越与 symlink 拒绝；按 Profile 的 `memory.tool` 开关暴露，写入时发布 `memory.updated` Hook 事件；记忆文件目录索引注入上下文尾部 |
| **项目规则注入** | 自动加载工作区 `AGENTS.md` / `CLAUDE.md` / `agentrun.md` 及 `.agentrun/rules/*.md`、`.claude/rules/*.md`（拒绝 symlink/越界，单文件上限 200KB，总预算 6000 字符）拼接进 system prompt |
| **权限规则引擎** | `PermissionPolicy` 支持 `allow / ask / deny`（按工具、路径 glob、命令正则匹配）；`protected_paths` 对写工具硬拦截；`ask` 规则与审批门控联动；危险命令（内置正则列表）**升级为人工审批**而非静默拒绝；配置非法时启动期 `HarnessConfigError` 明确报错 |
| **审批风险分级与预览** | 审批请求携带 `risk`（low/medium/high）与 `preview`（`edit_file` 显示 old/new 摘要、`run_command` 标注命令与 cwd）；前端审批横幅按风险等级展示；`approval.timeout_seconds` 可配（Profile 设上限、请求只能缩短），超时由 worker 自动拒绝并 `cancelled`（`failure_reason=approval_timeout`，事件 `approval.expired`）；`AGENTRUN_APPROVAL_REQUIRE_SEPARATE_ACTOR=true` 时审批人须不同于提交人 |
| **成本核算与预算** | 按 Provider profile 单价累加 `cost_usd`（`llm.response` 事件携带），`limits.max_cost_usd` 超限触发 `budget_exceeded` 熔断；fallback 链命中其他 Provider 时按其单价计费 |
| **上下文稳定前缀** | 易变的运行态 / 记忆 / 摘要块从 system 首条移到尾部动态 user 消息，system 前缀保持稳定以命中 prompt caching，且不破坏 tool_call 与 tool 结果配对 |
| **上下文压缩增强** | 旧工具结果先清成显式占位符（Anthropic `clear_tool_uses` 语义，保留调用记录）；旧 `reasoning_content` 只保留最近 1 轮；压缩发生时附加 `memory flush` 提醒促模型落盘；可选 `enable_model_compaction` 调用模型生成结构化摘要折叠旧轮次（失败自动回退确定性压缩）；事件 `context.compacted` |
| **Hook 超时隔离与决策** | Hook 回调统一 5s 超时（`asyncio.wait_for`），慢插件被记录错误并跳过；决策类 Hook（`tool.pre` / `tool.post` / `stop_check`）可 `HookOutcome(allow=False)` 阻断或 `updated` 改写参数/结果/反馈，支持 `priority` 降序与短路；`stop_check` 可否决最终回复让模型继续工作 |
| **外部 MCP 工具联邦** | 服务端 `harness.yaml` 的 `external_mcp_servers` 声明外部 MCP server，`list_tools` 自动发现并以 `mcp__<server>__<tool>` 暴露；Profile 用 `mcp_tools` 引用（支持 `mcp__<server>__*` 通配）；工具注册表 `tool_registry.py` 统一内置 + 外部工具元数据，外部工具不走沙箱且默认不并发 |
| **Provider 容错** | `providers.yaml` 的 `fallbacks` 配置降级链（限流/超时/网络/5xx 才切换，鉴权/配置错误快速失败）；**Provider 健康探测与熔断**（`ProviderHealth`：连续 `breaker_failures` 次可重试失败打开熔断 `breaker_cooldown_seconds` 秒，期间降级链跳过该 Provider；`GET /providers/health?probe=true` 主动探测 `health_path`/`/models`）；**Anthropic Messages 原生适配**（`providers/anthropic.py`：system 提升、tool_use/tool_result 映射、并发 tool_result 合并、SSE thinking/text/input_json 增量、`tool_choice` → auto/any/tool/none、`reasoning_effort` → extended thinking budget）；OpenAI 兼容侧透传 `tool_choice`（auto/required/none/指定工具）、`reasoning_effort`、`response_format`；Profile 可绑定 `provider` / `model`（请求可覆盖）；`harness.yaml` 按 mtime 热加载 |
| **项目维度、配额与保留期** | `runs / custom_tasks / memories / experiments` 带 `project_id`（请求体或 `X-AgentRun-Project` 头），列表、实验与记忆召回按项目隔离；**项目级配额**（`AGENTRUN_PROJECT_MAX_CONCURRENT_RUNS` / `PROJECT_MAX_RUNS_PER_HOUR` / `PROJECT_MONTHLY_COST_USD` 服务端默认 + `project_quotas` 按项目覆盖，`GET/PUT /projects/{id}/quota`，创建 run/实验前检查、超限返回 429）；**跨 run 审批收件箱**（`GET /approvals/pending` + 前端「审批中心」页）；`/metrics` 输出 Prometheus 文本指标；worker 周期清理过期运行/轨迹/记忆（`AGENTRUN_RETENTION_*`）；沙箱容器数量上限（`AGENTRUN_SANDBOX_MAX_CONTAINERS`）与非 root 运行（`AGENTRUN_SANDBOX_USER`）；轨迹事件写入前脱敏（API Key / Token / Bearer / 私钥块） |
| **任务计划（Plan Mode）** | 内置 `update_plan` 工具；计划持久化进检查点与运行态、压缩后仍保留；发出 `plan.updated` 事件；结束时写回 `run.result.plan` |
| **人工审批门控** | 配置 `{"approval": {"enabled": true, "tools": ["edit_file", "run_command"]}}`；受控工具调用执行前整轮暂停为 `waiting_approval`；`POST /runs/{id}/approve` 批准/拒绝后自动重新入队并从检查点恢复；被拒绝的调用生成 `approval_rejected` 错误回灌模型，促使其调整方案 |
| **工具编排** | 连续只读工具（`search_code` / `read_file`）自动并发执行且结果严格按原顺序落账；重复调用守卫只拦截**连续**「同工具 + 同参数」重复（默认 ≥3 次，read → edit → read 这类交错复读不算循环），累计拦截 3 次以 `tool_loop` 结束任务 |
| **流式输出** | Provider 支持 SSE 流式（OpenAI 兼容 `stream=true` + `stream_options.include_usage`）；增量按 400 字符 / 250ms 合并成 `llm.delta` 事件推前端时间线（**只走 SSE，不写 trace 表**，避免事件放大；文本先经 `redact_secrets` 脱敏再发出）；Mock / Replay 同样回放增量；前端按 `step+kind` 合并连续增量展示；`limits.llm_stream` 可关；非流式响应结构完全兼容 |
| **Skills（渐进披露）** | 工作区 `.agentrun/skills/<name>/SKILL.md`（或 `skills/<name>/SKILL.md`，带 `--- name/description ---` front-matter）；system prompt 只注入**索引**（名称 + 一行描述），模型调用内置 `skill` 工具（`{name, resource?}`）才按需加载正文与随附 `.md` 资源；单文件/加载上限、数量上限、拒绝 symlink/路径穿越/non-md；Profile `skills.enabled` 开关（默认开启） |
| **子 Agent（spawn_agent）** | 内置 `spawn_agent` 工具：子任务在**独立上下文**中运行，只允许只读工具（`search_code` / `read_file`，`CHILD_ALLOWED_TOOLS` 硬白名单，调用方传更宽列表也会被裁剪，因此**结构上无法嵌套** `spawn_agent`/写工具），有独立步数/输出预算，只把摘要回传主 Agent；子 Agent token 计入同一次 run 预算；Profile `subagent.enabled` 开关 |
| **git 集成** | 可选 `config.git_commit.enabled`（或服务端 `AGENTRUN_GIT_COMMIT=true`）：运行开始时把工作区初始化成 git 仓库（baseline commit），成功后提交工作区改动并记录 `result.git.commit`；提交时禁用仓库 hooks、固定身份，失败不影响任务；结果附带改动文件清单与逐文件 patch（`add -A` 会一并提交 `AGENTRUN_PROGRESS.md` 等运行时产物） |
| **长周期进度契约** | 工作区 `AGENTRUN_PROGRESS.md`（人类可读 + 机器可读 JSON 块）跨 run 记录 completed / next / blockers；启动时注入 prompt、压缩后仍保留；`config.progress.clean_state_check` 开启后，存在 blockers 时不允许结束并回灌模型继续 |
| **角色体系** | 网关透传 `X-AgentRun-Roles` / `X-AgentRun-Role` / `X-Forwarded-Groups`，角色 `requester / approver / admin / viewer`（admin 隐含 approver 与 requester）；创建/取消/续跑/回放/审批/停用记忆/注册任务/实验/配额设置按角色校验；`AGENTRUN_AUTH_REQUIRE_ROLES=true` 时强制校验（默认兼容开放模式，**生产部署应置 true**，前端侧边栏可填角色头用于联调）；审批记录写入 `actor_role` |
| **Alembic 迁移** | `backend/alembic.ini` + `backend/migrations/`（`0001_baseline` 建表 + 幂等补列，`0002_memory_governance` 记忆 TTL 列与 `memory_audit` 表）；`init_db()` 优先 `alembic upgrade head`，并在其后追加幂等轻量迁移（`IF NOT EXISTS` / `create_all(checkfirst=True)`）兼容早期已建库；未安装 alembic 或迁移失败自动回退 `create_all`，部署环境升级不丢数据 |
| **OpenTelemetry 追踪** | 可选 `AGENTRUN_OTEL_ENABLED=true` + `AGENTRUN_OTEL_ENDPOINT`（OTLP/HTTP）；run / llm.call / tool.call 自动打 span，未开启时为 no-op（零依赖零开销）；`agentrun/telemetry.py` 也可在测试中用 InMemory 导出器验证 |
| **熔断与重试** | LLM 可重试错误指数退避；工具基础设施连续失败触发 `circuit_breaker` |

### 5. MCP 工具层 + Docker 沙箱隔离

- MCP Server（FastMCP Streamable HTTP）暴露 `search_code` / `read_file` / `edit_file` / `run_command`，另含内部 `verify_task` / `cleanup_sandbox`。
- Worker 侧 `ToolProxy` 统一做 Schema 校验、路径穿越防护、危险命令拒绝、超时上限钳制，并记录完整工具快照供回放。
- 每次运行独立沙箱容器：`network_mode=none`、只读根文件系统、仅挂载工作区、`/tmp` tmpfs、CPU 1 核 / 内存 512MB / 64 PID 限额、`cap_drop=ALL`、`no-new-privileges`、`timeout -s KILL` 超时强杀、输出截断；任务结束自动清理 + 60s 周期 TTL 回收。

![工具策略设计](docs/assets/tools.svg)
![安全与沙箱](docs/assets/sandbox.svg)

### 6. 自动验证闭环

- 模型给出最终回复后，把工作区复制到 `eval_workspace`，注入隐藏测试，在**全新**禁网沙箱中执行 `pytest -q`。
- 通过 → 任务成功，计算 workspace diff；失败 → 退出码与日志作为 user 消息证据回灌主循环，模型继续修复。

### 7. 可观测、可回放

- **SSE 实时时间线**：LLM 决策 → 工具调用 → 沙箱验证 → 检查点 → 计划更新 → 审批 → 熔断/续跑，前端实时可见；断线重连自动快照补偿。
- **异步轨迹落库**：Worker 只向 Kafka `agentrun.trace` 追加事件；独立消费组 `agentrun-trace-writer` 批量幂等写入 `trace_events` / `token_ledger`，写失败进 `agentrun.trace.dlq`，不阻塞主链路。
- **确定性回放**：`full` 模式同时回放 LLM 响应、工具快照与验证结果，零成本复现整条轨迹；`tool_snapshot` 模式使用实时 LLM + 录制工具结果。

### 8. 评测闭环：基准 + 双层评估 + 对照实验

- 内置 50 道 Python 排障基准任务（10 类缺陷 × 5 变体），参考 SWE-bench 形式：仓库快照 + Issue + 隐藏单测 + 确定性 `mock_plan`。
- 第一层：隐藏单测确定性判定通过率；第二层：独立 LLM Judge 从正确性、回归安全性、解释质量三维 0–5 评分。
- `POST /experiments` 批量提交实验（可叠加任意 `config`，如 `naive` vs `optimized`、不同模型/上下文配置）；报告输出通过率、平均 Token、平均耗时、Judge 均分、失败原因分布；`GET /experiments/compare?a=&b=` 输出 B−A 变化量与逐题差异。

![评测闭环](docs/assets/eval.svg)

### 9. Provider 适配层

- 统一内部协议 `Message / ToolCall / ChatRequest / ChatResponse / Usage`，业务层零感知厂商差异。
- `openai_compatible` 适配器覆盖 OpenAI、DeepSeek、GLM、Qwen 兼容接口、vLLM、Ollama、OpenRouter 等；YAML profile + 环境变量插值；自定义端点只需加一个 profile。
- DeepSeek `reasoning_content` 多轮透传；工具参数解析失败保留 `parse_error` 交引擎回灌；usage 缺失本地估算兜底；统一错误分类（限流 / 超时 / 鉴权 / 上下文超限 / 服务端错误）。
- 内置确定性 `mock` Provider，无需任何 API Key 即可完整演示与测试全链路。

![Provider 适配与成本](docs/assets/provider.svg)
![任务接入](docs/assets/tasks.svg)

### 10. 观测控制台（React + Vite + TypeScript）

- 任务总览与提交、任务详情 SSE 实时轨迹时间线、计划卡片、审批横幅、检查点续跑、Token 账本、LLM Judge、验证证据与 Diff；
- 长期记忆管理页、Benchmark 任务目录、对照实验与 A/B 对比页、Provider 适配页；
- 侧边栏 API Token 输入（localStorage 保存，自动附加 `Authorization: Bearer`，兼容开启鉴权的部署）。

### 11. 可插拔 Harness Profile 与插件系统

- `config/harness.yaml` 声明式 Profile：工具白名单、只读工具、审批规则、权限规则、受保护路径、计划/验证/记忆/循环守卫/提示词/插件全部配置化，请求里 `config.harness.profile` 一行切换业务模式；
- 外部插件按 `"module:register"` 挂载（仅在服务端 `allowed_plugins` 白名单内），通过 `ctx.on()` / `ctx.add_tool_policy()` / `ctx.emit_event()` 扩展生命周期 Hook 与工具策略，无需修改引擎核心；详见 [Harness 架构](#harness-架构精简内核--可插拔治理层)。

---

## Harness 架构：精简内核 + 可插拔治理层

AgentRun 把 Agent 运行时拆成两层：**极简核心循环（只编排）** 与 **Harness 运行时（治理与扩展）**。核心循环不含业务策略，治理能力由 Profile 声明或外部插件挂载，因此换业务只需换配置/插件。

- **执行链路性能**：checkpoint 增量编码；`search_code` 优先宿主机 `ripgrep`（`--json --no-follow`，regex 语义与 Python 路径等价，不可用自动回退 Python 遍历）；Worker 级 `MCPClientPool` 复用已初始化的 MCP 会话（过期/异常自动重建）；事件发布按批缓冲（16 条/0.5s，一次 `INCRBY` 分配连续 seq + 并行 Kafka/Redis 发送，步边界与终态强制 flush，`llm.delta` 仍即时只走 SSE）。
- **极简内核（Pi-Agent 思路）**：`AgentEngine` 只按顺序编排「上下文 → 限流 → 调模型 → 调工具 → 验证 → 检查点」，不写审批/守卫/记忆策略细节；
- **一切皆可插件、无特权内核（DeepSeek Harness 思路）**：审批、循环守卫、白名单、计划、并发策略都是独立可替换组件，注册可逆（`dispose()`），失败隔离；
- **声明式配置 + 权限规则（OpenCode 思路）**：Profile 声明可用工具与权限边界，Provider / 沙箱 / 验证 / 评估均由配置组合。

![Harness 治理层](docs/assets/harness.svg)

### 分层职责

| 层 | 文件 | 职责（保持精简） |
|---|---|---|
| 核心循环 | `engine/loop.py` | 顺序编排：上下文 → 限流 → LLM → 工具 → 验证 → 检查点；只调用 Harness，不实现策略 |
| Harness 运行时 | `harness/runtime.py` | 加载 `config/harness.yaml` Profile，合并请求显式覆盖，装配策略、Hook 与插件 |
| 策略组件 | `harness/policies.py` | `ApprovalPolicy` 人工审批、`LoopGuardPolicy` 重复调用守卫、`WhitelistPolicy` 工具白名单、`ParallelismPolicy` 只读并发 |
| 计划工具 | `harness/plan.py` | 内置 `update_plan`：校验参数、更新运行态计划、产出事件（不经过沙箱） |
| 治理门控 | `harness/gates.py` | `ApprovalGate`（审批门控/风险预览/裁决解析）、`VerificationGate`（验证结果整形与反馈）、`build_memory_block`（记忆块合并）——从 loop 下沉 |
| 子 Agent | `harness/subagent.py` | `SubAgentRunner`：独立上下文 + 只读工具 + 独立预算的子循环，只返回摘要 |
| 生命周期 Hook | `harness/hooks.py` | `run.start / context.built / llm.request / llm.response / tool.before / tool.after / plan.updated / approval.required / verification.finished / step.end / run.finish`，错误隔离 + 可注销 |
| 插件加载 | `harness/plugins.py` | 稳定 `PluginContext`：`ctx.on()`、`ctx.add_tool_policy()`、`ctx.emit_event()`、`ctx.add_cleanup()`；规格为 `module.path:register` |
| 工具代理 | `engine/tools.py` | `ToolProxy`：Schema 校验、路径穿越/危险命令拦截、超时钳制、工具快照与回放 |
| Provider 适配 | `providers/` | 统一 `ChatRequest / ChatResponse / ToolCall`；OpenAI 兼容 + 自定义端点 + Mock |
| 沙箱与验证 | `mcp_server/` | FastMCP 工具服务 + Docker 隔离容器 + 隐藏测试验证 |

### 声明式 Profile（换业务不改核心）

`config/harness.yaml` 内置 4 个 Profile，可在请求中通过 `config.harness.profile` 选择：

| Profile | 工具集 | 计划 | 自动验证 | 审批门控 | 记忆 | 插件 | 适用场景 |
|---|---|---|---|---|---|---|---|
| `coding`（默认） | 全部 4 个编码工具 | ✅ | ✅ | 关 | ✅ | — | 通用 Python 代码修复 |
| `coding_strict` | 全部 4 个编码工具 | ✅ | ✅ | `edit_file` / `run_command` 人工审批；另有 `permissions` 规则（deny `rm -rf /`、外联命令） | ✅ | — | 高安全要求的生产仓库 |
| `coding_audit` | 全部 4 个编码工具 | ✅ | ✅ | 关 | ✅ | `audit_log`（需在 `allowed_plugins` 白名单内） | 演示外部插件接入 |
| `read_only_analysis` | `search_code` / `read_file` | ✅ | 关 | 关 | 关（含 memory 工具） | — | 只读代码理解 / 问答 |

所有 Profile 默认开启 `protected_paths`（`tests/**`、`conftest.py`、`pytest.ini`、`pyproject.toml`、`setup.cfg`、`tox.ini`、`sitecustomize.py`、`usercustomize.py`、`.git/**`、`.env*`）：写工具触碰这些路径会被 `PermissionPolicy` 直接拦截（`error_type=protected_path`），避免验证完整性被绕过。

```yaml
profiles:
  coding_strict:
    display_name: Coding Fix Harness (Strict Approval)
    prompt_preset: coding            # 也可直接写 system_prompt
    tools: [search_code, read_file, edit_file, run_command]
    read_only_tools: [search_code, read_file]
    plan_tool: true
    verification: true
    approval: { enabled: true, tools: [edit_file, run_command] }
    memory: { enabled: true, scope_mode: category }
    loop_guard: { max_repeated_calls: 3, max_blocks: 3 }
    parallelism: { read_only: true }
    plugins: []
```

**Profile 是服务端策略上限（ceiling）**：单次请求只能在其基础上**收紧**，不能放宽——审批开关不可关（可额外增加需要审批的工具）、验证不可关、循环守卫/并发只能收紧、`read_only_analysis` 的记忆与 memory 工具不可打开。请求真正传入的治理配置记录在 `config.harness.explicit`，便于审计。查询可用 Profile：

```bash
curl http://127.0.0.1:8000/api/v1/harness/profiles
```

### 扩展点：三种接入方式

**1）写一个生命周期插件（无需改核心代码）**

```python
# my_harness_plugin.py
from agentrun.harness.policies import ToolPolicyDecision


async def register(ctx):
    async def on_tool(payload):
        await ctx.emit_event("my.plugin.audit", {"tool": payload["tool_name"], "step": payload["step"]})

    ctx.on("tool.after", on_tool)

    class DenyDangerousShellPolicy:
        name = "deny_dangerous_shell"

        def evaluate(self, call, state):
            if call.name == "run_command" and "rm -rf" in str(call.arguments.get("command", "")):
                return ToolPolicyDecision(action="block", reason="dangerous command", error_type="plugin_denied")
            return None

    ctx.add_tool_policy(DenyDangerousShellPolicy())
```

在 Profile 或请求中声明即可挂载：

```yaml
plugins:
  - "my_package.my_harness_plugin:register"
```

仓库自带示例插件 `agentrun.harness.examples.audit_log:register`（`coding_audit` Profile 默认启用），会在时间线中写入 `harness.plugin` 轨迹事件。

**2）新增/替换工具**：在 `mcp_server/server.py` 增加 MCP 工具、在 `engine/tools.py` 注册 Schema 与 `ToolProxy` 校验规则，再写入 Profile 的 `tools` 列表即可开放给模型。**外部 MCP Server 也可接入**：在 `config/harness.yaml` 顶层声明 `external_mcp_servers`（`name` / `url` / 可选 `prefix`），Profile 用 `mcp_tools: ["mcp__<server>__*"]` 或精确名引用；工具由 `tool_registry.py` 自动发现并以 `mcp__<server>__<tool>` 命名空间暴露，无需修改引擎核心。

> 内置工具面收敛在服务端 `EXPOSED_TOOL_NAMES` 四个编码工具 + 内置 `update_plan` / `memory`；**外部插件只能来自 `config/harness.yaml` 的 `allowed_plugins` 白名单，外部 MCP 只能来自 `external_mcp_servers`**，请求内 `harness.plugins` 引用未授权模块会直接 `HarnessConfigError`，避免 request 级任意代码加载或任意 MCP 挂载。

**3）换验证与基准**：Profile 的 `verification` 开关决定是否需要自动验证；`mcp_server/sandbox.py` 的 `verify_task` 可替换验证命令；`benchmarks/tasks/*/meta.json` 可按格式导入自有任务集。

轨迹中出现 `harness.policy_blocked`（策略拦截）或 `harness.plugin`（插件事件）即表示扩展点已生效。

---

## 系统架构

![AgentRun 架构图](docs/assets/architecture.svg)

> 矢量源文件：[`docs/assets/architecture.svg`](docs/assets/architecture.svg)，由 [`scripts/render_diagrams.py`](scripts/render_diagrams.py) 生成（运行 `python scripts/render_diagrams.py` 可一次重绘全部图并做文字溢出检查），可修改脚本后重新导出。

**分主题图集**（同一套视觉语言，均由 `render_diagrams.py` 生成）：

| 主题 | 图 | 讲什么 |
|---|---|---|
| 治理层 | [`harness.svg`](docs/assets/harness.svg) | Profile ceiling 语义、声明字段、四个内置 Profile、装配链路、Hook 事件 |
| 记忆系统 | [`memory.svg`](docs/assets/memory.svg) | 长期记忆写入/召回、`/memories` 工具、注入结构、治理边界 |
| 工具策略 | [`tools.svg`](docs/assets/tools.svg) | 工具面、注册表与白名单、分层决策链、外部 MCP 联邦 |
| 审批与状态机 | [`approval.svg`](docs/assets/approval.svg) | Run 状态机、风险分级与预览、审批载荷、超时与职责分离 |
| 上下文工程 | [`context.svg`](docs/assets/context.svg) | 消息分组、五阶段压缩、稳定前缀、运行态恢复 |
| 安全与沙箱 | [`sandbox.svg`](docs/assets/sandbox.svg) | 三层防线、验证完整性、沙箱加固与治理 |
| Provider 与成本 | [`provider.svg`](docs/assets/provider.svg) | 协议适配、降级链、成本核算与熔断、观测脱敏 |
| 评测闭环 | [`eval.svg`](docs/assets/eval.svg) | 50 题基准、L1/L2 双层评估、对照实验与 A/B |
| 任务接入 | [`tasks.svg`](docs/assets/tasks.svg) | 四种工作区来源、注册到执行、平台化治理 |
| 子 Agent | [`subagent.svg`](docs/assets/subagent.svg) | spawn_agent 委派、子循环隔离上下文、CHILD_ALLOWED_TOOLS 硬白名单、预算归属与事件 |
| 流式输出 | [`streaming.svg`](docs/assets/streaming.svg) | SSE 解析、400 字符/250ms 合并、只走 SSE 不落 trace、脱敏、前端折叠展示 |
| git 集成 | [`git.svg`](docs/assets/git.svg) | 开启与 baseline、成功后提交、hooks 禁用/固定身份、`git.committed` 产物 |
| 可观测性 | [`telemetry.svg`](docs/assets/telemetry.svg) | OTel Span 层级与 no-op 降级、`/metrics` 指标、轨迹与 llm.delta 脱敏 |

**一次任务的生命周期：**

```mermaid
%%{init: {'theme':'base','themeVariables':{'primaryColor':'#EEF2FF','primaryBorderColor':'#818CF8','primaryTextColor':'#0F172A','lineColor':'#64748B','signalColor':'#475569','actorBkg':'#FFFFFF','actorBorder':'#C7D2FE','actorTextColor':'#0F172A','noteBkgColor':'#F5F3FF','noteBorderColor':'#DDD6FE','fontFamily':'Inter, Segoe UI, PingFang SC, Microsoft YaHei, sans-serif'}}}%%
sequenceDiagram
    autonumber
    participant C as 客户端 / 控制台
    participant API as FastAPI
    participant K as Kafka
    participant W as Worker
    participant E as AgentEngine
    participant R as Redis
    participant P as PostgreSQL
    participant L as LLM Provider
    participant M as MCP Server
    participant S as Docker 沙箱
    participant T as Trace Consumer

    C->>API: POST /runs (Idempotency-Key)
    API->>R: 幂等键检查
    API->>P: 写入 run (queued)
    API->>K: 派发 agentrun.runs
    API-->>C: 201 + run_id
    K->>W: 消费任务
    W->>R: 获取租约锁
    W->>E: 启动引擎（载入任务仓库到工作区）
    loop 每一步（受 max_steps / 时长 / Token 预算约束）
        E->>E: ContextManager 构建受控上下文 + 注入运行态/记忆
        E->>R: Lua 滑窗预占 RPM / TPM 配额
        E->>L: ChatCompletion (tools)
        L-->>E: content / tool_calls / usage
        alt 返回 tool_calls
            E->>E: 计划工具 / 循环守卫 / 审批门控 / 只读并发
            E->>M: ToolProxy 调用 MCP 工具
            M->>S: 沙箱内执行
            S-->>M: 输出
            M-->>E: 结果 + 快照落库
        else 最终回复
            E->>S: 全新验证沙箱注入隐藏测试
            S-->>E: pytest 结果
            alt 验证失败
                E->>E: 失败日志作为证据回灌主循环继续修复
            end
        end
        E->>P: 保存检查点（消息 + 运行态）
        E->>R: 发布事件（SSE 实时推送）
        E->>K: 轨迹事件 agentrun.trace
    end
    E->>P: 终态 succeeded/failed + workspace diff
    K->>T: 独立消费组批量写入
    T->>P: trace_events / token_ledger
    R-->>C: SSE 实时事件流
```

### 核心模块职责

| 模块 | 职责 |
|---|---|
| `api/main.py` | FastAPI 路由：任务创建/查询/取消/续跑/审批/回放/Judge、SSE、实验、Benchmark、记忆 |
| `worker/runner.py` | Kafka 消费池、租约锁、心跳、对账、续跑/回放编排、Judge 触发、记忆沉淀 |
| `engine/loop.py` | 可恢复 Agent 主循环：上下文构建、限流、LLM 重试、工具调度、审批门控、循环守卫、验证闭环、熔断、检查点 |
| `engine/context` | 规范消息与预算压缩算法（`context/manager.py`、`context/tokens.py`） |
| `engine/tools.py` | ToolProxy：参数校验、路径/命令边界、超时、快照录制与回放 |
| `engine/limiter.py` | Redis + Lua 单脚本滑动窗口，同时统计 RPM 与 TPM |
| `engine/events.py` | Redis Pub/Sub（SSE）+ Kafka trace 发布 |
| `engine/state.py` | RunState：运行态、计划、工具日志、检查点序列化 |
| `engine/replay.py` | 录制 LLM 响应的回放 Provider |
| `providers/` | Provider 抽象、OpenAI 兼容适配、Mock、注册表与错误分类 |
| `mcp_server/` | FastMCP 工具服务与 Docker 沙箱管理 |
| `memory.py` | 长期记忆检索、排序、注入与沉淀 |
| `trace_consumer/runner.py` | 独立消费组批量幂等落库轨迹与 Token 账本 |
| `eval/` | LLM Judge、实验报告与对比 |
| `benchmarks.py` | 基准任务加载与校验 |
| `models.py` / `db.py` | SQLAlchemy 异步模型与建表（advisory lock 防并发竞态） |
| `runtime_config.py` | 运行配置默认值、深度合并与 clamp |
| `frontend/` | React 18 + Vite + TS 观测控制台 |

### 数据与消息设计

- **PostgreSQL 表**：`runs`、`checkpoints`、`tool_snapshots`、`trace_events`、`token_ledger`、`benchmark_tasks`、`custom_tasks`、`experiments`、`experiment_items`、`run_judgements`、`memories`、`run_approvals`。
- **Kafka Topics**：`agentrun.runs`（任务派发）、`agentrun.runs.dlq`、`agentrun.trace`（轨迹事件）、`agentrun.trace.dlq`。
- **Redis Keys**：幂等键、任务租约锁、取消标记、事件序号、限流滑窗（Lua 原子脚本）、SSE Pub/Sub 频道。

---

## 可改造适配的业务场景

AgentRun 的引擎、沙箱、记忆、审批、评估都是**与具体业务解耦**的。它原生演示的是「Python 仓库 Bug 修复」，但只需替换 **工具集、沙箱/验证规则、基准任务** 三个扩展点，就能复用为多种长周期 Agent 业务的执行底座。

| 业务场景 | 怎么用 / 需要改什么 | 直接复用的能力 |
|---|---|---|
| **代码修复 / SWE Agent**（当前原生） | 已内置：仓库快照、`search_code/read_file/edit_file/run_command`、隐藏单测验证 | 全链路开箱即用 |
| **数据分析 / BI Agent** | 工作区放 CSV/Parquet/SQL 脚本；工具换成 `sql_query`、`python_exec`、`render_chart`；验证改为结果断言（行数/数值容差/非空校验） | 沙箱执行 Python、`workspace_diff` 留痕、审批门控（写库操作先人工确认）、上下文压缩处理大结果集、实验对比分析口径 |
| **自动化运维 / 故障自愈** | 工具换成日志查询、指标查询、`kubectl`/重启类命令白名单；危险操作挂 `approval.tools` 强制人工审批 | 审批门控、熔断器、超时强杀、检查点续跑、幂等防重复触发、完整审计轨迹 |
| **深度研究 / 企业知识库问答** | 工具换成检索、网页抓取、文档解析；关闭 Docker 代码验证，验证层改引用完整性/事实一致性校验；长期记忆沉淀已核实结论 | 上下文预算压缩（多文档不爆窗）、长期记忆跨任务复用、LLM Judge 评分、Kafka 异步落库不阻塞主链路 |
| **多步骤内容生产 / 营销运营** | 工具换成素材检索、文案生成、发布接口；复杂任务用 `update_plan` 拆解；发布前用 `approval` 门控人工确认 | 计划模式、审批门控、只读工具并发提速、Token/耗时成本可见、A/B 实验比较不同 Prompt/模型效果 |
| **客服 / 工单 / 售后处理** | 工具换成工单系统、订单查询、知识库；沉淀按业务类别隔离的长期记忆（历史处理经验），退款/改单等敏感动作走审批 | 按 `category` 作用域隔离的长期记忆、审批门控、幂等键防重复提交、失败分类便于定位问题 |
| **金融 / 合规文档审阅** | 工具换成合同解析、条款比对、规则校验；高风险操作人工审批；结果用独立 Judge 评分 | 全量 Trace 与快照审计、确定性回放复现审阅过程、多级审批、对照实验验证不同模型版本 |
| **模型 / Prompt 评测平台** | 按 `benchmarks/tasks/*/meta.json` 格式批量导入自己的任务（问题 + 仓库/输入 + 隐藏测试 + 期望）；把 `config` 当作实验变量（模型、上下文策略、工具配置） | `experiments` 批量执行、通过率/Token/耗时汇总、失败归因分布、A/B 对比、确定性回放回归验证 |
| **企业内部通用 Agent 平台** | 保留执行层与治理层，业务侧按需接入 MCP Server（任意外部工具）、配置 OpenAI 兼容端点（自建 vLLM/Ollama/网关） | 并发异步调度、Redis 限流、Provider 适配、SSE 可观测、控制台可二次开发 |

**三个扩展点（一般只改配置或加模块，不动引擎核心）：**

1. **换工具**：内置工具在 `mcp_server/server.py` 新增/替换并在 `engine/tools.py` 注册定义与校验规则；外部工具在 `harness.yaml` 的 `external_mcp_servers` 声明后由注册表自动发现（`mcp__<server>__*` 通配）。


2. **换沙箱与验证**：改 `mcp_server/sandbox.py` 的镜像/挂载/限额与 `verify_task` 的验证命令（如 `pytest -q` → 自定义验收脚本）；不需要代码沙箱的业务可关闭 `verification`。
3. **换基准数据**：往 `benchmarks/tasks/` 按现有 `meta.json` 格式放任务；或直接通过 `POST /runs` 以 `prompt` + 工作区方式接入自己的业务任务。

> 配置层面已开放的开关：上下文策略、步数/时长/Token 上限、重试与退避、熔断阈值、工具超时、审批开关与受控工具、记忆开关与预算、只读并发、Mock 延迟等（见 `runtime_config.py`），实验时可逐项覆盖做 A/B。

---

## 快速开始

### 前置条件

- Linux 服务器，已安装 Docker 与 Docker Compose 插件（建议 ≥ 4 核、≥ 8GB 内存）。
- 宿主机创建数据目录。**容器内路径必须与宿主机路径一致**：MCP Server 通过 Docker Socket 创建兄弟沙箱容器，bind mount 使用宿主机路径。

```bash
sudo mkdir -p /opt/agentrun/data
sudo chown -R $USER:$USER /opt/agentrun
```

### 启动

```bash
cp .env.example .env
docker compose --profile build-only build sandbox   # 构建 agentrun-sandbox:latest（含 pytest）
docker compose build                                # 构建后端 / 前端镜像
docker compose up -d
docker compose ps
curl http://127.0.0.1:8000/api/v1/health
```

启动后访问：

- 控制台：`http://<your-server>:8080`
- Swagger API 文档：`http://<your-server>:8000/docs`

服务组成：

| 服务 | 说明 |
|---|---|
| `postgres`（`postgres:16-alpine`） | 运行态、检查点、工具快照、轨迹、Token 账本、记忆、审批、实验与 Judge |
| `redis`（`redis:7-alpine`） | 限流 Lua 滑窗、幂等键、租约锁、取消标记、SSE Pub/Sub、事件序号 |
| `kafka`（`apache/kafka:3.9.0`，KRaft 单节点） | 任务派发、轨迹事件与各自 DLQ |
| `api` | FastAPI 接入、查询、SSE、实验、Judge、Benchmark、记忆 |
| `worker` | Kafka 消费池 + 对账循环 + 引擎执行 + 记忆沉淀 + Judge 触发 |
| `trace-consumer` | 独立消费组批量落库轨迹与 Token 账本 |
| `mcp-server` | MCP 工具服务 + Docker 沙箱管理（挂载 docker.sock 与数据目录） |
| `web` | Nginx 托管前端并反代 `/api/`（SSE 关闭缓冲） |
| `sandbox`（`build-only` profile） | 仅用于构建沙箱镜像，不随 `up` 启动 |

> 首次启动自动从 `benchmarks/tasks/*/meta.json` seed 50 道 benchmark 任务。默认 Provider 为 `mock`（离线确定性模型），无需 API Key 即可跑通全链路；填入 DeepSeek / GLM Key 后无需改代码即可切换真实模型。

### 提交第一个任务

```bash
# 创建任务（Mock Provider）
curl -X POST http://127.0.0.1:8000/api/v1/runs \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: demo-001" \
  -d '{"task_id":"py-fix-001","provider":"mock"}'

# 查看轨迹 / SSE 实时流
curl http://127.0.0.1:8000/api/v1/runs/<run_id>/trace
curl -N http://127.0.0.1:8000/api/v1/runs/<run_id>/stream
```

---

## 配置说明

关键环境变量（完整列表见 `.env.example`）：

| 变量 | 说明 |
|---|---|
| `AGENTRUN_DATA_DIR` | 运行数据目录（默认 `/opt/agentrun/data`） |
| `AGENTRUN_DEFAULT_PROVIDER` | 默认执行 Provider（`mock` / `deepseek` / `glm` / `custom`） |
| `AGENTRUN_JUDGE_PROVIDER` | 默认 Judge Provider |
| `AGENTRUN_API_TOKEN` | 可选；设置后除公开端点外需 `X-API-Key` 或 `Authorization: Bearer`（比较使用 `hmac.compare_digest`，不再接受 URL `?token=`）；控制台侧边栏可填写 Token 存入 localStorage |
| `AGENTRUN_CORS_ORIGINS` | 可选；逗号分隔的允许来源，默认 `*` |
| `AGENTRUN_APPROVAL_TIMEOUT_SECONDS` | 可选；`waiting_approval` 超时自动拒绝并取消（默认 0=不超时） |
| `AGENTRUN_APPROVAL_REQUIRE_SEPARATE_ACTOR` | 可选；`true` 时审批人必须不同于提交人（按 actor 头/字段） |
| `AGENTRUN_PRIVACY_REDACT_TRACES` | 默认 `true`；轨迹事件写入前对常见凭据形态脱敏 |
| `AGENTRUN_RETENTION_TRACE_DAYS` / `RETENTION_RUN_DAYS` / `RETENTION_MEMORY_DAYS` | 保留期（天，0 关闭）；worker 周期清理 |
| `AGENTRUN_SANDBOX_MAX_CONTAINERS` / `SANDBOX_USER` | 沙箱容器并发上限（默认 8）/ 容器内运行用户（默认 root，可设如 `1000:1000`） |
| `DEEPSEEK_API_KEY` / `DEEPSEEK_MODEL` / `DEEPSEEK_BASE_URL` | DeepSeek（OpenAI 兼容） |
| `AGENTRUN_AUTH_REQUIRE_ROLES` | 默认 `false`（兼容开放模式）；`true` 时写操作必须携带并满足 `X-AgentRun-Roles`（`requester` / `approver` / `admin` / `viewer`）；**生产建议 `true`**，由网关注入角色头 |
| `AGENTRUN_PROJECT_MAX_CONCURRENT_RUNS` / `AGENTRUN_PROJECT_MAX_RUNS_PER_HOUR` / `AGENTRUN_PROJECT_MONTHLY_COST_USD` | 项目级配额服务端默认（默认 0 = 不限）；`project_quotas` 表可按项目覆盖；超限时创建 run / 实验返回 429 |
| `AGENTRUN_OTEL_ENABLED` / `AGENTRUN_OTEL_ENDPOINT` / `AGENTRUN_OTEL_SERVICE_NAME` | OpenTelemetry 追踪开关、OTLP/HTTP 地址、服务名（默认关闭，关闭时 no-op） |
| `AGENTRUN_GIT_COMMIT` | `true` 时所有 run 默认开启 git 提交（`git_commit_enabled`）；单次 run 的 `config.git_commit.enabled` 显式设置优先（可开可关） |
| `AGENTRUN_ALLOW_LOCAL_GIT_CLONE` | 默认 `false`；自定义任务 `workspace.type=git` 默认拒绝 `file://` 本地克隆（防止把宿主机其他目录克隆进沙箱），需要时显式开启；`ref` 仅允许 `[A-Za-z0-9._/-]` |
| `ANTHROPIC_API_KEY` / `ANTHROPIC_BASE_URL` / `ANTHROPIC_MODEL` / `ANTHROPIC_REASONING_EFFORT` | Anthropic Messages 原生适配（`type: anthropic`，默认 `claude-sonnet-4-5`）；`ANTHROPIC_REASONING_EFFORT` 可选 low/medium/high/xhigh |
| `GLM_API_KEY` / `GLM_MODEL` / `GLM_BASE_URL` | 智谱 GLM（OpenAI 兼容） |
| `CUSTOM_LLM_BASE_URL` / `CUSTOM_LLM_API_KEY` / `CUSTOM_LLM_MODEL` | 任意自定义 OpenAI 风格端点（vLLM / Ollama / 自建网关） |
| `WORKER_MAX_CONCURRENCY` | Worker 单进程并发任务数（默认 2） |
| `WEB_PORT` / `API_PORT` | 前端 / API 宿主机端口（默认 8080 / 8000） |

默认运行配置（`runtime_config.py`，请求与实验均可通过 `config` 深度合并覆盖并自动 clamp）：

```json
{
  "context": {
    "strategy": "optimized", "max_context_tokens": 24000, "reserve_output_tokens": 2048,
    "keep_recent_rounds": 3, "summary_token_budget": 600,
    "tool_output": { "tier1_trigger_tokens": 1500, "tier1_keep_tokens": 800,
                     "tier2_trigger_tokens": 6000, "tier2_keep_tokens": 400, "hard_keep_tokens": 200 },
    "enable_truncation": true, "enable_compaction": true, "enable_state_recovery": true
  },
  "limits": {
    "max_steps": 12, "max_run_seconds": 900, "max_tokens_per_run": 120000,
    "llm_max_retries": 2, "llm_backoff_base_seconds": 1.0, "llm_backoff_max_seconds": 20.0,
    "circuit_breaker_failures": 5, "rate_limit_max_wait_seconds": 30,
    "tool_timeout_seconds": 45, "max_tool_timeout_seconds": 120, "max_output_chars": 20000,
    "max_output_tokens": 2048, "max_cost_usd": 0.0
  },
  "verification": { "enabled": true, "timeout_seconds": 120 },
  "evaluation": { "judge": { "enabled": false, "provider": null, "model": null } },
  "memory": { "enabled": true, "write_enabled": true, "scope_mode": "category",
              "max_items": 3, "token_budget": 350, "min_confidence": 0.5, "tool": true },
  "planning": { "enabled": true },
  "tools": { "parallel_readonly": true, "max_repeated_calls": 3 },
  "approval": { "enabled": false, "tools": ["run_command"] },
  "harness": { "profile": "", "plugins": [] },
  "replay": { "mode": "full" },
  "mock_step_delay_seconds": 0.0
}
```

---

## Provider 适配：OpenAI 风格与自定义接口

配置文件 `config/providers.yaml`（支持 `${VAR}` 与 `${VAR:-default}` 环境变量插值）。

内置 profiles：

| Profile | 类型 | 默认模型 / 地址 | 说明 |
|---|---|---|---|
| `mock` | mock | `mock-coder-v1` | 离线确定性模型，按任务 `mock_plan` 执行，带 32K 窗口校验 |
| `deepseek` | openai_compatible | `deepseek-chat` @ `https://api.deepseek.com/v1` | 开启 `pass_reasoning_content`，多轮工具调用透传思考内容 |
| `glm` | openai_compatible | `glm-4-plus` @ `https://open.bigmodel.cn/api/paas/v4` | 可覆盖 `GLM_MODEL` |
| `claude` | anthropic | `claude-sonnet-4-5` @ `https://api.anthropic.com/v1` | 原生 Messages API：`ANTHROPIC_API_KEY` 启用；支持 extended thinking（`ANTHROPIC_REASONING_EFFORT`）与 tool_choice |
| `custom` | openai_compatible | 由 `CUSTOM_LLM_*` 环境变量决定 | 任意 OpenAI 风格端点（vLLM / Ollama / 自建网关） |

新增自定义端点只需加一个 profile，例如：

```yaml
profiles:
  my_endpoint:
    type: openai_compatible
    display_name: My OpenAI-style endpoint
    model: ${MY_MODEL:-my-model}
    base_url: ${MY_BASE_URL:-https://example.com/v1}
    api_key: ${MY_API_KEY:-}
    requires_api_key: true
    chat_path: /chat/completions
    headers: {}
    extra_body: {}
    context_window: 65536
    max_output_tokens: 4096
    pass_reasoning_content: false
    supports_tools: true
    rate_limit: { rpm: 60, tpm: 200000, window_seconds: 60 }
```

适配层细节（`providers/openai_compat.py`）：

- 统一内部消息结构：`system/user/assistant/tool`、`tool_calls`、`tool_call_id`、`reasoning_content`；
- `pass_reasoning_content=true` 时把 assistant 的 `reasoning_content` 原样回传；
- 工具参数 JSON 解析失败保留 `parse_error` 交由引擎回灌错误而非崩溃；
- usage 缺失时本地估算补齐；
- 错误归一化：429 → `RateLimitError`（解析 `Retry-After`）、超时 → `ProviderTimeoutError`、网络 → `NetworkError`、5xx → `ServerError`；401/403 → `AuthError`；上下文超限特征 → `ContextOverflowError`（触发深压缩重试）；其余 4xx → `InvalidRequestError`。

Anthropic 原生适配（`providers/anthropic.py`）：
- 内部消息 → Anthropic：system 提升为顶层 `system`；assistant `tool_calls` → `tool_use` 块；`role=tool` → `user.tool_result`（并发工具结果合并到同一条 user 消息）；function 工具 → `name/description/input_schema`；
- Anthropic → 内部响应：`text` → content、`thinking` → reasoning_content、`tool_use` → ToolCall、`stop_reason` → finish_reason；
- 请求参数：`tool_choice`（auto → `auto`、required → `any`、none → `none`、指定工具 → `{type: tool, name}`）；`reasoning_effort`（low/medium/high/xhigh → extended thinking `budget_tokens` 1024/2048/4096/8192，并保证 `max_tokens > budget`、`temperature=1.0`）；
- 流式：解析 `message_start / content_block_start / content_block_delta / message_delta`，text_delta 与 thinking_delta 走 `on_delta`，input_json_delta 聚合为 tool 参数。

Provider 健康与熔断：`providers/health.py` 的 `ProviderHealth` 按 Provider 名记录连续失败；`ProviderChain` 命中可重试错误时累计，达到 `breaker_failures` 打开熔断 `breaker_cooldown_seconds` 秒并跳过该 Provider（全部打开时仍尝试主 Provider）；成功一次即复位。`GET /providers/health` 返回熔断状态，`?probe=true` 额外发一次主动探测（`health_path` 或 `/models`，5s 超时，永不抛错）。

> 无 API Key 时可用仓库自带 `scripts/fake_openai_server.py` 模拟 DeepSeek 风格响应，验证鉴权、tools 下发、`reasoning_content` 多轮回传与 Token 账本链路。

---

## 上下文管理算法

规范消息永不被原地修改；每次 LLM 调用前构建派生 prompt（`context/manager.py`）。

`strategy=optimized`（默认）：

1. **结构分组**：保护 `system` 与初始 `user` 任务描述；`assistant(tool_calls) + tool...` 打包为完整轮次组；
2. **分档裁剪**：工具输出超过 `tier1_trigger_tokens` 保留头尾裁剪到 `tier1_keep_tokens`；
3. **分级加压**：仍超预算时，对旧轮次工具输出按 `tier2` 阈值继续压缩；
4. **完整轮次回收**：从最旧组开始整组回收（绝不拆散 tool_calls 与 tool 结果），生成有预算上限的摘要 `[Compacted history ...]`；
5. **强制深压缩重试**：Provider 抛出 `ContextOverflowError` 时降低保留窗口加压裁剪重试一次；
6. **关键运行态恢复**：已修改文件、文件变更、执行过的命令、上次验证失败日志尾部、失败次数、计划由检查点恢复并注入 system prompt。

`strategy=naive` 不裁剪、不回收、不注入运行态，仅用于基线对照：

```json
{ "context": { "strategy": "naive" } }
```

---

## Benchmark 与分层评估

- **50 道任务**（10 类缺陷 × 5 变体），每题由「仓库快照 + Issue + 隐藏单测 + 确定性 `mock_plan`」组成，详见 [`benchmarks/README.md`](benchmarks/README.md)。
- **第一层（确定性）**：隐藏测试在独立验证容器中运行 `pytest -q`，全部通过才算 `verification_passed=true`。
- **第二层（LLM Judge）**：输入 Issue / 最终回复 / 验证结果 / Diff，输出总分与 `correctness`、`regression_safety`、`explanation_quality` 三维 0–5 分；可在详情页按需触发，或在创建实验时勾选 `judge_enabled` 批量评估。
- **对照实验**：`POST /experiments` 批量提交；报告含通过率、平均 Token、平均耗时、Judge 均分、失败原因分布；`GET /experiments/compare?a=&b=` 输出 B−A 变化量、逐题通过变化与双方失败分布。
- **回放**：`full`（全量回放 LLM 响应 + 工具快照 + 验证结果，确定性零成本重跑）与 `tool_snapshot`（实时 LLM + 工具快照回放），用于验证改动不回归。

---

## API 一览（前缀 `/api/v1`）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/health` | DB / Redis / Kafka 健康检查与 MCP 工具列表 |
| GET | `/meta` | 默认 Provider、默认运行配置、事件类型与任务状态 |
| GET | `/providers` | Provider profiles（脱敏，仅 `api_key_configured`） |
| GET | `/harness/profiles` | Harness Profile 目录（工具集 / 审批 / 计划 / 验证 / 记忆 / 插件声明） |
| GET | `/stats/overview` | 总任务数、状态分布、通过率、平均 Token / 耗时 |
| GET | `/metrics` | Prometheus 文本指标（运行数 / 状态分布 / token / 成本 / 待审批数） |
| GET | `/benchmarks/tasks` | Benchmark 任务目录（`category` / `difficulty` / `search`） |
| GET | `/benchmarks/tasks/{task_id}` | 任务详情 |
| POST | `/tasks` | 注册自定义任务：`{id, project_id?, title?, category?, issue, test_command?, workspace?, config?}`；`workspace.type` 支持 `empty / files / local_dir / git` |
| GET | `/tasks` | 自定义任务列表 |
| POST | `/runs` | 创建任务：`{task_id, provider?, model?, config?, prompt?, project_id?}` 或内联 `task`；头 `Idempotency-Key`（同 key 不同 body 返回 409） |
| GET | `/runs` | 分页列表（`status` / `task_id` / `provider` / `project_id` / `limit` / `offset`） |
| GET | `/runs/{id}` | 任务详情、结果、diff、配置、最近 Judge |
| GET | `/runs/{id}/trace` | 轨迹事件 + Token 账本（`after_id` 增量；`limit` 默认 2000 上限 10000，返回 `last_id` / `has_more`） |
| GET | `/runs/{id}/checkpoints` | 检查点摘要列表；`/checkpoints/{step}` 获取完整状态 |
| GET | `/runs/{id}/stream` | SSE：`snapshot` → `run_event` → `end` |
| POST | `/runs/{id}/cancel` | 取消任务（排队/等待审批直接取消；运行中在步骤边界停止） |
| POST | `/runs/{id}/resume` | 从最新检查点续跑；可选 `{config}`；默认自动放宽导致失败的上限 |
| POST | `/runs/{id}/approve` | 人工审批：`{decision: "approved"\|"rejected", tool_call_id?, comment?, actor?}`，记录操作者与风险等级 |
| POST | `/runs/{id}/replay` | 回放：`{mode: "full"\|"tool_snapshot", config?}` |
| POST | `/runs/{id}/judge` | 对完成任务执行 LLM Judge |
| GET | `/runs/{id}/judgements` | Judge 记录列表 |
| POST | `/experiments` | 创建对照实验：`{name, project_id?, limit?, task_ids?, provider?, model?, config?, judge_enabled?}`（受项目配额约束） |
| GET | `/experiments` | 实验列表与进度摘要（`project_id` 过滤） |
| GET | `/experiments/{id}` | 实验报告（摘要 + 逐题结果 + 失败分布） |
| GET | `/experiments/compare?a=&b=` | A/B 对比 |
| GET | `/memories` | 长期记忆列表（`scope` / `kind` / `project_id` / `include_inactive` / `limit`） |
| DELETE | `/memories/{id}` | 软停用长期记忆（写审计 deactivated） |
| GET | `/memories/audit` | 记忆生命周期审计（`memory_id` / `action` / `project_id` / `limit`） |
| GET | `/providers/health` | Provider 熔断状态；`probe=true` 时附带主动探测结果 |
| GET | `/approvals/pending` | 跨 run 待审批收件箱：待审批 run、门控调用（risk/preview）、已决/未决状态（`project_id` 过滤） |
| GET | `/projects/{project_id}/quota` | 项目有效配额（覆盖行或服务端默认）与当前用量（活跃 run / 近 1 小时 run / 本月成本） |
| PUT | `/projects/{project_id}/quota` | 设置项目配额覆盖（admin）：`{max_concurrent_runs?, max_runs_per_hour?, monthly_cost_usd?}` |

---

## 目录结构

```
AgentRun/
├── backend/
│   ├── pyproject.toml / requirements.txt
│   ├── agentrun/
│   │   ├── api/main.py              # FastAPI 路由 + SSE + lifespan
│   │   ├── worker/runner.py         # Kafka 消费池、对账、续跑/回放编排、Judge 触发、记忆沉淀
│   │   ├── trace_consumer/runner.py # 独立消费组批量落库
│   │   ├── engine/
│   │   │   ├── loop.py              # 可恢复 Agent 主循环、验证闭环、审批/守卫/重试/熔断
│   │   │   ├── state.py / errors.py # 运行态与失败分类
│   │   ├── checkpoint.py        # 检查点增量编码（messages_delta + 回放解码）
│   │   │   ├── limiter.py           # Redis + Lua RPM/TPM 滑动窗口
│   │   │   ├── events.py            # Redis Pub/Sub + Kafka trace 批量发布（seq 区间分配 / flush）
│   │   │   ├── tools.py             # ToolProxy：校验/权限/超时/快照回放
│   │   │   ├── replay.py            # 录制 LLM 响应回放 Provider
│   │   │   └── lock.py              # Redis 租约锁
│   │   ├── context/                 # manager.py 预算/裁剪/轮次回收/稳定前缀；compactor.py 模型摘要压缩
│   │   ├── providers/               # base / openai_compat / anthropic / mock / registry / chain / health / errors
│   │   ├── mcp_server/              # FastMCP 工具服务 + Docker 沙箱管理（symlink 防护 / 容器上限 / 非 root）
│   │   ├── harness/                 # 可插拔 Harness 层（精简内核外的治理壳）
│   │   │   ├── runtime.py           # Profile 加载/合并（mtime 热加载）+ 策略装配 + 插件/外部工具白名单
│   │   │   ├── gates.py             # ApprovalGate / VerificationGate / 记忆块合并（从 loop 下沉）
│   │   │   ├── subagent.py          # 子 Agent（spawn_agent）独立上下文只读子循环
│   │   │   ├── skills.py            # 渐进披露 Skills：索引注入 + skill 工具按需加载
│   │   │   ├── policies.py          # 审批 / 循环守卫 / 白名单 / 只读并发 / 权限规则引擎
│   │   │   ├── risk.py              # 审批风险分级/预览 + 轨迹脱敏
│   │   │   ├── plan.py              # 内置 update_plan 计划工具
│   │   │   ├── memory_tool.py       # 内置 memory 工具（/memories 虚拟文件系统）
│   │   │   ├── hooks.py             # 生命周期 Hook 总线（决策 Hook / 优先级 / 超时 / 错误隔离）
│   │   │   ├── plugins.py           # 外部插件加载（module.path:register）
│   │   │   ├── spec.py              # Profile 声明式 Schema
│   │   │   └── examples/            # audit_log 示例插件
│   │   ├── eval/                    # judge.py + report.py
│   │   ├── memory.py                # 长期记忆 BM25 检索/合并/TTL/审计/注入/沉淀（项目作用域）
│   │   ├── tasks.py                 # 自定义任务工作区物化与元数据解析
│   │   ├── tool_registry.py         # 工具注册表：内置工具 + 外部 MCP 工具发现与路由
│   │   ├── retention.py             # 运行/轨迹/记忆保留期清理
│   │   ├── progress.py              # 长周期进度契约 AGENTRUN_PROGRESS.md + clean-state 检查
│   │   ├── git_ops.py               # 可选 git 集成：baseline 初始化与成功提交
│   │   ├── telemetry.py             # 可选 OpenTelemetry 追踪（no-op 降级）
│   │   ├── auth.py                  # 角色体系（requester / approver / admin / viewer）
│   │   ├── models.py / db.py / serializers.py / benchmarks.py / workspace_diff.py
│   │   └── config.py / runtime_config.py / prompts.py / mcp_client.py（MCPClientPool）/ quotas.py
│   └── tests/                       # 127 个本地单元测试（Harness / 安全 / 上下文 / Provider / 子 Agent / Skills / 流式 / git / 遥测 / 角色 / 性能）
├── benchmarks/
│   ├── build_tasks.py               # 50 题生成器 + starter/fixed 双向校验
│   ├── README.md
│   └── tasks/py-fix-001 ... 050/    # meta.json + repo/ + tests/
├── backend/alembic.ini              # Alembic 迁移配置
├── backend/migrations/              # 迁移脚本（0001_baseline + 0002_memory_governance）
├── config/providers.yaml            # OpenAI 兼容 / 自定义 Provider profiles
├── config/harness.yaml              # 声明式 Harness Profile（工具/审批/计划/验证/记忆/插件）
├── docker/                          # backend.Dockerfile、sandbox.Dockerfile
├── frontend/                        # React 18 + Vite + TypeScript 控制台
├── scripts/
│   ├── e2e_smoke.py                 # 端到端冒烟测试（Mock，36 项）
│   ├── e2e_real_model.py            # 真实模型端到端冒烟（10 项：工具循环/重放/严格审批/职责分离）
│   ├── e2e_stability.py             # 稳定性与治理巡检（6 项：主动探测/BM25 轨迹/真实模型子 Agent/并发/取消/审批超时）
│   ├── fake_openai_server.py        # 假 OpenAI 兼容服务（无 Key 集成测试）
│   ├── diagram_kit.py               # SVG 绘图小工具（配色 / 图标 / 圆角连线 / 溢出检查）
│   ├── render_guide_diagrams.py     # 10 张小白指南图（docs/assets/guide-*.svg）
│   ├── build_docs.py                # 由 GUIDE.md 生成 docs/index.html 与 docs/guide/index.html
│   └── render_diagrams.py           # 一次生成 docs/assets/*.svg 全部架构图
├── docs/
│   ├── index.html                   # 在线文档站首页（GitHub Pages，main /docs）
│   ├── guide/GUIDE.md               # 项目指南源文件（Markdown）→ docs/guide/index.html
│   ├── .nojekyll
│   └── assets/                      # 24 张 SVG（14 系统图 + 10 指南图）
│       ├── architecture.svg         # 架构总览（README 主图）
│       ├── harness / memory / tools / approval / context / sandbox / provider / eval / tasks / subagent / streaming / git / telemetry .svg
│       └── guide-concepts / journey / deploy / data / config / governance / resume / events / failures / testing .svg
├── docker-compose.yml
├── .env.example
└── README.md
```

---

## 测试与验证

### 本地单元测试（127 passed）

```bash
cd backend && pytest -q
# 127 passed
```

覆盖：上下文分档裁剪、`naive` 对照、完整轮次回收后 tool_call 配对不变量、旧工具结果占位符清理、模型摘要压缩（compactor）、旧 reasoning 清理、压缩前记忆落盘提醒、运行态注入、预算取 min、动态状态不污染 system 稳定前缀；OpenAI 兼容请求构造 / 工具调用解析 / 错误映射 / 超时 / 缺失 Key；Mock 计划与窗口溢出；YAML 环境变量插值；ToolProxy 路径穿越 / 权限边界 / 超时钳制 / 快照回放 / 外部 MCP 路由；Harness Profile 解析与「只能收紧不能放宽」上限语义、权限规则引擎（allow/ask/deny + protected_paths）、危险命令升级审批、审批风险分级与预览、审批超时上限、Hook 决策语义（block / rewrite / 优先级短路）与超时/错误隔离、外部插件白名单、Profile 绑定 Provider/模型与热加载、计划工具校验；安全回归（`search_code` / `workspace_diff` / `verify_task` 拒绝 symlink 逃逸、项目指令加载拒绝 symlink、memory 工具路径穿越与 symlink 拒绝、memory 工具按开关暴露、日志脱敏）；Provider fallback 链；项目级记忆 scope；工具注册表与 `mcp__server__*` 通配符解析；子 Agent 独立上下文/只读工具限制/摘要截断；git baseline 与提交（含禁用 hooks）、长周期 progress 往返与 clean-state 门控；OpenTelemetry no-op 与 InMemory span、Alembic baseline 迁移可加载与无 alembic 回退；角色解析/层级/强制模式与兼容模式；流式增量合并（400 字符/250ms 阈值、只走 SSE 不落 trace）与缓冲重置；`AGENTRUN_GIT_COMMIT` 服务端默认与单次覆盖；BM25 检索（标识符拆分/中文二元组、相关文档排序高于无关文档）、记忆 TTL 过滤与合并阈值、`memory` 配置归一化；Skills 索引导入与按需加载、未知/穿越/非 md 资源拒绝；Anthropic 请求翻译（system 提升、tool_use/tool_result、并发 tool_result 合并、tool_choice、extended thinking）、Anthropic SSE 聚合；OpenAI 侧 tool_choice / reasoning_effort / response_format；Provider 熔断跳过与冷却恢复、健康探测；增量检查点编码/解码/全量回退；事件批量发送与 flush、多 run 共享发布器按 run 分段分配 seq；MCP 连接池复用与过期回收；沙箱 ripgrep 优先与回退；循环守卫只计连续重复（交错 read/edit 不误判）；trace consumer 畸形消息直投 DLQ；git 工作区克隆策略（默认禁 file://、ref 校验）；子 Agent token/成本计入父 run 预算。

### Benchmark 生成校验

```bash
python benchmarks/build_tasks.py --validate
# validated 50 tasks, failures=0
```

### 端到端冒烟（Mock 36/36；真实模型 10/10；稳定性 6/6）

```bash
python scripts/e2e_smoke.py --base-url http://127.0.0.1:8000/api/v1 \
  --roles admin,approver,requester   # 服务端开启 AGENTRUN_AUTH_REQUIRE_ROLES=true 时
```

```
36/36 checks passed
[PASS] health & dependencies — status=ok, db=ok, redis=ok, kafka=ok
[PASS] benchmark catalog >= 50 tasks — total=50, categories=10
[PASS] idempotent run creation — first=201, replay=200, same id
[PASS] mock run succeeds with verification — tokens=9022, steps=4
[PASS] workspace diff captured — diff_len=264
[PASS] async trace + token ledger persisted via Kafka consumer — events=23, token_rows=4
[PASS] full replay (LLM responses + tool snapshots + verifications) — status=succeeded, replayed_tools=3, tokens=9022
[PASS] failure (step_limit) -> checkpoint resume -> success — first=step_limit@2 then succeeded resume_count=1
[PASS] running cancellation (Redis flag) + resume from checkpoint — cancelled=cancelled, checkpoints=2, resumed=succeeded
[PASS] SSE live stream (snapshot + live events + end) — live_events=24
[PASS] streaming emits coalesced llm.delta events over SSE — delta_chunks=1, chars=77
[PASS] experiment batch + LLM Judge layer — pass=3/3, avg_judge=4.5
[PASS] experiment comparison report — A_pass=3/3, B_pass=3/3
[PASS] harness profile catalog — default=coding, profiles=['coding', 'coding_audit', 'coding_strict', 'read_only_analysis']
[PASS] harness profile drives approval gate — paused=waiting_approval -> approved -> succeeded
[PASS] approvals require approver role (requester cannot approve)
[PASS] separation of duties: requester actor cannot approve own run even with approver role
[PASS] a separate approver can decide the gated run
[PASS] harness plugin hooks emit trace events — hooks=['run.finish', 'run.start', 'tool.after', 'verification.finished']
[PASS] read-only harness blocks write tools (whitelist policy) — status=succeeded, blocked=['edit_file']
[PASS] prometheus metrics endpoint — HTTP 200, bytes=1730
[PASS] custom task registration — HTTP 201
[PASS] custom task catalog — HTTP 200
[PASS] inline custom task run — HTTP 201, status=succeeded, type=custom
[PASS] approval request carries risk + preview — gated=1
[PASS] sub-agent spawns with isolated read-only loop — HTTP 201, status=succeeded, steps=1
[PASS] git baseline + commit on success — HTTP 201, status=succeeded, git=True/True
[PASS] progress clean-state gate blocks completion on blockers — HTTP 201, status=failed, blocked_events=11
[PASS] role policy: viewer is read-only, requester can submit — view GET=200, view POST=403, requester POST=201
[PASS] approvals inbox endpoint — HTTP 200, pending=0
[PASS] project quota override enforced with 429 — PUT=200, first=201, second=429, detail=quota
[PASS] metrics expose tool / failure / judge dimensions — HTTP 200, bytes=1730
[PASS] skills load body on demand via `skill` tool — HTTP 201, status=succeeded, skill_calls=1
[PASS] memory audit endpoint — HTTP 200, rows=2
[PASS] provider health endpoint exposes breaker state — HTTP 200, providers=5
[PASS] incremental checkpoints stored and decoded transparently — checkpoints=5, incremental=4, decoded_messages=9
```

> 实测环境：部署服务器 `docker compose`（Postgres 16 / Redis 7 / Kafka 3.9 / API / Worker / TraceConsumer / MCP / Web），mock Provider。新增检查覆盖 `/metrics`、自定义任务注册与目录、内联 `task` 运行、审批请求带 `risk` + `preview`；上线前工程项又补了 8 项：流式增量（`llm.delta` 合并事件）、子 Agent、git 提交、progress clean-state 门控、角色（viewer 只读 / requester 可提交）、审批收件箱、项目配额 429、指标新维度。本轮 e2e 还暴露并修复了 2 个问题（幂等预占的 run_id 与入库 run_id 不一致导致重放 409、`/metrics` 分组表达式在真实 PostgreSQL 上必须复用同一表达式对象）；部署环境已切到 `AGENTRUN_AUTH_REQUIRE_ROLES=true` + `AGENTRUN_APPROVAL_REQUIRE_SEPARATE_ACTOR=true` 并完成一次 `alembic upgrade head`（已有库补列 + `project_quotas` 建表）；第四轮再补 4 项 e2e：Skills 按需加载、记忆审计接口、Provider 健康/熔断端点、增量检查点存取与透明解码（迁移升至 `0002_memory_governance`，新增 `memories.expires_at/updated_at` 与 `memory_audit` 表）；第五轮（真实模型巡检）补 3 项审批治理检查（requester 无审批角色 403、职责分离下同 actor 即使有 approver 角色仍 403、独立审批人可裁决），并新增真实模型脚本 `scripts/e2e_real_model.py`（对 qwen4-35b-a3b 端点：工具循环修复并通过隐藏单测、全量回放、严格审批自动批准、职责分离 403）。
> 稳定性巡检 `scripts/e2e_stability.py` **6/6**：Provider 主动探测、记忆召回轨迹携带 BM25 模式与分数、真实模型子 Agent 隔离只读循环、3 个并发 run 独立完成、真实模型运行中取消、审批超时自动拒绝并取消（`approval.expired`）。

### 已实测的关键安全与治理特性

- **Docker 沙箱隔离**：容器内连接外网报 `Network is unreachable`；`sleep 5` 在 1s 超时下 137 强杀；写 `/etc` 返回 `Read-only file system`；`NetworkMode=none`、512MB 内存、1 核、64 PID、`CapDrop=ALL`、`no-new-privileges`；任务结束无残留容器。
- **并发实验**：4 任务并发全部成功、Judge 4/4 完成。
- **死信队列**：非法消息进入 `agentrun.runs.dlq`，不阻塞正常任务。
- **限流**：Redis + Lua 滑窗正确拒绝超出 RPM / TPM 的请求。
- **Harness 治理**：长期记忆写入 / 召回 / 停用；审批通过恢复、拒绝回灌；`update_plan` 计划持久化；重复工具调用被守卫拦截并最终以 `tool_loop` 失败。
- **可插拔 Harness**：`coding_strict` Profile 无需在请求写审批配置即触发 `waiting_approval`，批准后从检查点恢复并验证通过；`coding_audit` Profile 加载示例插件并在轨迹中产生 `harness.plugin`（run.start / tool.after / verification.finished / run.finish）；`read_only_analysis` Profile 将越权的 `edit_file` 以 `harness.policy_blocked` 拦截并回灌模型，任务仍可收敛。
- **Provider 适配**：假 OpenAI 服务端到端验证 Bearer 鉴权、tools 下发、`reasoning_content` 多轮回传、usage 落账。

---

## 已知限制与路线图

- **基准任务为合成任务**：当前 50 题是小型、确定性的合成 Python 仓库（参考 SWE-bench 形式），不等同于 SWE-bench 真实仓库难度；已提供 `POST /tasks` 自定义任务入口（`empty / files / local_dir / git` 工作区 + 可选 `test_command`），可接入真实小仓库。
- **实时性**：Kafka trace 写入有亚秒级批量延迟；前端通过 SSE 获得即时事件，断线重连自动快照补偿。
- **回放语义**：`full` 回放依赖源运行 trace 已完全落库；`tool_snapshot` 模式验证结果来自录制。
- **取消粒度**：取消在步骤边界生效（LLM 请求进行中需等待返回）。
- **认证**：单用户 API Token（可选）+ 网关透传角色头（`requester / approver / admin / viewer`），项目级并发 / 频率 / 月成本配额（服务端默认 + 按项目覆盖）；未做完整账号体系与计费账单，生产建议在前端网关加 TLS 与 SSO。
- **竞态边界**：工具调用轮次内崩溃会从上一检查点重放该轮（至少一次语义），`edit_file` 的 `replace` 对已生效修改会因 `old_str` 不匹配报错，不会静默重复修改；极端场景可改用幂等 patch 工具。
- **路线图**：真实仓库任务导入（大仓库 tar/分支）、Kubernetes Job 沙箱、多租户与配额账户体系、多级审批与审批策略 DSL、记忆结构化沉淀与向量检索、沙箱 socket 隔离/受控出网。

---

## 文档

- **在线文档站**：<https://blankbrains.github.io/AgentRun/> —— 首页导航 + [项目指南](https://blankbrains.github.io/AgentRun/guide/)（小白向完整指南，17 章 + 5 附录，21 张图、27 张表）
- **指南源码**：[`docs/guide/GUIDE.md`](docs/guide/GUIDE.md)（改内容改这里，再跑 `python scripts/build_docs.py` 重新生成 HTML）
- **架构图**：`docs/assets/` 共 24 张（14 张系统分主题图 + 10 张小白指南图），由 `scripts/render_diagrams.py` / `scripts/render_guide_diagrams.py` 生成，内置文字溢出检查

- [`docs/assets/architecture.svg`](docs/assets/architecture.svg) —— 架构总览矢量图（由 `scripts/render_diagrams.py` 生成）。
- `docs/assets/{harness,memory,tools,approval,context,sandbox,provider,eval,tasks}.svg` —— 各主题分图，配套图中标注的实现说明见本文对应章节。
- [`scripts/render_diagrams.py`](scripts/render_diagrams.py) + [`scripts/diagram_kit.py`](scripts/diagram_kit.py) —— 全部图的生成器（纯 SVG，无第三方依赖，内置卡片文字溢出检查）。
- [`benchmarks/README.md`](benchmarks/README.md) —— 基准任务格式、生成与校验方式。
- `config/harness.yaml` —— 声明式 Harness Profile 配置，含注释说明。
- 代码内注释与模块 docstring 说明各扩展点契约（`agentrun/harness/*`、`agentrun/engine/tools.py`、`agentrun/mcp_server/*`）。

## License

[MIT](LICENSE)
