# AgentRun 项目指南

> 这是一份写给**第一次接触 Agent / Agent Harness** 的读者的完整指南：不要求你先懂 LangChain、LangGraph 或任何框架，只要会一点 Python 和 HTTP 就能从第一行读到最后一行。
>
> 阅读顺序建议：先读「一～五」建立直觉，再按需跳到具体章节。每一章开头都有一句「这一章讲什么」，每一张图下面都有文字说明——**图是提纲，文字是解释**，两者配合看。
>
> 配套资源：[GitHub 仓库](https://github.com/blankbrains/AgentRun) · [README](../README.md) · 24 张架构图的索引在[附录 A](#附录-a架构图索引)。

---

## 目录

- [一、先读懂四个词：它到底在解决什么问题](#一先读懂四个词它到底在解决什么问题)
- [二、前置知识：读之前最好知道的几件事](#二前置知识读之前最好知道的几件事)
- [三、项目定位与整体架构](#三项目定位与整体架构)
- [四、技术栈与九容器部署](#四技术栈与九容器部署)
- [五、核心概念速查表](#五核心概念速查表)
- [六、一次任务的完整生命周期](#六一次任务的完整生命周期)
- [七、上下文工程与长期记忆](#七上下文工程与长期记忆)
- [八、Harness 治理层：可插拔的策略壳](#八harness-治理层可插拔的策略壳)
- [九、安全与治理：四道防线](#九安全与治理四道防线)
- [十、任务接入与评测闭环](#十任务接入与评测闭环)
- [十一、观测、事件与回放](#十一观测事件与回放)
- [十二、模型接入（Provider 适配）](#十二模型接入provider-适配)
- [十三、配置体系与 API 一览](#十三配置体系与-api-一览)
- [十四、故障排查与上线检查清单](#十四故障排查与上线检查清单)
- [十五、测试体系与扩展开发](#十五测试体系与扩展开发)
- [十六、代码阅读顺序与常见疑问](#十六代码阅读顺序与常见疑问)
- [十七、已知限制与路线图](#十七已知限制与路线图)
- [十八、术语表](#十八术语表)
- [附录 A：架构图索引](#附录-a架构图索引)
- [附录 B：数据模型与关键表](#附录-b数据模型与关键表)
- [附录 C：断点操作对照（续跑 / 回放 / 审批恢复）](#附录-c断点操作对照续跑-回放-审批恢复)
- [附录 D：保留期与配额](#附录-d保留期与配额)
- [附录 E：文档维护说明](#附录-e文档维护说明)

---

## 一、先读懂四个词：它到底在解决什么问题

**这一章讲什么**：为什么会有「Agent」这个词、为什么直接调大模型不够、AgentRun 在中间扮演什么角色。读完这一章你会知道后面每一章要解决的是哪个具体问题。

### 1.1 从「一次对话」到「一个任务」

平时用 ChatGPT 这类产品，本质是**一次 LLM 调用**：你发一段话（prompt），模型回一段话（completion），结束。它没有记忆、不能动你的文件、不会自己查资料。

而如果你想要的是「**帮我修一下这个仓库里的 bug**」，一次对话远远不够：

1. 模型得先**看仓库结构**（要知道有哪些文件）；
2. **读**出问题相关的文件；
3. **改**代码（模型本身只会输出文字，真正写文件需要一个能执行动作的运行时）；
4. **跑**测试看看改对没有；
5. 测试**失败**了，根据报错**再改**，再跑……
6. 可能重复很多轮，甚至跑上几十分钟。

这种「**模型自己决定下一步做什么，运行时真的去做，再告诉模型结果**」的循环，就是 **Agent**；而把多轮串联起来、可能跑很久、可能中途失败或需要人审批的任务，叫**长周期任务（long-horizon task）**。

![guide-concepts](../assets/guide-concepts.svg)

> **图 1：四个核心词的关系** —— 左上是「一次 LLM 调用」和「一个 Agent 任务」的差别；左下把 LLM、Agent、Harness、长周期任务各用一句话解释清楚；右上五个坑是「裸调模型」一定会踩的；右下是 AgentRun 分层的六层位置图。

### 1.2 Harness 是什么：套在 Agent 外面的护栏

**Harness** 这个词本意是「马具 / 安全带」。在 AI 工程里，它指的是**包在 Agent 核心循环外面的那一整套配套**：约束、预算、沙箱、记忆、上下文压缩、检查点、审批、观测……

一句话区分：

- **模型**负责**思考**（输出「我要调用 read_file(path='app/service.py')」）；
- **Harness** 负责**约束、执行、验证、沉淀**（检查能不能调、真的去读、把结果给你、记住这次经验）。

所以 AgentRun 不是「又一个模型」，也不是「又一个 LangChain」，它是**一个 Agent 的运行底座与治理平台**：给定一个任务，它负责让模型安全、可控、可恢复、可观测地把任务做完。

### 1.3 为什么不能「裸调模型」：五个一定会踩的坑

如果你自己写一个 `while` 循环反复调模型 + 执行工具，很快就会遇到下面这些问题。AgentRun 的绝大多数设计，都是为了逐一解决它们：

| 坑 | 现场表现 | AgentRun 的答案 | 对应章节 |
|---|---|---|---|
| ① 死循环 | 模型反复调同一个工具，账单一直涨 | 循环守卫（连续同签名拦截）+ 步数/Token/成本预算 | [第七章](#七上下文工程与长期记忆)、[第八章](#八harness-治理层可插拔的策略壳) |
| ② 跑飞了 | 模型执行 `rm -rf` 或改了测试文件来「骗过」验证 | 权限规则 + 受保护路径 + 危险命令升级审批 + Docker 沙箱 | [第九章](#九安全与治理四道防线) |
| ③ 上下文爆了 | 几十轮工具输出把窗口塞满，模型开始胡言乱语 | 五阶段预算压缩 + 稳定前缀 | [第七章](#七上下文工程与长期记忆) |
| ④ 中途挂了 | 进程重启 / 超时 / 断网，前面做的全白做 | 每步检查点 + 续跑 + 取消 | [第六章](#六一次任务的完整生命周期) |
| ⑤ 说不清做了什么 | 出错时无法复盘，只能猜 | 全量轨迹事件 + 工具快照 + 确定性回放 | [第十一章](#十一观测事件与回放) |

### 1.4 读这份指南前，先记住一个类比

把 AgentRun 想成一个**外包项目管理系统**：

- **你** = 客户：提需求（提交任务）、看进度、在关键节点签字（审批）。
- **FastAPI** = 前台：收需求、登记、给个受理号（run_id），然后转给后台。
- **Kafka** = 待办池：所有需求按顺序排队，不会因为前台忙就丢掉。
- **Worker** = 项目经理：从待办池领活、开工、催进度、记账。
- **AgentEngine** = 干活的人：一轮一轮地「看资料 → 动手 → 检查 → 记录」。
- **Harness** = 公司规章与质检：能干什么、不能干什么、花钱上限、出事怎么补救。
- **Docker 沙箱** = 带监控的隔离工位：只能在指定房间干活，工具和材料有限，干完就清场。
- **PostgreSQL / Redis / Kafka** = 档案室 / 白板 / 传话管道。

后面所有内容，都可以放回这个类比里理解。

### 1.5 为什么需要 AgentRun：四类硬问题

让一个 Agent 在笔记本上跑通一次 Demo 很容易；让它作为**服务端任务**可靠地跑上几分钟、几十步、上百次工具调用，是另一回事。真实业务会遇到四类硬问题：

| 问题 | 朴素实现的后果 | AgentRun 的做法 |
|---|---|---|
| 长耗时同步请求超时、中断丢进度 | HTTP 超时、任务重提、状态丢失 | 接入与执行解耦（Kafka + Worker 池）；运行态与检查点持久化；支持取消与续跑 |
| 多轮工具调用撑爆上下文 | 直接报错，或盲目截断丢掉关键状态 | 五阶段上下文预算压缩；完整工具轮次回收；关键运行态独立恢复注入 |
| 模型直接改代码 / 执行命令不安全 | 误删文件、命令注入、资源打满 | MCP 工具代理层校验 + Docker 沙箱（禁网 / 只读根 / 限额 / 超时强杀）+ 自动测试验证闭环 |
| 调优全靠感觉、改动无法量化回归 | 换个模型 / 改个 prompt 不知道有没有变差 | 轨迹录制、确定性回放、双层评估、A/B 对照实验 |

一句话：**它继承「极简核心循环 + 扩展解耦」的 Agent 设计思想，补上了生产化必需的四类系统能力——并发持久化、上下文硬约束、沙箱隔离验证、可回放评估。**

---

## 二、前置知识：读之前最好知道的几件事

**这一章讲什么**：用尽量短的一段话，补上后面会反复出现的名词。已经熟悉的读者可以跳过。

| 名词 | 一句话解释 | 在 AgentRun 里对应什么 |
|---|---|---|
| HTTP / REST | 浏览器和服务器用「请求-响应」通信 | 所有接口都是 `GET/POST /api/v1/...` |
| WebSocket / SSE | 服务器主动持续往客户端推消息；SSE 更简单，就是一条不断开的长 HTTP 响应 | 前端实时时间线用 SSE |
| 消息队列 Kafka | 一个「先写进日志，谁要看谁去读」的管道，生产者和消费者解耦 | `agentrun.runs`（派任务）、`agentrun.trace`（传事件） |
| Redis | 内存数据库，读写极快，支持过期时间、原子自增、发布订阅 | 锁、限流滑窗、幂等键、取消标记、事件推送 |
| 关系数据库 PostgreSQL | 表格形式持久化，支持事务、JSON 字段 | 所有任务、检查点、轨迹、记忆、审批 |
| Docker 容器 | 把一个程序连同它的运行环境打包成隔离的小盒子 | 每个任务一个沙箱容器，用完即删 |
| JSON Schema | 用 JSON 描述「一个工具需要哪些参数」 | 每个工具的定义 `parameters` |
| JWT / Bearer / Header | 请求头里带凭证或身份 | `X-API-Key`、`X-AgentRun-Roles`、`X-AgentRun-Actor` |
| 懒加载 / 渐进披露 | 先给目录，需要时再展开细节 | Skills：system prompt 只放索引，用到才读正文 |
| 熔断（circuit breaker） | 连续失败就暂时别再调了，避免拖垮 | 工具连续失败、Provider 连续失败都会熔断 |
| 滑动窗口限流 | 用一段时间窗口统计次数/字节数，超了就拒绝 | Redis + Lua 实现的 RPM / TPM 限流 |
| 幂等 | 同样的请求发多次，效果和发一次一样 | `Idempotency-Key`：重复提交返回同一个 run |

**工具方面**：会 `curl`、会看 `docker logs`、会写几行 Python 就够；不需要会前端，不需要会 Kafka 原理。

---

## 三、项目定位与整体架构

**这一章讲什么**：AgentRun 提供什么、不提供什么；一张图看清请求怎么流动；为什么这样分层。

### 3.1 AgentRun 是什么

一句话：**长周期 Agent 异步执行引擎与 Harness 治理平台**。

它做五件事：

1. **异步执行**：任务提交后立刻返回，后台 Worker 真正去跑，不阻塞调用方；
2. **可恢复**：每一步存检查点，失败、取消、审批暂停后都能从断点接着跑；
3. **有治理**：工具白名单、权限规则、审批、预算、循环守卫、沙箱隔离、审计脱敏；
4. **能沉淀**：长期记忆 / 计划 / 进度契约，让后面的任务复用前面的经验；
5. **可评测**：自带 50 道基准题、隐藏单测验证、LLM Judge、对照实验、确定性回放。

它**不**做的事（避免误解）：

- 不是一个通用聊天机器人 UI（虽然有个观测控制台，但核心是 API）；
- 不是模型本身，也不训练模型；它通过 Provider 适配器调用外部模型（OpenAI 兼容 / Anthropic）；
- 不是 K8s 级别的多租户 SaaS；当前是单机 Docker Compose 部署，适合内部平台或小规模业务。

### 3.2 一条请求的完整路径（同步 vs 异步）

```
客户端 --POST /runs--> FastAPI --写库--> PostgreSQL
                         |-- 发 Kafka agentrun.runs --> Worker（后台）
客户端 <--201 run_id-- FastAPI
Worker --跑引擎--> 调工具（MCP）--> 沙箱容器
Worker --发事件--> Redis Pub/Sub --> SSE --> 浏览器
Worker --发事件--> Kafka agentrun.trace --> trace-consumer --> PostgreSQL
```

关键点：

- **提交是异步的**：`POST /runs` 只负责「收下并登记」，不等模型跑完就返回 `201`；
- **查询是自由的**：之后可以轮询 `GET /runs/{id}`，也可以订阅 SSE `/runs/{id}/stream` 实时看；
- **事件走两路**：Redis 给前端即时推送（快、可丢），Kafka 给落库（稍慢、但最终一致）。

### 3.3 系统总览图怎么读

![architecture](../assets/architecture.svg)

> **图 2：AgentRun 架构总览** —— 从上到下依次是：01 客户端 → 02 FastAPI 接入（REST + SSE）→ 03 Kafka 总线 → 04 Worker 执行层（左列 Worker 生命周期，中列 AgentEngine 六步循环，右列 Harness 治理层）→ 底部 05 存储、06 模型/工具/沙箱、07 轨迹与评测。灰色虚线表示「间接调用/异步」。

读图提示：

- 真正「同步」的只有在 `02` 内部的那条链路（API 收到请求到返回）；
- `04` 里中间的「精简内核」和右边的「Harness 治理层」是**双向箭头**——内核每一步都会问治理层「这能不能做」；
- 最底下三列（05/06/07）是所有上层共用的基础设施。

### 3.4 代码目录地图

```
AgentRun/
├── backend/agentrun/           ← 后端全部 Python 代码
│   ├── api/main.py             ← FastAPI 路由 + SSE + 启动/关闭
│   ├── worker/runner.py        ← Kafka 消费、加锁、对账、续跑、收尾
│   ├── engine/                 ← 执行内核：loop.py 主循环、tools.py 工具代理、events.py 事件、limiter.py 限流、checkpoint.py 检查点
│   ├── harness/                ← 治理层：Profile、策略、审批门控、Hook、插件、子 Agent、Skills
│   ├── context/                ← 上下文压缩：manager.py 五阶段、compactor.py 模型摘要
│   ├── providers/              ← 模型适配：openai_compat.py、anthropic.py、mock.py、chain.py、health.py
│   ├── mcp_server/             ← MCP 工具服务 + Docker 沙箱管理（sandbox.py）
│   ├── eval/                   ← LLM Judge、实验报告
│   ├── trace_consumer/         ← 独立进程：Kafka trace 批量落库
│   ├── memory.py / quotas.py / tasks.py / progress.py / git_ops.py / telemetry.py / auth.py
│   └── models.py / config.py / runtime_config.py / db.py
├── frontend/                   ← React 18 + Vite + TS 观测控制台
├── config/providers.yaml       ← 模型 Provider 清单
├── config/harness.yaml         ← 声明式 Harness Profile
├── benchmarks/tasks/           ← 50 道基准题（每题 meta.json + repo/ + tests/）
├── docker-compose.yml          ← 9 个容器
├── docs/                       ← 你正在看的文档站与 24 张图
└── scripts/                    ← e2e 脚本、测试脚本、画图脚本、文档构建脚本
```

**读代码建议顺序**（对应「十六、代码阅读顺序」有更细的说明）：`config.py` → `runtime_config.py` → `models.py` → `api/main.py` 的 `create_run` → `worker/runner.py` 的 `process_run` → `engine/loop.py` 的 `_run_step` → `harness/runtime.py` → `engine/tools.py` → `mcp_server/sandbox.py`。

### 3.5 核心模块职责

| 模块 | 职责 |
|---|---|
| `api/main.py` | FastAPI 路由：任务创建/查询/取消/续跑/审批/回放/Judge、SSE、实验、Benchmark、记忆、配额、指标 |
| `worker/runner.py` | Kafka 消费池、租约锁、心跳、对账、续跑/回放编排、Judge 触发、记忆沉淀、周期事件 flush |
| `engine/loop.py` | 可恢复 Agent 主循环：上下文构建、限流、LLM 重试、工具调度、审批门控、循环守卫、验证闭环、熔断、检查点 |
| `engine/state.py` / `engine/errors.py` | RunState（消息、运行态、计划、工具日志、检查点序列化）与失败分类 / 熔断器 |
| `engine/checkpoint.py` | 检查点增量编码（`messages_delta` + `_messages_ref`）与沿链回放解码 |
| `engine/tools.py` | ToolProxy：参数校验、路径/命令边界、超时钳制、快照录制与回放、外部 MCP 路由 |
| `engine/limiter.py` | Redis + Lua 单脚本滑动窗口，同时统计 RPM 与 TPM |
| `engine/events.py` | Redis Pub/Sub（SSE）+ Kafka trace 批量发布（按 run 分段分配 seq / flush / 脱敏） |
| `engine/replay.py` | 录制 LLM 响应的回放 Provider |
| `engine/lock.py` | Redis 租约锁（执行中续期，防多 Worker 重复执行） |
| `context/manager.py` / `context/compactor.py` | 规范消息与五阶段预算压缩；可选模型摘要折叠 |
| `harness/runtime.py` | Profile 加载（mtime 热加载）+ 请求覆盖合并 + 策略/Hook/插件/外部工具装配 |
| `harness/policies.py` | `ApprovalPolicy` / `LoopGuardPolicy` / `WhitelistPolicy` / `ParallelismPolicy` / `PermissionPolicy`（allow/ask/deny + protected_paths） |
| `harness/gates.py` | `ApprovalGate`（门控/风险预览/裁决解析）、`VerificationGate`（验证结果整形与反馈）、`build_memory_block` |
| `harness/risk.py` | 审批风险分级与预览、轨迹脱敏（`redact_secrets` / `redact_payload`） |
| `harness/hooks.py` / `harness/plugins.py` | 生命周期 Hook 总线（决策 Hook / 优先级 / 5s 超时 / 错误隔离）；`module:register` 插件加载与白名单 |
| `harness/subagent.py` / `harness/skills.py` / `harness/plan.py` / `harness/memory_tool.py` | 子 Agent、渐进披露 Skills、内置 `update_plan`、内置 `memory` 工具 |
| `providers/` | 统一内部协议；`openai_compat.py` / `anthropic.py` / `mock.py` / `chain.py`（fallback）/ `health.py`（熔断）/ `registry.py` |
| `mcp_server/` | FastMCP 工具服务 + Docker 沙箱管理（容器参数、验证、容器上限、非 root、TTL 回收） |
| `memory.py` | 长期记忆 BM25 检索、TTL、合并、审计、注入与沉淀 |
| `quotas.py` | 项目级配额（并发 / 每小时 / 月成本）检查与用量统计 |
| `tasks.py` | 自定义任务工作区物化（empty / files / local_dir / git）与元数据解析 |
| `progress.py` / `git_ops.py` / `telemetry.py` / `auth.py` | 进度契约与 clean-state 检查；git baseline/提交；OTel（no-op 降级）；角色体系 |
| `trace_consumer/runner.py` | 独立消费组批量幂等落库 `trace_events` / `token_ledger`（失败进 DLQ） |
| `eval/` | LLM Judge、实验报告与对比 |
| `benchmarks.py` / `workspace_diff.py` | 基准任务加载与校验；工作区 diff 计算 |
| `models.py` / `db.py` / `serializers.py` | SQLAlchemy 异步模型与建表（advisory lock 防并发竞态）；序列化 |
| `config.py` / `runtime_config.py` / `prompts.py` / `mcp_client.py` | 设置、运行配置默认值与 clamp、提示词与项目指令加载、MCP 客户端池 |
| `frontend/` | React 18 + Vite + TS 观测控制台 |

### 3.6 数据与消息设计

- **PostgreSQL 表（14 张）**：`runs`、`checkpoints`、`tool_snapshots`、`trace_events`、`token_ledger`、`benchmark_tasks`、`custom_tasks`、`experiments`、`experiment_items`、`run_judgements`、`memories`、`memory_audit`、`run_approvals`、`project_quotas`（字段说明见[附录 B](#附录-b数据模型与关键表)）。
- **Kafka Topics**：`agentrun.runs`（任务派发 / 重派）、`agentrun.runs.dlq`、`agentrun.trace`（轨迹事件 + Token 账本）、`agentrun.trace.dlq`。
- **Redis Keys**：幂等键（`agentrun:idem:create:<key>` / `agentrun:idem:body:<key>`）、任务租约锁（`agentrun:lock:run:<id>`）、取消标记、事件序号（`agentrun:run:<id>:seq`）、限流滑窗（Lua 原子脚本）、SSE Pub/Sub 频道（`agentrun:events:<id>`）。

---

## 四、技术栈与九容器部署

**这一章讲什么**：这台机器上到底跑着什么、每个容器负责什么、端口和数据目录怎么连、怎么把它启动起来。

### 4.1 技术选型一览

| 层 | 选型 | 为什么 |
|---|---|---|
| 接入 | FastAPI + Pydantic v2 | 异步、自动 OpenAPI 文档、类型校验强 |
| 数据库 | PostgreSQL 16 + SQLAlchemy 2 async | 需要 JSONB 存消息/状态、事务、并发稳 |
| 缓存/协调 | Redis 7 | 锁、限流、幂等、Pub/Sub 都靠它 |
| 消息队列 | Kafka 3.9（KRaft 单节点，无 ZooKeeper） | 任务派发与轨迹落库解耦，方便重放与 DLQ |
| 模型调用 | httpx 手写 OpenAI 兼容 + Anthropic 适配 | 零 SDK 依赖，字段完全可控，方便做流式与重试 |
| 工具执行 | FastMCP（streamable HTTP）+ Docker SDK | 工具可独立部署、可联邦外部 MCP |
| 前端 | React 18 + Vite + TypeScript | 轻量，构建产物由 Nginx 托管 |
| 迁移 | Alembic | 表结构演进不丢数据 |

### 4.2 九个容器各干什么

![guide-deploy](../assets/guide-deploy.svg)

> **图 3：部署地图** —— 01 外部入口（浏览器 8080、Swagger 8000/docs、curl）；02 四个应用容器（api / worker / trace-consumer / mcp-server）；03 中间件（PostgreSQL / Redis / Kafka）；04 每个任务一个的沙箱容器（工作区挂载、执行限制、验证沙箱）。

| 容器 | 镜像 | 启动命令 | 职责 | 对外端口 |
|---|---|---|---|---|
| `postgres` | postgres:16-alpine | 官方入口 | 14 张表：任务、检查点、轨迹、记忆、审批、实验 | 内部 5432 |
| `redis` | redis:7-alpine | 官方入口 | 锁、幂等、限流、取消标记、SSE 频道、事件 seq | 内部 6379 |
| `kafka` | apache/kafka:3.9.0 | KRaft 单节点 | `agentrun.runs`、`agentrun.trace` 及两个 DLQ | 内部 9092 |
| `api` | 后端镜像 | `uvicorn agentrun.api.main:app` | 路由、SSE、审批、实验、记忆、指标 | 宿主 8000 |
| `worker` | 后端镜像 | `python -m agentrun.worker.runner` | 消费任务、执行引擎、对账、收尾 | 无 |
| `trace-consumer` | 后端镜像 | `python -m agentrun.trace_consumer.runner` | 批量把事件写入 PostgreSQL | 无 |
| `mcp-server` | 后端镜像 | `python -m agentrun.mcp_server.server` | 暴露 4 个编码工具 + 验证工具；管理沙箱容器 | 内部 8765 |
| `web` | 前端镜像 | Nginx | 托管控制台静态文件，反代 `/api/`（SSE 不缓冲） | 宿主 8080 |
| `sandbox` | agentrun-sandbox:latest | **不常驻**，按需创建 | 实际执行 search/read/edit/command 的隔离容器 | 无 |

> **为什么容器内外的数据路径必须一致？**
> `mcp-server` 是通过挂载的 `/var/run/docker.sock` 去**创建兄弟容器**的。它给出的挂载路径会被宿主机 Docker 解析，所以必须是宿主机上真实存在的路径。AgentRun 统一用 `/opt/agentrun/data`（容器内外同路径），这样才能「在 mcp-server 容器里指定 `/opt/agentrun/data/runs/xxx/workspace`，宿主机也能找到同一个目录」。

### 4.3 端口与访问入口

| 入口 | 地址 | 说明 |
|---|---|---|
| 控制台 | `http://<服务器>:8080` | 侧边栏可填 API Token 与角色（服务端开启校验时） |
| Swagger | `http://<服务器>:8000/docs` | 直接在浏览器里试调每个接口 |
| 健康检查 | `http://<服务器>:8000/api/v1/health` | 返回 db / redis / kafka / mcp 状态 |
| 指标 | `http://<服务器>:8000/api/v1/metrics` | Prometheus 文本格式 |

### 4.4 启动步骤（从零到第一个任务）

前提：一台 Linux 服务器，装好 Docker 和 `docker compose` 插件，至少 4 核 8GB。

```bash
# 1. 建数据目录（容器内外同路径）
sudo mkdir -p /opt/agentrun/data
sudo chown -R $USER:$USER /opt/agentrun

# 2. 准备环境变量
cp .env.example .env          # 按需填模型 Key（不填默认用 mock）
# 3. 构建镜像：先沙箱（含 pytest），再后端/前端
docker compose --profile build-only build sandbox
docker compose build
# 4. 启动全部服务
docker compose up -d
docker compose ps
# 5. 验证
curl http://127.0.0.1:8000/api/v1/health
```

首次启动会做两件事：① 自动建表/迁移（优先 Alembic，失败回退 `create_all`）；② 从 `benchmarks/tasks/*/meta.json` 导入 50 道基准题。

提交第一个任务：

```bash
curl -X POST http://127.0.0.1:8000/api/v1/runs \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: demo-001" \
  -d '{"task_id":"py-fix-001","provider":"mock"}'
```

> 返回的 JSON 里有 `id`（run_id）。把它填进控制台的地址栏 `/runs/<run_id>`，就能看到实时时间线。用 `provider: "mock"` 不需要任何 API Key，Mock 模型会按题目里预置的 `mock_plan` 一步步执行——适合第一次跑通链路。

### 4.5 接真实模型：只需要三行环境变量

`config/providers.yaml` 里内置了 `mock` / `deepseek` / `glm` / `custom` / `claude` 五个 Profile。以自定义 OpenAI 兼容端点（vLLM / Ollama / 网关 / Qwen 等）为例：

```bash
# .env
CUSTOM_LLM_BASE_URL=http://<你的模型网关>/v1
CUSTOM_LLM_API_KEY=sk-xxxx
CUSTOM_LLM_MODEL=qwen4-35b-a3b
# 想让默认就用它，而不是 mock：
AGENTRUN_DEFAULT_PROVIDER=custom
AGENTRUN_JUDGE_PROVIDER=custom
```

改完 `.env` 后 `docker compose up -d api worker` 让容器重新读取即可（`custom` Profile 的 `requires_api_key: false`，但填了 Key 就会带 `Authorization: Bearer`）。也可以在单次请求里指定：`{"task_id":"py-fix-001","provider":"custom"}`。

> 模型网关如果只支持 OpenAI 风格 `/chat/completions`，用 `custom` 即可；如果要用 Anthropic 原生 Messages API（含 extended thinking），用 `claude` Profile（见[第十二章](#十二模型接入provider-适配)）。

---

## 五、核心概念速查表

**这一章讲什么**：把后面会反复出现的 20 个词列成一张速查表。读后面章节遇到不认识的词，可以回来查。

| 词 | 英文/代码名 | 一句话 |
|---|---|---|
| 任务定义 | benchmark task / custom task | 要做什么：Issue 描述 + 仓库快照 + 隐藏测试 |
| 一次执行 | run | 某个任务的一次具体执行，有独立 id、状态、配置、结果 |
| 运行状态 | status | queued → running → (waiting_approval) → succeeded / failed / cancelled |
| 轨迹 | trace event | 执行过程中发生的事，如 `llm.response`、`tool.call` |
| 检查点 | checkpoint | 每一步结束时的快照，可以从中续跑 |
| 工具快照 | tool snapshot | 某次工具调用的输入输出，回放时复用 |
| 失败原因 | failure_reason | 14 类：step_limit / test_failed / budget_exceeded … |
| Profile | harness profile | 服务端声明的一组治理策略（工具、审批、记忆…） |
| 策略 | policy | 白名单、权限、循环守卫、并发、审批 |
| 门控 | gate | 需要停下来等外部决定的点（审批、验证） |
| Hook | lifecycle hook | 生命周期回调：run.start / tool.pre / tool.post / stop_check … |
| 插件 | plugin | 通过 `module:register` 挂到 Hook 上的外部代码 |
| 长期记忆 | memory | 跨任务沉淀的经验（成功做法 / 失败教训） |
| 计划 | plan | `update_plan` 工具维护的待办清单，存在运行态与检查点里 |
| 子 Agent | spawn_agent | 主 Agent 委派的只读子循环，只回传摘要 |
| Skills | progressive disclosure | 工作区里的领域说明包，按需加载 |
| 回放 | replay | 用录制的 LLM 响应和工具结果重跑，零成本验证 |
| 对照实验 | experiment | 一批任务在统一配置下跑，比较通过率 / Token / 耗时 |
| Judge | LLM Judge | 独立模型给结果打 0–5 分 |
| 配额 | quota | 项目级并发 / 每小时次数 / 月成本上限 |

### 5.1 状态机：一个 run 能处于哪些状态

![approval](../assets/approval.svg)

> **图 4：Run 状态机与审批** —— 左半是状态流转：`queued → running → waiting_approval → succeeded/failed/cancelled`；右上是风险分级与预览；下面是审批记录与事件载荷。

记住三件事：

- **终态只有三个**：`succeeded`、`failed`、`cancelled`；
- **`waiting_approval` 不是终态**，是「暂停」：批准后自动重新入队继续跑，拒绝则把拒绝原因回灌给模型；
- **任何异常都会落到 `failed`**，具体原因看 `failure_reason`（见[第十四章](#十四故障排查与上线检查清单)）。

### 5.2 一次任务在界面上的样子

控制台「任务总览」页四块内容：顶部统计卡片（任务总数 / 执行中 / 单测通过率 / 平均 Token / 平均耗时）；状态筛选芯片（全部 / 执行中 / 等待审批 / 排队中 / 成功 / 失败 / 已取消）；任务列表（任务、状态、步数、Token、耗时、提交人）；右上角「新建任务」按钮。

任务详情页：左边是**时间线**（SSE 实时滚动），右边是**检查点 / Token 账本 / 验证证据 / Diff / 审批记录 / 成本**等卡片。

「审批中心」页：把所有 `waiting_approval` 的 run 汇总成一张收件箱（门控调用、风险等级、预览、已决/未决）。

---

## 六、一次任务的完整生命周期

**这一章讲什么**：跟着一个真实任务（`py-fix-001`，修一个边界判断 bug）从提交到结束走一遍，把每一步发生的代码位置、数据库变化、你屏幕上会看到的东西对应起来。

### 6.1 八步旅程总览

![guide-journey](../assets/guide-journey.svg)

> **图 5：一次任务从点击到结束的 8 步** —— 01 提交 → 02 落库+幂等 → 03 派发 Kafka → 04 Worker 认领 → 05 引擎循环 → 06 工具在沙箱执行 → 07 每步检查点 → 08 终态+收尾。每步右侧「你会看到」是控制台上的现象。下半张图把第 05 步拆成 8 个小环节。

下面逐步展开，并给出**代码位置**（文件名:函数名）方便对照读代码。

### 6.2 第 01–02 步：提交与幂等（`api/main.py: create_run`）

你点了「新建任务」，控制台发出：

```http
POST /api/v1/runs
Content-Type: application/json
Idempotency-Key: demo-001

{"task_id": "py-fix-001", "provider": "custom"}
```

API 做了什么：

1. **鉴权与角色**：如果服务端开了 `AGENTRUN_AUTH_REQUIRE_ROLES=true`，会检查 `X-AgentRun-Roles` 里有没有 `requester`；
2. **解析任务**：`task_id` 先在 `benchmark_tasks` 里找，找不到再找 `custom_tasks`，都没有就 404；也支持请求体里直接内联 `task` 现场注册（`POST /runs` 的 `task` 字段）；
3. **合并配置**：`normalize_run_config` 把请求里的 `config` 深合并到默认配置上，再做范围钳制（比如 `max_steps` 最大 60）；
4. **幂等**：如果带了 `Idempotency-Key`，Redis 里用 `SET NX` 占位（值就是预分配的 run_id）。如果这个键已存在：
   - 同一个请求体重复提交 → 返回**之前那个 run**，HTTP 200，响应头 `Idempotent-Replayed: true`；
   - 同一个键但请求体不同 → **409**，提示这是客户端 bug；
5. **项目配额**：按 `project_id` 检查并发 / 每小时次数 / 月成本，超了返回 **429**；
6. **写库**：往 `runs` 表插一行，`status=queued`，记录 `config`（完整快照）、`meta`（任务描述）、`project_id`、`created_by`；
7. **派发**：把 `run_id` 发到 Kafka `agentrun.runs`。

> **为什么先写库再发 Kafka？** 如果先发消息再写库，Worker 拿到消息可能查不到这个 run。先写库的话，即使 Kafka 发送失败，API 还会返回错误让你重试；而如果 Kafka 发成功但消费失败，还有对账机制兜底。

### 6.3 第 03–04 步：Kafka 派发与 Worker 认领（`worker/runner.py: process_run`）

Worker 是一个后台进程，`WORKER_MAX_CONCURRENCY`（默认 2）个协程同时在消费 `agentrun.runs`。拿到一条消息后：

1. **读 run**：从数据库读这一行；如果已经不是 `queued`（比如被取消了），直接跳过；
2. **抢锁**：Redis 租约锁 `agentrun:lock:run:<run_id>`（`SET NX` + TTL），拿到锁的 Worker 才能执行——防止多副本同时跑同一个任务；执行中还会定时续期（心跳）；
3. **标记 running**：`status=running`，`started_at=now`；
4. **准备环境**：解析任务 meta（Issue、test_command、mock_plan）→ `prepare_run_workspace` 把仓库快照复制到 `data/runs/<run_id>/workspace`，同时落一份 `data/runs/<run_id>/base` 作为可信基线 → 如果开了 `git_commit`，在这里建 git baseline；
5. **连接工具**：从 `MCPClientPool` 拿一个 MCP 会话（Worker 级复用，过期自动重建）；
6. **启动引擎**：`AgentEngine.execute()`。

### 6.4 第 05 步：引擎循环里每一轮做什么（`engine/loop.py: _run_step`）

这是整个系统的心脏。一个 run 的每一轮（step）都按固定顺序做八件事：

| 环节 | 做什么 | 代码 | 关键事件 |
|---|---|---|---|
| ① 构建上下文 | 按预算裁剪历史消息，注入运行态/记忆/计划/Skills 索引 | `context/manager.py: build` | `context.built` / `context.compacted` |
| ② 限流 | Redis + Lua 滑窗检查 provider 的 RPM / TPM，超了等待或失败 | `engine/limiter.py` | — |
| ③ 调模型 | 发 messages + tools；流式、重试、fallback、成本记账 | `engine/loop.py: _call_model` | `llm.response` / `llm.delta` / `llm.retry` |
| ④ 处理回复 | 有 `tool_calls` 就进入工具分支；没有就是最终答复 | `_handle_tool_calls` / `_handle_final_answer` | — |
| ⑤ 策略链 | 白名单 → 权限规则 → 循环守卫 → 审批门控 | `harness/runtime.py: evaluate_tool_policies` | `harness.policy_blocked` / `guard.tool_loop` / `approval.requested` |
| ⑥ 执行工具 | ToolProxy 校验 → MCP → 沙箱 → 结果快照 | `engine/tools.py: ToolProxy` | `tool.call` / `tool.result` |
| ⑦ 验证 | 模型给出最终答复后跑隐藏单测；失败日志回灌继续 | `harness/gates.py: VerificationGate` | `verification.result` |
| ⑧ 存检查点 | 写 `checkpoints`，刷新消息与运行态 | `_save_checkpoint` | `checkpoint.saved` |

几个容易忽略但重要的细节：

- **最终答复不等于任务成功**：模型说「改好了」之后，系统还要在**全新的禁网沙箱**里跑隐藏单测（`verify_task`）。通过才算 `succeeded`，失败则把 `pytest` 的输出（退出码、报错尾部）作为一条 `user` 消息回灌，模型继续改；
- **工具调用是模型「说」出来的**：模型返回的 `tool_calls` 里只有名字和 JSON 参数，真正执行的是运行时。模型可以胡说一个不存在的工具或错误参数，ToolProxy 会拒绝并返回错误，模型下一轮能看到；
- **只读工具可以并发**：同一轮的 `search_code` / `read_file` 会自动并行执行（`asyncio.gather`），结果仍按原顺序记录；写工具和命令永远串行；
- **每一步都可能提前结束**：步数用完（`step_limit`）、超预算（`budget_exceeded`）、超时（`timeout`）、循环守卫连续拦截（`tool_loop`）、失败原因见第十四章。

### 6.5 第 06 步：工具在沙箱里怎么执行（`engine/tools.py` + `mcp_server/sandbox.py`）

一个 `edit_file` 调用在系统里的完整旅程：

```
模型返回 tool_call: edit_file(path="app/service.py", old_str=..., new_str=...)
  → ToolProxy 校验：参数 schema、路径必须相对、不能出工作区、不能是受保护路径
  → 策略链：Profile 允许 edit_file？权限规则 allow/ask/deny？循环守卫？
  → 审批门控：如果该 Profile / 请求要求审批 → 整轮暂停 waiting_approval
  → MCP 调用工具 → mcp-server 找到 / 取到该 run 的沙箱容器（不存在则创建）
  → 沙箱内执行文件修改（工作区以 bind mount 方式挂载）
  → 返回 {ok, changed, replaced_count, ...}
  → 结果写入 tool_snapshots 表（供回放），事件 tool.result 推 SSE
```

沙箱容器是**每个 run 一个**，用完就删（任务结束清理 + 60 秒周期回收过期容器）。它的限制见[第九章](#九安全与治理四道防线)。

### 6.6 第 07 步：检查点与续跑

每步结束都会写一行 `checkpoints`。早期版本每次写全量消息（写一次 O(步数)），现在做了**增量编码**（`engine/checkpoint.py`）：

- 如果这一步的消息列表 = 上一步的消息列表 + 若干新消息（严格前缀扩展），只存新增部分 `messages_delta` 和一个 `_messages_ref`（指向上一步），读写总量从 O(步数²) 降到 O(步数)；
- 如果历史被改写（比如模型摘要压缩折叠了旧轮次），或者这是第一步，就存全量 `messages`；
- 读取时 `decode_checkpoint` 从最近一个全量快照开始沿链回放，拼出完整状态。API `/runs/{id}/checkpoints/{step}` 返回的就是解码后的完整状态。

检查点里存的不只是消息，还有：`modified_files`（改过哪些文件）、`commands`（跑过哪些命令）、`last_verification`（上次验证结果与失败日志尾部）、`plan`（计划）、`tool_call_log`（最近工具调用，给循环守卫用）、`tokens` / `cost_usd`（已消耗）、`pending_approval`（审批暂停时的门控信息）。

> 为什么这些运行态比消息重要？因为消息摘要压缩会丢掉早期细节，但「改过哪些文件、上次测试为什么失败」这些工作状态必须一直保留——它们会在每一步重新注入 system prompt。

### 6.7 第 08 步：终态与收尾（`worker/runner.py: _post_run`）

引擎跑完（无论成功失败）后：

1. **写结果**：`run.status`、`verification_passed`、`result` JSON（含 `final_answer`、`diff`、`tokens`、`cost_usd`、`plan`、可选 `git` 字段）、`finished_at`；
2. **发终态事件**：`run.finished` / `run.failed` / `run.cancelled`（强制 flush，保证马上落库）；
3. **记忆沉淀**（可选）：只有 `succeeded` 且验证通过写成功经验，任务级失败写失败教训，基础设施错误不写；
4. **LLM Judge**（可选）：如果配置里开了 `evaluation.judge.enabled` 或实验带了 `judge_enabled`，调独立模型打分；
5. **git 提交**（可选）：如果开了 `git_commit.enabled`，把工作区改动提交，把 commit 与文件清单写进 `result.git`；
6. **释放锁**：删 Redis 租约锁。

---

## 七、上下文工程与长期记忆

**这一章讲什么**：模型一次能看多少字是有限的，对话长了怎么办；以及「跨任务记住经验」是怎么实现的。

### 7.1 为什么需要上下文压缩

一次 LLM 调用要把**完整的对话历史**都发给模型（模型是无状态的，它不记得上一轮）。问题在于：

- 每读一个文件、每跑一次命令，工具输出可能几千字；
- 一轮几轮之后，历史轻松超过模型窗口（比如 24K token）；
- 超过之后要么报错，要么被迫丢掉早期内容——可早期内容里可能有任务描述和已经改过的文件。

AgentRun 的做法是：**不原地修改规范消息**，每次调模型前临时「组装」一份派生 prompt。

### 7.2 五阶段压缩管线

![context](../assets/context.svg)

> **图 6：上下文工程** —— 完整轮次分组、分档裁剪、完整轮次回收、强制深压缩重试、关键运行态恢复；右侧是稳定前缀与易变块的摆放位置。

按顺序执行（`context/manager.py`）：

1. **结构分组**：`system` 与最初的 `user` 任务描述受保护不动；其余消息按「`assistant(tool_calls)` + 紧随的若干 `tool` 结果」打包成一个**完整轮次组**。分组是为了后面回收时**绝不拆散 tool_call 和它的结果**（否则模型会看到一个没有调用记录的结果，或一个没有结果的调用，很多 API 会直接 400）；
2. **分档裁剪**：单个工具输出太长时保留头尾、裁掉中间。三档阈值（`tool_output` 配置）：超过 1500 token 裁到 800；超过 6000 裁到 400；兜底上限 200；
3. **分级加压**：还超预算，就对更旧的轮次继续用更狠的阈值压；
4. **完整轮次回收**：从最旧的组开始整组拿掉，换成一个有字数上限的摘要块 `[Compacted history ...]`（默认 600 token 预算）；
5. **强制深压缩重试**：如果 Provider 报「上下文超限」（`ContextOverflowError`），自动降低保留轮数再裁剪一次重试；
6. **关键运行态恢复**：已改文件、跑过的命令、上次验证失败日志尾部、连续失败次数、计划，从检查点取出重新注入。**摘要可以丢，工作状态不能丢。**

另外还有这些增强（都可通过配置开关）：

- **旧工具结果占位符**：更早的工具输出不删掉调用记录，只把内容换成 `[cleared ...]`（类似 Anthropic 的 `clear_tool_uses` 思路）；
- **旧 reasoning 清理**：只保留最近 1 轮的 `reasoning_content`（思考过程很占 token）；
- **记忆 flush 提醒**：发生压缩时在尾部提醒模型「如果要记住什么，现在用 memory 工具写下来」；
- **模型摘要压缩**（可选，`enable_model_compaction`）：让模型自己写一份结构化摘要折叠旧轮次，失败自动回退确定性压缩。

### 7.3 稳定前缀：为什么要小心 system prompt

很多模型网关会对 prompt 的前缀做缓存（prompt caching），命中了能省一半以上的钱和时间。命中条件很简单：**前缀逐字节相同**。

所以 AgentRun 把 system prompt 分成两段：

- **稳定段**：角色说明、工具使用规则、项目指令（`AGENTS.md` 等）、Skills 索引——这些在一次 run 里不变，放最前面；
- **易变段**：当前步数、已改文件、记忆、计划、进度——这些都**挪到尾部的一条 `user` 消息**里，不污染前缀。

这就是为什么你在 `context.built` 事件里看到的 system 消息很「干净」，而运行态都在最后。

### 7.4 长期记忆：跨任务的经验沉淀

![memory](../assets/memory.svg)

> **图 7：记忆系统设计** —— 左半是写入链路（验证通过 → 成功经验 0.8；任务级失败 → 失败教训 0.55）；右半是召回与注入；底部是 `/memories` 虚拟文件系统与治理边界。

**写入什么**（`memory.py: MemoryStore.write_from_run`）：

- `succeeded` 且验证通过 → `kind=success_pattern`，置信度 0.8；
- 任务级失败（如 `test_failed`、`step_limit`）→ `kind=failure_lesson`，置信度 0.55；
- 基础设施错误（认证、网络、沙箱不可用）**不写**——那是环境问题，不是经验，写进去只会污染记忆；
- 内容用 hash 去重；如果库里已有高度相似的一条（Jaccard ≥ `memory.merge_threshold`，默认 0.8），就**合并**（刷新内容、提高置信度）而不是插入重复的；
- 可选 TTL：`memory.ttl_days > 0` 时写入 `expires_at`，召回时过滤，保留期任务还会把过期的停用。

**怎么召回**（`MemoryStore.retrieve`）：

- 作用域：`category`（按任务类别）/ `task`（按题目）/ `global`；多项目部署时带 `project:<id>` 前缀隔离；
- 候选池取最近 200 条活跃未过期的，用 **BM25** 打分（Okapi BM25，中文按二元组切、代码标识符按下划线/驼峰拆），再叠加置信度 × 0.6 + 命中次数（上限 5）× 0.05 + 同作用域加权 + 同任务加权；
- 取 Top `max_items`（默认 3），在 `token_budget`（默认 350）内截断注入；
- 配置 `memory.retrieval: "lexical"` 可切回旧的「关键词重合」打分，用于对照实验；
- 召回在哪里发生？在 `worker._post_run` 里没有——在**引擎启动时**（`loop._load_memory_context`）就查好放进上下文尾部；事件 `memory.retrieved` 会带模式与分数。

**Agent 自己的记忆工具（`memory`）**：模型可以通过内置 `memory` 工具操作一个虚拟文件系统 `/memories`：

| 命令 | 作用 |
|---|---|
| `view` | 看目录或某个文件 |
| `create` | 新建文件 |
| `str_replace` | 替换文件中的一段（要求 `old_str` 唯一匹配） |
| `insert` | 在指定行后插入 |
| `delete` | 删除文件 |

> 这个工具**不走沙箱**——它直接读写服务端为这个 run 准备的内存/文件目录（按 run 隔离，路径穿越与 symlink 一律拒绝）。目录索引会注入上下文尾部，模型知道有哪些文件可看。

### 7.5 与记忆配套的两个机制

**计划（Plan Mode）**：内置 `update_plan` 工具，模型传一个待办清单（`{items:[{step,status}]}`），引擎校验后写进 `RunState.plan`，发 `plan.updated` 事件，存进检查点，压缩后仍保留，结束时写进 `result.plan`。它不是必需的，但长任务里非常有用：模型不容易跑偏，人也能一眼看到进度。

**进度契约（`AGENTRUN_PROGRESS.md`）**：工作区里的一个 Markdown 文件，上半部分给人看、下半部分是一个 JSON 代码块给机器读，记着 `completed / next / blockers`。启动时注入 prompt，跨 run 保留；如果开了 `progress.clean_state_check`，存在未解决的 blockers 时不允许结束（`progress.clean_state_failed`），把 blockers 回灌让模型继续。

---

## 八、Harness 治理层：可插拔的策略壳

**这一章讲什么**：治理到底是怎么「插」进去的；Profile 的「天花板」语义；审批、权限、Hook、插件、子 Agent、Skills 各是什么。

### 8.1 为什么把治理外置

如果治理逻辑写死在引擎里，每接一个新业务（比如从「改代码」换成「审合同」）就要改核心代码，很容易改出 bug。

AgentRun 的做法是**精简内核 + 可插拔治理层**：

- 内核（`engine/loop.py`）只按固定顺序做八步编排，**不写任何业务策略**；
- 治理全部放在 `harness/`：Profile 声明 → 运行时装配策略、Hook、插件；
- 换业务 = 在 `config/harness.yaml` 加一个 Profile，或在插件里挂几个 Hook，**不改内核**。

![harness](../assets/harness.svg)

> **图 8：Harness 治理层** —— 01 Profile 声明了哪些字段；02 四个内置 Profile 对比；03 装配链路（配置 → Runtime → 策略/门控/Hook/插件）；04 Hook 事件清单与错误隔离。

### 8.2 Profile 字段速查

一个 Profile 在 `config/harness.yaml` 里长这样：

```yaml
profiles:
  coding_strict:
    display_name: Coding Fix Harness (Strict Approval)
    prompt_preset: coding                 # 系统提示词预设，也可直接写 system_prompt
    tools: [search_code, read_file, edit_file, run_command]
    read_only_tools: [search_code, read_file]
    plan_tool: true                       # 暴露 update_plan
    verification: true                    # 最终答复后跑隐藏测试
    approval: { enabled: true, tools: [edit_file, run_command] }
    permissions:                          # allow / ask / deny 规则
      - action: deny
        tool: run_command
        command: '\brm\s+-[a-zA-Z]*r[a-zA-Z]*\s+/'
        reason: recursive delete of filesystem root is forbidden
    protected_paths: ["tests/**", "conftest.py", ".git/**", ".env*"]   # 写工具硬拦截
    memory: { enabled: true, write_enabled: true, tool: true, scope_mode: category }
    loop_guard: { max_repeated_calls: 3, max_blocks: 3 }
    parallelism: { read_only: true }
    subagent: { enabled: true, max_steps: 4 }
    skills: { enabled: true }
    plugins: []                           # module.path:register，必须在白名单内
```

四个内置 Profile：

| Profile | 工具 | 计划 | 验证 | 审批 | 记忆 | 适合 |
|---|---|---|---|---|---|---|
| `coding`（默认） | 4 个编码工具 | 开 | 开 | 关 | 开 | 通用代码修复 |
| `coding_strict` | 4 个编码工具 | 开 | 开 | `edit_file` / `run_command` | 开 | 生产仓库、高安全要求 |
| `coding_audit` | 4 个编码工具 | 开 | 开 | 关 | 开 | 演示插件（加载 `audit_log`） |
| `read_only_analysis` | `search_code` / `read_file` | 开 | 关 | 关 | 关 | 只读代码理解 / 问答 |

### 8.3 「天花板」语义：请求只能收紧，不能放宽

这是 Harness 设计里最重要、也最容易被忽略的一条规则。**Profile 是服务端策略上限**：

| 场景 | 允许吗 | 结果 |
|---|---|---|
| `coding_strict` 的基础上请求额外让 `read_file` 也要审批 | ✅ 收紧 | 生效，记录在 `config.harness.explicit` |
| `coding_strict` 的请求想 `approval.enabled=false` 关掉审批 | ❌ 放宽 | **被忽略**，仍审批 |
| `read_only_analysis` 请求想打开 `memory` 或写工具 | ❌ 放宽 | **被忽略 / 拦截** |
| 请求想挂一个不在 `allowed_plugins` 里的插件 | ❌ | **直接 `HarnessConfigError`** |
| 请求想挂一个服务端没声明的外部 MCP | ❌ | 不可用，工具面不包含它 |

为什么这样设计？因为如果请求可以放宽，那 Profile 就形同虚设——任何一个调用方都能把审批关掉。所以「哪些治理项是请求显式设置的」会被记到 `config.harness.explicit`，运行时合并时，**显式设置只在 Profile 允许的范围内生效**。

### 8.4 审批门控：人机协作的暂停点

审批的触发有两种方式：Profile 的 `approval` 配置，或请求里的 `approval` 配置（在 Profile 允许范围内）。

流程：

1. 这一轮模型返回了若干 `tool_calls`；其中某个工具命中审批规则（`approval.tools` 或权限规则 `ask`）；
2. 引擎**不在这一轮继续执行任何工具**，而是把整个 run 暂停为 `waiting_approval`，保存检查点（含 `pending_approval`：step、待裁决调用列表、`gated_ids`）；
3. 每个待裁决调用附带 **`risk`**（low / medium / high）和 **`preview`**：
   - `edit_file` 显示 old/new 摘要；
   - `run_command` 显示命令与当前目录；
   - 风险分级规则见 `harness/risk.py`：只读类 low；普通编辑/命令 medium；依赖清单、`rm -rf`、`curl/wget`、`git push/reset`、`pip install` 这类 high；
4. 前端顶部出现审批横幅，或「审批中心」页出现一条待办；调用 `POST /runs/{id}/approve`：
   - `decision=approved` → 执行被门控的调用 → 继续循环（**不重复调模型**，因为模型上一轮已经给出 tool_calls 了）；
   - `decision=rejected` → 不执行，返回一个 `approval_rejected` 错误给模型，让它换方案；
   - 可以只裁决某一个 `tool_call_id`，也可以一次裁决全部；
5. 有超时机制：`approval.timeout_seconds`（Profile 设上限、请求只能缩短）到期，worker 自动拒绝并取消 run，写入事件 `approval.expired`、`failure_reason=approval_timeout`；
6. 职责分离：`AGENTRUN_APPROVAL_REQUIRE_SEPARATE_ACTOR=true` 时，审批人的 actor 不能等于提交人（按 `X-AgentRun-Actor` 身份）；审计记录写 `actor` 与 `actor_role`。

### 8.5 生命周期 Hook 与插件

Hook 是**在固定时刻被调用的回调**。用一个表格看清楚它们分别什么时候触发：

| Hook 事件 | 何时触发 | 能干什么 |
|---|---|---|
| `run.start` | run 开始时 | 初始化外部系统、审计 |
| `context.built` | 每次上下文组装完 | 检查/修改 prompt |
| `llm.request` / `llm.response` | 每次调模型前后 | 记录、改写 |
| `tool.pre` / `tool.post` | 每次工具调用前后 | **决策 Hook**：可 `allow=False` 阻断，或改写参数/结果 |
| `plan.updated` | 计划更新时 | 审计、通知 |
| `approval.required` | 命中审批时 | 自定义审批渠道 |
| `verification.finished` | 验证结束 | 追加检查 |
| `stop_check` | 模型给出最终答复、准备结束前 | **决策 Hook**：可否决，让模型继续工作 |
| `step.end` | 每步结束 | 指标上报 |
| `run.finish` | run 结束 | 清理、通知 |
| `memory.updated` | memory 工具改了文件 | 审计 |

**插件**就是一个 `async def register(ctx)` 函数，挂在 `"module.path:register"` 上，通过 `ctx` 注册 Hook、工具策略、自定义事件、清理函数。仓库自带一个示例 `agentrun.harness.examples.audit_log:register`（`coding_audit` Profile 用它），每次 Hook 触发都发一条 `harness.plugin` 轨迹事件。

安全边界：

- 插件只能来自 `config/harness.yaml` 的 `allowed_plugins` 白名单（或 Profile 里声明的），请求里引用未授权模块会直接报错；
- 每个 Hook 回调有 5 秒超时（`asyncio.wait_for`），超时或异常只记录并跳过，**不会拖垮主循环**；
- `HookOutcome(allow=False)` 可以阻断，`updated` 可以改写参数/结果，`priority` 降序执行、支持短路。

### 8.6 子 Agent：`spawn_agent`

当主 Agent 需要「去代码库里找一下某个东西」这类只读探索时，可以把子任务委派给一个**子 Agent**：

- 子 Agent 有**独立的对话上下文**（不继承主会话历史），所以它的探索过程不会污染主上下文；
- 子 Agent **只能用只读工具**：`CHILD_ALLOWED_TOOLS = {"search_code", "read_file"}` 是**硬白名单**——即使调用方想传更宽的工具列表，`SubAgentRunner` 也会裁剪掉；
- 因此子 Agent **结构上无法嵌套** `spawn_agent`，也不能 `edit_file` / `run_command`；
- 有独立的步数上限（1–8，默认取 Profile 的 `subagent.max_steps`，通常 4）和输出截断（6000 字符）；
- 子调用消耗的 token 与成本**计入同一个 run**（`max_tokens_per_run` / `max_cost_usd` 统一生效），并在返回后做一次步内预算检查；
- 子调用异常不会崩溃主循环，返回一个 `{ok:false, error:...}` 的摘要；
- 主 Agent 只看到 `spawn_agent` 的返回 JSON（`ok / summary / steps / tokens / error`），事件 `subagent.finished` 记录过程。

![subagent](../assets/subagent.svg)

> **图 9：子 Agent** —— 01 主 Agent 发起委派；02 子循环的六个特征（独立消息、只读工具、步数预算、输出预算、失败隔离、usage 记账）；03 `CHILD_ALLOWED_TOOLS` 硬白名单；04 事件、预算归属与开关。

### 8.7 Skills：渐进披露

Skills 是**按需加载的领域说明包**。把说明放在工作区：

```
.agentrun/skills/<name>/SKILL.md      （或 skills/<name>/SKILL.md）
---
name: deploy-checklist
description: 发布前检查清单
---
（这里才是正文，可以很长）
```

- **常驻上下文里只有索引**：system prompt 只注入 `[Skills] - deploy-checklist: 发布前检查清单` 这样一行；
- 模型觉得需要时调用内置 `skill` 工具（`{name, resource?}`），才把正文（或随附的资源 `.md`）读进来；
- 限制：最多 50 个技能、单个文件 40k、单次加载 16k；拒绝 symlink、路径穿越、非 `.md`；
- Profile 的 `skills.enabled` 控制开关（默认开）。

> 这解决了「系统提示词塞不下所有领域知识，但模型又不知道你不知道什么」的矛盾：**先给目录，需要再展开**。

### 8.8 外部 MCP 工具联邦

除了内置的 4 个编码工具，还可以把**外部的 MCP Server** 接进来当工具用：

```yaml
# config/harness.yaml 顶层
external_mcp_servers:
  - name: github
    url: http://host.docker.internal:9100/mcp
    prefix: github
```

Profile 里用 `mcp_tools: ["mcp__github__*"]` 或精确名字引用。工具会自动发现，以 `mcp__github__<tool>` 命名暴露给模型；`tool_registry.py` 统一管理内置 + 外部工具元数据；外部工具**不走沙箱**（它本来就是独立服务），默认也不参与并发。

限制：外部 MCP 只能来自服务端 `external_mcp_servers` 声明，请求不能自己加。

---

## 九、安全与治理：四道防线

**这一章讲什么**：从「谁能提任务」到「在沙箱里怎么限制」，这套系统在哪几层拦住了不该发生的事；以及验证为什么不可被模型篡改。

### 9.1 治理四问

![guide-governance](../assets/guide-governance.svg)

> **图 10：治理四问** —— 你是谁（角色）、你能用哪些工具（Profile+白名单）、你能改什么（权限+受保护路径）、你能花多少（预算+配额+熔断）；底部是审批、职责分离、脱敏、审计四个横切关注点。

### 9.2 第一道防线：身份与角色（`auth.py`）

| 角色 | 能做什么 | 不能做什么 |
|---|---|---|
| `viewer` | 读所有接口 | 任何写操作 |
| `requester` | 创建/取消/续跑/回放任务、实验 | 审批、停用记忆、注册任务、改配额 |
| `approver` | 审批 | 创建任务（除非同时是 requester） |
| `admin` | 全部（隐含 approver + requester） | — |

角色从哪来：网关/调用方通过 `X-AgentRun-Roles`（逗号分隔）、`X-AgentRun-Role`、`X-Forwarded-Groups` 头传。`AGENTRUN_AUTH_REQUIRE_ROLES=true` 时强制校验：不满足要求返回 403。默认 `false` 是兼容开放模式，**生产环境应置 true 并在网关层统一注入角色头**。

另外 `AGENTRUN_API_TOKEN` 可选：设置后除 `/health` 等公开端点外，所有请求都要带 `X-API-Key` 或 `Authorization: Bearer`（`hmac.compare_digest` 恒时比较，不接受 URL 查询参数）。

### 9.3 第二道防线：工具面与权限规则

**工具面收敛**：暴露给模型的内置工具固定为 `search_code` / `read_file` / `edit_file` / `run_command` 四个编码工具（外加内置 `update_plan` / `memory` / `skill` / `spawn_agent`，按 Profile 开关）。Profile 的 `tools` 列表再决定其中哪些对模型可见。白名单策略 `WhitelistPolicy` 在执行前**再拦一次**——即使模型从历史里学到一个没开放的工具有什么用，也会被拒绝并回灌 `tool_not_allowed`。

**权限规则引擎**（`harness/policies.py: PermissionPolicy`）：按工具名 + 路径 glob + 命令正则匹配，三种动作：

- `allow`：显式放行（覆盖默认）；
- `ask`：升级为人工审批（与审批门控联动）；
- `deny`：直接拒绝（回灌 `permission_denied`）。

**受保护路径**（`protected_paths`）：写工具（`edit_file`）一旦触碰就硬拦截（`error_type=protected_path`）。默认清单：

```
tests/**  conftest.py  pytest.ini  tox.ini  setup.cfg  pyproject.toml
sitecustomize.py  usercustomize.py  .git/**  .env  .env.*
```

**危险命令升级审批**：内置一个危险命令正则列表（`rm -rf`、`curl/wget`、`git push --force`、`pip install`、依赖清单修改等），命中后**不是静默拒绝而是升级为人工审批**（由人决定放不放）。

### 9.4 第三道防线：沙箱隔离（`mcp_server/sandbox.py`）

每个 run 一个独立的 Docker 容器，创建参数：

| 参数 | 值 | 防什么 |
|---|---|---|
| `network_mode` | `none` | 完全禁网：`curl` / `pip install` 直接失败，防止外泄与下载恶意代码 |
| `read_only` | `True`（根文件系统只读） | 不能改系统文件、不能写 `/etc` |
| 挂载 | 只挂 `data/runs/<id>/workspace` + `/tmp` tmpfs 64M | 工作区以外的宿主机文件不可见 |
| `mem_limit` | 512 MB | 防内存炸弹 |
| `nano_cpus` | 1.0 核 | 防 CPU 占满 |
| `pids_limit` | 64 | 防 fork 炸弹 |
| `cap_drop` | `ALL` | 丢掉所有 Linux capability |
| `security_opt` | `no-new-privileges:true` | 不能提权 |
| 命令超时 | `timeout -s KILL`（默认 45s，上限 120s） | 防死等 |
| 输出上限 | 默认 30000 字符（再按上下文阈值裁） | 防输出爆掉 |
| 并发上限 | `AGENTRUN_SANDBOX_MAX_CONTAINERS`（默认 8） | 防打爆宿主机 |
| 运行用户 | `AGENTRUN_SANDBOX_USER`（可选非 root） | 进一步降权 |
| 生命周期 | 任务结束自动删 + 60s 周期回收过期容器 | 不留垃圾 |

![sandbox](../assets/sandbox.svg)

> **图 11：安全与沙箱** —— 三层防线（工作区边界、命令权限、容器隔离）与验证前的完整性保护（从基线恢复受保护文件 + 篡改检测）。

### 9.5 第四道防线：验证完整性

为什么验证要单独防？因为如果模型可以改测试文件或 `conftest.py`，它就能「让测试通过」而不是「把 bug 修好」。

`verify_task` 的做法（`mcp_server/sandbox.py`）：

1. 把工作区**复制**到一个全新的 `eval_workspace`（不是直接在原地跑）；
2. **从可信基线恢复**受保护文件（`tests/`、`conftest.py`、`pytest.ini`、配置等）——即使模型改过也会被覆盖回去；
3. **预检篡改**：对比 `protected_paths` 在基线与工作区的 hash，把被动过的文件记入 `tampered_protected`，结果事件里会带上；
4. 隐藏测试**注入**进去（这些测试对模型不可见——它只在验证沙箱里出现）；
5. 在全新禁网沙箱里跑 `test_command`（默认 `pytest -q`，环境变量带 `PYTHONNOUSERSITE=1`）；
6. 返回 `{passed, exit_code, output, tampered_protected}`。

> 关键点：**模型看不到隐藏测试**。它在工作区里能看到的 `tests/` 只是 starter 自带的公开测试；真正的验收测试是验证时才拷进去的。

### 9.6 其它治理点

- **轨迹脱敏**（`harness/risk.py: redact_secrets` / `redact_payload`）：写入前把 `sk-...`、`ghp_...`、`AKIA...`、`xox-...`、`Bearer ...`、`key=value`、私钥块替换为 `[REDACTED]`；`AGENTRUN_PRIVACY_REDACT_TRACES` 默认 `true`。`llm.delta` 的流式文本也先脱敏再发。
- **路径安全**：所有文件工具拒绝绝对路径、`..` 穿越、symlink（`_safe_workspace_file`）；加载项目指令（`AGENTS.md` 等）与 Skills 同样拒绝 symlink。
- **git 工作区克隆策略**：自定义任务 `workspace.type=git` 默认**拒绝 `file://`**（否则可以把宿主机任意目录克隆进沙箱），需要时用 `AGENTRUN_ALLOW_LOCAL_GIT_CLONE=true` 显式开启；`ref` 只允许 `[A-Za-z0-9._/-]`（防 option 注入）；克隆后剥离指向工作区外的 symlink。
- **审计**：`runs.created_by`、`run_approvals` 的 `actor / actor_role / risk / decision / time`、`memory_audit` 全过程留痕。
- **配额**（`quotas.py`）：按 `project_id` 限制并发 run 数、每小时 run 数、月成本；服务端默认 + `project_quotas` 按项目覆盖。创建 run 或实验前检查，超限返回 429。

---

## 十、任务接入与评测闭环

**这一章讲什么**：除了内置的 50 道题，怎么接入自己的任务；以及怎么比较两个配置谁更好。

### 10.1 任务来源：benchmark 与自定义任务

![tasks](../assets/tasks.svg)

> **图 12：任务接入** —— 四种工作区来源（empty / files / local_dir / git）、从注册到执行的链路、平台化治理（project_id、幂等、审计、Profile 绑定）。

| 来源 | 怎么注册 | 说明 |
|---|---|---|
| Benchmark | 启动时自动从 `benchmarks/tasks/*/meta.json` seed | 50 道内置题，10 类缺陷 × 5 变体 |
| 自定义任务 | `POST /tasks` 注册，或 `POST /runs` 带内联 `task` | 立即可用，持久化进 `custom_tasks` |
| 现有目录 | `workspace: {"type": "local_dir", "path": "..."}` | 复制服务端 `data/custom_sources` 下的目录 |
| Git 仓库 | `workspace: {"type": "git", "url": "...", "ref": "..."}` | `git clone --depth 1`，超时 180s（见 git 克隆策略） |
| 内联文件 | `workspace: {"type": "files", "files": {"a.py": "..."}}` | ≤500 文件 / 单文件 ≤500k 字符 / 总量 ≤5M |
| 空工作区 | `workspace: {"type": "empty"}` | 从零写 |

注册一个自定义任务的例子：

```bash
curl -X POST http://127.0.0.1:8000/api/v1/tasks \
  -H "Content-Type: application/json" \
  -H "X-AgentRun-Roles: admin" \
  -d '{
    "id": "my-bug-001",
    "title": "修复分页越界",
    "issue": "app/paging.py 的 page_slice 在最后一页返回多了元素，请修复。",
    "test_command": "pytest -q",
    "workspace": {
      "type": "files",
      "files": {
        "app/__init__.py": "",
        "app/paging.py": "def page_slice(items, page, size):\n    start = page * size\n    return items[start:start + size + 1]\n"
      }
    },
    "config": {"harness": {"profile": "coding"}, "limits": {"max_steps": 10}}
  }'
```

然后照常 `POST /runs {"task_id": "my-bug-001"}` 即可。

> `test_command` 留空表示不做自动验证——那模型说「改好了」就直接成功，**不建议**用于生产。`workspace` 不写默认是 `empty`。

### 10.2 两条评估轨道：L1 确定性 + L2 主观

![eval](../assets/eval.svg)

> **图 13：评测闭环** —— 01 基准任务三要素（仓库快照/隐藏单测/Mock 计划）；02 L1 确定性判定；03 L2 LLM Judge 三维评分；04 对照实验与 A/B 对比。

- **L1 确定性**：隐藏单测 `pytest -q` 退出码为 0 才算通过。这是唯一客观依据，Judge 不能覆盖它。
- **L2 LLM Judge**（`eval/judge.py`）：把 Issue、模型最终答复、验证结果、diff 一起发给一个独立模型，要求返回 JSON：`score` 总分 + `correctness` / `regression_safety` / `explanation_quality` 三维 0–5 分 + 一句评语。解析时做了容错（去 markdown 围栏、找第一个 `{`）。Judge 消耗的 token 也会记进 `token_ledger`。

### 10.3 对照实验

```bash
curl -X POST http://127.0.0.1:8000/api/v1/experiments \
  -H "Content-Type: application/json" \
  -d '{
    "name": "optimized-vs-naive",
    "limit": 5,
    "provider": "mock",
    "judge_enabled": true,
    "config": {"context": {"strategy": "naive"}}
  }'
```

- 一个实验 = 一批任务 + 一套统一配置（可叠加任意 `config`，如上下文策略、模型、Profile、限额）；
- 报告汇总：通过率、平均 Token、平均耗时、Judge 均分、失败原因分布；
- `GET /experiments/compare?a=<id>&b=<id>` 输出 **B − A 变化量**、逐题差异表、双方失败分布。

典型实验：`naive` vs `optimized` 上下文策略、不同模型/Provider、`coding` vs `coding_strict`、开了子 Agent vs 没开。

### 10.4 可改造适配的业务场景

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
3. **换基准数据**：往 `benchmarks/tasks/` 按现有 `meta.json` 格式放任务；或直接通过 `POST /tasks`（或 `POST /runs` 内联 `task`）接入自己的业务任务。

> 配置层面已开放的开关：上下文策略、步数/时长/Token 上限、重试与退避、熔断阈值、工具超时、审批开关与受控工具、记忆开关与预算、只读并发、Mock 延迟等（见 `runtime_config.py`），实验时可逐项覆盖做 A/B。

---

## 十一、观测、事件与回放

**这一章讲什么**：整个过程留下了什么痕迹、前端实时时间线怎么来的、Kafka 挂了会怎样、怎么零成本重放一次运行。

### 11.1 事件的两条路

![guide-events](../assets/guide-events.svg)

> **图 14：事件与可观测** —— 01 一次 run 的典型事件时间线（run.started → context.built → llm.response → tool.call → tool.result → checkpoint.saved → verification.result → run.finished）；02 事件的三路去向（SSE / Kafka 落库 / 指标）；03 前端时间线怎么读。

| 去向 | 机制 | 特点 |
|---|---|---|
| SSE | Redis Pub/Sub 频道 `agentrun:events:<run_id>` | 即时、可丢；断线重连先收 `snapshot` |
| 落库 | Kafka `agentrun.trace` → trace-consumer 批量写 `trace_events` / `token_ledger` | 稍慢、最终一致；失败的批次进 `agentrun.trace.dlq` |
| 指标 | `/metrics` 从 PostgreSQL 聚合；可选 OTel span | 给监控用 |

**批量发送**（`engine/events.py`）：`EventPublisher` 会把普通事件缓冲起来（默认 16 条 / 0.5 秒），一次 `INCRBY` 给同一批里的**每个 run** 分配连续 seq（多 run 共享一个发布器时按 run_id 分段，不会串号），再并行发 Kafka 与 Redis。`llm.delta`、终态、审批、验证等「必须马上到」的事件强制 flush。Worker 还有一个 1 秒的周期 flush，保证 post-run 事件不滞留。

### 11.2 事件类型清单

`GET /api/v1/meta` 的 `event_types` 列出全部：

`run.started` · `context.built` · `context.overflow_retry` · `context.compacted` · `llm.delta` · `llm.response` · `llm.retry` · `tool.call` · `tool.result` · `checkpoint.saved` · `verification.result` · `circuit_breaker.tripped` · `memory.retrieved` · `memory.written` · `memory.updated` · `approval.requested` · `approval.resolved` · `approval.expired` · `plan.updated` · `guard.tool_loop` · `harness.policy_blocked` · `harness.plugin` · `subagent.finished` · `progress.clean_state_failed` · `git.committed` · `run.finished` · `run.failed` · `run.cancelled`

### 11.3 流式输出（`llm.delta`）

模型网关支持 `stream=true` 时，增量会实时推给前端：

- Provider 层解析 SSE（OpenAI 的 content / reasoning / tool_calls；Anthropic 的 text_delta / thinking_delta / input_json_delta）；
- 引擎层把增量**合并节流**：同一 `kind`（content / reasoning）累计到 400 字符或过去 250ms 就发一条 `llm.delta`；
- `llm.delta` **只走 SSE，不写 trace 表**（否则事件量会爆炸），文本先脱敏再发；
- 前端把连续同 `step+kind` 的增量折叠成一条，显示「已合并 N 段」；
- `limits.llm_stream=false` 可关闭；关闭后非流式路径行为完全一样。

![streaming](../assets/streaming.svg)

> **图 15：流式输出** —— Provider 解析 → 引擎 400 字符/250ms 合并 → 只走 SSE 不落库 → 前端折叠展示。

### 11.4 回放（`POST /runs/{id}/replay`）

回放是为了**验证改代码没有回归**：拿一次已经跑完的 run，用**录制的原料**重跑一遍，比较结果。

| 模式 | LLM 响应 | 工具结果 | 验证结果 | 成本 | 用途 |
|---|---|---|---|---|---|
| `full` | 录制 | 录制 | 录制 | 0 | 改引擎/上下文/提示词后验证行为不变 |
| `tool_snapshot` | 实时 | 录制 | 录制 | 有（只调模型） | 换模型对比表现 |

前提：源 run 的 trace 必须已经落库，否则返回 409。录制原料存在 `tool_snapshots` 表与 trace 事件里。

---

## 十二、模型接入（Provider 适配）

**这一章讲什么**：怎么接不同厂商的模型；出错重试、降级、熔断、成本核算怎么做。

### 12.1 统一内部协议

业务层永远只和内部对象打交道：`Message`、`ToolCall`、`ChatRequest`、`ChatResponse`、`Usage`。各家 API 的差异全在适配器里消化。

![provider](../assets/provider.svg)

> **图 16：Provider 适配** —— 协议适配、fallback 降级链、健康熔断、成本核算与熔断、观测脱敏。

### 12.2 内置 Profile 与配置

`config/providers.yaml` 支持 `${VAR}` 和 `${VAR:-default}` 环境变量插值：

| Profile | type | 默认模型 / 地址 | 说明 |
|---|---|---|---|
| `mock` | mock | 按题目 `mock_plan` | 离线确定性，零 Key 跑通全链路 |
| `deepseek` | openai_compatible | `deepseek-chat` @ `https://api.deepseek.com/v1` | `pass_reasoning_content: true` |
| `glm` | openai_compatible | `glm-4-plus` @ `https://open.bigmodel.cn/api/paas/v4` | 可覆盖 `GLM_MODEL` |
| `custom` | openai_compatible | 由 `CUSTOM_LLM_*` 决定 | 任意 OpenAI 风格端点 |
| `claude` | anthropic | `claude-sonnet-4-5` @ `https://api.anthropic.com/v1` | 原生 Messages API，支持 extended thinking |

加一个新端点就是加一段 YAML：

```yaml
profiles:
  my_llm:
    type: openai_compatible
    model: ${MY_MODEL:-my-model}
    base_url: ${MY_BASE_URL:-https://example.com/v1}
    api_key: ${MY_API_KEY:-}
    requires_api_key: true
    context_window: 65536
    max_output_tokens: 4096
    supports_tools: true
    rate_limit: { rpm: 60, tpm: 200000, window_seconds: 60 }
    price_input_per_m: 0.27
    price_output_per_m: 1.10
```

常用顶层能力：

- `fallbacks: [glm, deepseek]`：**降级链**——由于限流/超时/网络/5xx 这类可重试错误失败时，自动换下一个；鉴权/配置错误不会换（换也没用）；
- `price_input_per_m` / `price_output_per_m`：按实际应答方单价算 `cost_usd`；
- `breaker_failures` / `breaker_cooldown_seconds`：连续可重试失败达到阈值后**熔断**该 Provider 一段时间，期间降级链直接跳过它；
- `pass_reasoning_content`：多轮工具调用时把 assistant 的思考内容原样回传（DeepSeek 等需要）。

### 12.3 OpenAI 兼容适配器的细节（`providers/openai_compat.py`）

- 请求构造：`messages` 转换、`tools` 下发、`tool_choice`（auto / required / none / 指定工具）、`reasoning_effort`、`response_format`、`stream` + `stream_options.include_usage`；
- 响应解析：`content`、`tool_calls`（JSON 参数解析失败会保留 `parse_error` 交引擎回灌，而不是崩溃）、`reasoning_content`、`usage`（缺失时本地估算兜底）；
- 错误归一化：429 → `RateLimitError`（解析 `Retry-After`）；超时 → `ProviderTimeoutError`；网络 → `NetworkError`；5xx → `ServerError`；401/403 → `AuthError`；上下文超限特征 → `ContextOverflowError`（触发深压缩重试）；其余 4xx → `InvalidRequestError`。

### 12.4 Anthropic 原生适配器（`providers/anthropic.py`）

走 `/v1/messages`，不做 OpenAI 模拟：

- 内部 → Anthropic：`system` 提升为顶层字段；assistant 的 `tool_calls` → `tool_use` 块；`role=tool` → `user` 消息里的 `tool_result`（并发的多个工具结果合并到同一条 user 消息）；function 工具 → `name/description/input_schema`；
- Anthropic → 内部：`text` → content、`thinking` → reasoning_content、`tool_use` → ToolCall、`stop_reason` → finish_reason；
- `tool_choice`：auto → `auto`、required → `any`、none → `none`、指定工具 → `{type: tool, name}`；
- `reasoning_effort`：low/medium/high/xhigh → extended thinking 的 `budget_tokens`（1024/2048/4096/8192），并保证 `max_tokens > budget`、`temperature=1.0`；
- 流式：解析 `message_start / content_block_start / content_block_delta / message_delta`。

### 12.5 健康探测与熔断

`GET /api/v1/providers/health` 返回每个 Provider 的熔断状态（closed / open、失败计数、冷却剩余时间）；`?probe=true` 会额外发一次主动探测（`health_path` 或 `/models`，5 秒超时，**永远不抛错**）。

熔断器是在 **Worker 进程内**的（`ProviderHealth` 单例），所以只影响执行链路；API 的健康端点看到的是同一进程内的状态（api 与 worker 是不同容器，各自维护）。如果希望集中告警，看 `/metrics` 或把 OTel 打开。

---

## 十三、配置体系与 API 一览

**这一章讲什么**：这么多配置项，哪个覆盖哪个；有哪些接口。

### 13.1 四层优先级

![guide-config](../assets/guide-config.svg)

> **图 17：配置优先级** —— 第 1 层代码默认值（`runtime_config.py`）→ 第 2 层服务端配置（`.env` / `providers.yaml` / `harness.yaml`）→ 第 3 层请求级 `config` 覆盖 → 第 4 层 Profile 天花板。

从高到低：

1. **请求显式设置**：写在 `POST /runs` 的 `config` 里、且被记进 `config.harness.explicit` 的治理项 → 请求赢（但只在 Profile 允许范围内）；
2. **Profile 声明**：`config.harness.profile` 选中的 Profile → 作为上限约束；
3. **服务端配置**：`.env` 的 `AGENTRUN_*`、`providers.yaml`、`harness.yaml`；
4. **代码默认值**：`DEFAULT_RUN_CONFIG`，兜底。

几个特殊规则：

- `harness.yaml` 和 `providers.yaml` 改完**不用重启**：运行时按文件 mtime 判断是否重新加载；
- `AGENTRUN_GIT_COMMIT=true` 只改「服务端默认」，请求里显式写 `git_commit.enabled` 仍然优先；
- Profile 可以绑定 `provider` / `model`：请求不写就用它，写了就以请求为准；
- 所有数值字段都会被 `clamp` 回合法范围（防止请求传 `max_steps: 99999`）。

### 13.2 默认运行配置

```json
{
  "context": {
    "strategy": "optimized", "max_context_tokens": 24000, "reserve_output_tokens": 2048,
    "keep_recent_rounds": 3, "summary_token_budget": 600,
    "tool_output": { "tier1_trigger_tokens": 1500, "tier1_keep_tokens": 800,
                     "tier2_trigger_tokens": 6000, "tier2_keep_tokens": 400, "hard_keep_tokens": 200 },
    "enable_truncation": true, "enable_tool_result_clearing": true, "enable_compaction": true,
    "enable_model_compaction": false, "enable_state_recovery": true, "enable_memory_flush_prompt": true,
    "clear_reasoning_content": true
  },
  "limits": {
    "max_steps": 12, "max_run_seconds": 900, "max_tokens_per_run": 120000,
    "llm_max_retries": 2, "llm_backoff_base_seconds": 1.0, "llm_backoff_max_seconds": 20.0,
    "circuit_breaker_failures": 5, "rate_limit_max_wait_seconds": 30,
    "tool_timeout_seconds": 45, "max_tool_timeout_seconds": 120, "max_output_chars": 20000,
    "max_output_tokens": 2048, "max_cost_usd": 0.0, "llm_stream": true,
    "tool_choice": "auto", "reasoning_effort": ""
  },
  "verification": { "enabled": true, "timeout_seconds": 120 },
  "evaluation": { "judge": { "enabled": false, "provider": null, "model": null } },
  "memory": { "enabled": true, "write_enabled": true, "tool": true, "scope_mode": "category",
              "max_items": 3, "token_budget": 350, "min_confidence": 0.5,
              "retrieval": "bm25", "ttl_days": 0, "merge_threshold": 0.8 },
  "planning": { "enabled": true },
  "tools": { "parallel_readonly": true, "max_repeated_calls": 3 },
  "approval": { "enabled": false, "tools": ["run_command"], "timeout_seconds": 0 },
  "harness": { "profile": "", "plugins": [], "explicit": [] },
  "git_commit": { "enabled": false, "message": "" },
  "progress": { "enabled": true, "clean_state_check": false },
  "mock_step_delay_seconds": 0.0
}
```

> 请求里只需要写你要改的那部分，其余自动继承。比如只改步数：`{"limits": {"max_steps": 24}}`。

### 13.3 关键环境变量

| 变量 | 默认 | 说明 |
|---|---|---|
| `AGENTRUN_DEFAULT_PROVIDER` | `mock` | 默认 Provider |
| `AGENTRUN_JUDGE_PROVIDER` | `mock` | Judge 默认 Provider |
| `AGENTRUN_API_TOKEN` | 空 | 设置后启用 Bearer 鉴权 |
| `AGENTRUN_AUTH_REQUIRE_ROLES` | `false` | `true` 时写操作必须带角色头（生产建议 true） |
| `AGENTRUN_APPROVAL_REQUIRE_SEPARATE_ACTOR` | `false` | 审批人必须不同于提交人 |
| `AGENTRUN_APPROVAL_TIMEOUT_SECONDS` | `0` | 审批超时秒数（0 不超时） |
| `AGENTRUN_PRIVACY_REDACT_TRACES` | `true` | 轨迹脱敏 |
| `AGENTRUN_PROJECT_MAX_CONCURRENT_RUNS` / `_RUNS_PER_HOUR` / `_MONTHLY_COST_USD` | `0` | 项目配额服务端默认（0 不限） |
| `AGENTRUN_RETENTION_TRACE_DAYS` / `_RUN_DAYS` / `_MEMORY_DAYS` | `30 / 90 / 0` | 保留期清理 |
| `AGENTRUN_SANDBOX_MAX_CONTAINERS` | `8` | 沙箱并发上限 |
| `AGENTRUN_SANDBOX_USER` | 空 | 沙箱内运行用户（如 `1000:1000`） |
| `AGENTRUN_GIT_COMMIT` | `false` | 默认开启 git 提交 |
| `AGENTRUN_ALLOW_LOCAL_GIT_CLONE` | `false` | 允许 `file://` 克隆 |
| `AGENTRUN_OTEL_ENABLED` / `_ENDPOINT` / `_SERVICE_NAME` | `false` / 空 / `agentrun` | OpenTelemetry |
| `WORKER_MAX_CONCURRENCY` | `2` | Worker 并发 |
| `API_PORT` / `WEB_PORT` | `8000` / `8080` | 宿主机端口 |

### 13.4 API 一览（前缀 `/api/v1`）

| 方法 | 路径 | 说明 | 需要角色 |
|---|---|---|---|
| GET | `/health` | DB / Redis / Kafka / MCP 健康 | 公开 |
| GET | `/meta` | 默认配置、事件类型、状态列表、策略开关 | 读 |
| GET | `/providers` | Provider 列表（脱敏） | 读 |
| GET | `/providers/health` | 熔断状态；`?probe=true` 主动探测 | 读 |
| GET | `/harness/profiles` | Profile 目录 | 读 |
| GET | `/stats/overview` | 总览统计 | 读 |
| GET | `/metrics` | Prometheus 文本指标 | 读 |
| GET | `/benchmarks/tasks` | 基准题目录（`category` / `difficulty` / `search`） | 读 |
| GET | `/benchmarks/tasks/{id}` | 题目详情 | 读 |
| POST | `/tasks` | 注册自定义任务 | admin |
| GET | `/tasks` | 自定义任务列表 | 读 |
| POST | `/runs` | 创建任务（头 `Idempotency-Key`） | requester |
| GET | `/runs` | 列表（`status` / `task_id` / `provider` / `project_id` / 分页） | 读 |
| GET | `/runs/{id}` | 详情 + 结果 + diff + 最近 Judge | 读 |
| GET | `/runs/{id}/trace` | 轨迹 + Token 账本（`after_id` 增量，`limit` 分页） | 读 |
| GET | `/runs/{id}/checkpoints` | 检查点摘要列表；`/checkpoints/{step}` 完整状态 | 读 |
| GET | `/runs/{id}/stream` | SSE：`snapshot` → `run_event` → `end` | 读 |
| POST | `/runs/{id}/cancel` | 取消 | requester/approver/admin |
| POST | `/runs/{id}/resume` | 续跑（可带 `{config}`） | requester/approver/admin |
| POST | `/runs/{id}/approve` | 审批 `{decision, tool_call_id?, comment?}` | approver/admin |
| POST | `/runs/{id}/replay` | 回放 `{mode, config?}` | requester/approver/admin |
| POST | `/runs/{id}/judge` | 触发 Judge | requester/approver/admin |
| GET | `/runs/{id}/judgements` | Judge 记录 | 读 |
| POST | `/experiments` | 创建对照实验 | requester/approver/admin |
| GET | `/experiments` | 实验列表（`project_id` 过滤） | 读 |
| GET | `/experiments/{id}` | 实验报告 | 读 |
| GET | `/experiments/compare?a=&b=` | A/B 对比 | 读 |
| GET | `/memories` | 记忆列表（`scope` / `kind` / `include_inactive`） | 读 |
| DELETE | `/memories/{id}` | 软停用记忆 | approver/admin |
| GET | `/memories/audit` | 记忆审计 | 读 |
| GET | `/approvals/pending` | 跨 run 待审批收件箱 | 读 |
| GET / PUT | `/projects/{id}/quota` | 项目配额（PUT 需 admin） | 读 / admin |

调用示例（严格角色模式下）：

```bash
BASE=http://127.0.0.1:8000/api/v1
H='-H Content-Type:application/json -H X-AgentRun-Roles:requester -H X-AgentRun-Actor:alice'

# 提交
RUN=$(curl -s -X POST $BASE/runs $H -H "Idempotency-Key: $(uuidgen)" \
  -d '{"task_id":"py-fix-001","provider":"custom"}' | python -c "import sys,json;print(json.load(sys.stdin)['id'])")

# 看状态
curl -s $BASE/runs/$RUN | python -m json.tool | head -40

# 看轨迹（只看最后 10 条）
curl -s "$BASE/runs/$RUN/trace?limit=10" | python -c "import sys,json;[print(e['type']) for e in json.load(sys.stdin)['events']]"

# 实时流
curl -N $BASE/runs/$RUN/stream

# 审批（另一个 actor）
curl -s -X POST $BASE/runs/$RUN/approve \
  -H "Content-Type: application/json" -H "X-AgentRun-Roles: approver" -H "X-AgentRun-Actor: bob" \
  -d '{"decision":"approved"}'
```

---

## 十四、故障排查与上线检查清单

**这一章讲什么**：失败了怎么查、常见报错怎么处理、接真实业务前要逐项确认什么。

### 14.1 14 类 failure_reason 对照表

![guide-failures](../assets/guide-failures.svg)

> **图 18：失败原因对照表** —— 每一行是「原因 / 含义 / 去哪里看 / 通常怎么处理」。

| failure_reason | 含义 | 去哪里看 | 通常怎么办 |
|---|---|---|---|
| `step_limit` | 步数用完 | `current_step` = `max_steps`；轨迹最后几轮 | `resume`（自动 +6 步）或调大 `max_steps` |
| `budget_exceeded` | token 或成本超预算 | `result.tokens / cost_usd` | `resume` 会翻倍预算，或调大 `limits` |
| `timeout` | 超过 `max_run_seconds` | 耗时超过 900s | `resume` 会翻倍时长 |
| `test_failed` | 隐藏单测没过且模型放弃 | `verification.result.output` 尾部 | 看失败日志；续跑让它继续改 |
| `tool_loop` | 连续同工具同参数被守卫拦 3 次 | `guard.tool_loop` 的 signature | 换模型/提示词；确认工具返回是否让它困惑 |
| `circuit_breaker` | 工具连续基础设施失败 | `circuit_breaker.tripped` | 检查 MCP / 沙箱容器健康 |
| `context_overflow` | 上下文超限且深压缩重试仍失败 | `context.overflow_retry` | 调小 `keep_recent_rounds` 或换大窗口模型 |
| `rate_limited` | Provider 限流等待超时 | `llm.retry`、providers.yaml 的 `rate_limit` | 调大限流配额或换 Provider / 加 fallback |
| `llm_error` | 模型调用重试耗尽 | `llm.retry`、worker 日志 | 看 `/providers/health` 与网关状态 |
| `auth_error` | API Key 无效或缺失 | `/providers` 的 `api_key_configured` | 填 `.env` 的 Key，重启容器 |
| `invalid_request` | 请求被 Provider 拒绝 | worker 日志里的响应体 | 检查模型名、`max_tokens`、tools 格式 |
| `provider_config` | Provider 配置错误 | 启动日志 `ProviderConfigError` | 检查 `providers.yaml` 与 type |
| `sandbox_error` | 沙箱或 MCP 不可用 | worker 日志、`docker ps` | 检查 mcp-server、docker.sock、沙箱镜像 |
| `approval_gate_error` | 审批门控自身异常 | `approval.*` 事件、`pending_approval` | 看 `run_approvals` 与 worker 日志 |
| `cancelled` | 被取消或审批超时 | `cancel_requested_at` / `approval.expired` | 可 resume；审批超时调大 `timeout_seconds` |
| `internal_error` | 未预期异常 | worker 日志 traceback | 带 traceback 提 issue |

> 另外 worker 在进入引擎前还有两个早期失败：`invalid_task`（任务不存在）、`workspace_error`（工作区准备失败）；审批超时是 `cancelled` 下的 `failure_reason=approval_timeout`。

### 14.2 排障三板斧

```bash
# 1. 看 run 的最后状态与失败原因
curl -s http://127.0.0.1:8000/api/v1/runs/<id> | python -m json.tool | grep -E 'status|failure_reason|error|verification_passed'

# 2. 看轨迹最后 20 条事件（谁卡住了）
curl -s "http://127.0.0.1:8000/api/v1/runs/<id>/trace?limit=20" | python -c "
import sys, json
for e in json.load(sys.stdin)['events']:
    print(e['seq'], e['type'], str(e['payload'])[:120])
"

# 3. 看 worker 日志
docker logs --tail 100 app-worker-1
```

### 14.3 常见现场与处理

| 现场 | 可能原因 | 处理 |
|---|---|---|
| 提交返回 403 | 开了角色校验但没带角色头 / 角色不够 | 带 `X-AgentRun-Roles: requester` 或 admin |
| 提交返回 429 | 项目配额超限 | `GET /projects/{id}/quota` 看用量；`PUT` 调大或等时间窗 |
| 任务一直 `queued` | Worker 没起来 / Kafka 不通 / 对账未触发 | `docker compose ps`；`docker logs app-worker-1`；查 `/health` 的 kafka |
| 任务一直 `running` 不动 | 模型请求超时在重试；或 Worker 挂了 | 看 worker 日志与 `/providers/health`；对账会自动重派失联任务 |
| 卡在 `waiting_approval` | 没人审批 | 控制台「审批中心」或 `POST /runs/{id}/approve` |
| 模型总说「无法读取文件」 | 沙箱或 MCP 坏了 | 看 worker 是否报 `sandbox_error`；`docker ps` 有没有遗留沙箱容器 |
| 模型总调同一个工具 | 返回内容让它困惑，或参数错被拒 | 看 `tool_loop` 事件的 signature 与 `tool.result` 的报错 |
| 验证总失败但模型说改好了 | 模型改了测试文件被恢复 / 没改对 | 看 `verification.result` 的 `tampered_protected` 与 `output` |
| 改了 `.env` 不生效 | 容器没重启 | `docker compose up -d api worker` |
| 改了 `harness.yaml` 不生效 | 文件路径不对（容器里是 `/app/config/harness.yaml`） | 确认容器内文件；mtime 热加载只对已挂载/存在的文件有效 |
| `docker compose up` 报 `fork/exec /usr/sbin/iptables` | 宿主机 iptables 软链丢失 | `docker run --rm --network=none -v /:/hostfs:rw alpine ln -sfn /usr/sbin/iptables-nft /hostfs/usr/sbin/iptables` |

### 14.4 上线前检查清单

- [ ] `.env` 已设置 `AGENTRUN_AUTH_REQUIRE_ROLES=true`，由网关统一注入 `X-AgentRun-Roles`；
- [ ] 设置了 `AGENTRUN_API_TOKEN`（如果网关不能做认证）；
- [ ] `AGENTRUN_APPROVAL_REQUIRE_SEPARATE_ACTOR=true`、`AGENTRUN_APPROVAL_TIMEOUT_SECONDS` 设了合理值；
- [ ] `AGENTRUN_PRIVACY_REDACT_TRACES=true`（默认）；
- [ ] 项目配额（并发 / 每小时 / 月成本）设了非 0 值；
- [ ] 默认 Provider 指向真实模型；`/providers/health?probe=true` 正常；
- [ ] 沙箱镜像已构建（`agentrun-sandbox:latest` 存在），`AGENTRUN_SANDBOX_MAX_CONTAINERS` 与机器规格匹配；
- [ ] `AGENTRUN_ALLOW_LOCAL_GIT_CLONE=false`（默认）；
- [ ] 保留期 `RETENTION_*` 按磁盘规划设置；
- [ ] 迁移已跑到 head：`docker exec app-api-1 alembic current`；
- [ ] 三套 e2e 通过：mock 36/36、真实模型 10/10、稳定性 6/6；
- [ ] 备份策略：PostgreSQL 定期 dump + `/opt/agentrun/data` 目录。

---

## 十五、测试体系与扩展开发

**这一章讲什么**：改代码前后该跑哪些测试；想扩展工具/插件/Profile 怎么下手；怎么本地跑起来。

### 15.1 五层测试各管什么

![guide-testing](../assets/guide-testing.svg)

> **图 19：五层测试体系** —— L1 单元（127 项）、L2 基准校验（50 题）、L3 Mock 端到端（36 项）、L4 真实模型端到端（10 项）、L5 稳定性巡检（6 项），每层给了命令与用途。

| 层 | 命令 | 数量 | 需要什么 |
|---|---|---|---|
| L1 单元 | `cd backend && pytest -q` | 127 | 什么都不需要（假 Provider / 假 Redis） |
| L2 基准校验 | `python benchmarks/build_tasks.py --validate` | 50 题 | 只需要 Python |
| L3 Mock e2e | `python scripts/e2e_smoke.py --base-url ... --roles admin,approver,requester` | 36 | 部署好的服务 |
| L4 真实模型 e2e | `python scripts/e2e_real_model.py --base-url ... --provider custom` | 10 | 部署好的服务 + 模型 |
| L5 稳定性 | `python scripts/e2e_stability.py --base-url ... --provider custom` | 6 | 同上 |

> 仓库本机 Windows 示例（依赖装在 `项目代码实现/.deps`）：
> `cd backend && PATH="../../.deps/pywin32_system32:$PATH" PYTHONPATH="../../.deps;../../.deps/win32;../../.deps/win32/lib;." python -m pytest tests -q`

L3/L4/L5 跑在服务器上时，脚本可以 `docker cp` 进 `app-api-1` 执行（它只需要标准库 `urllib`）；真实模型 e2e 会自动批准 `coding_strict` 的审批门控（用不同 actor），并验证职责分离 403。

### 15.2 本地开发跑起来

```bash
# 后端（不依赖 Docker 也能跑单测；完整跑需要 PostgreSQL/Redis/Kafka）
cd backend
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
pytest -q

# 前端
cd frontend
npm install
npm run dev      # 开发模式，代理 /api 到 localhost:8000
npm run build    # 产物 dist/
npx tsc --noEmit # 类型检查
```

基础设施也可以只起中间件：`docker compose up -d postgres redis kafka`，然后本地 `uvicorn agentrun.api.main:app --reload` + `python -m agentrun.worker.runner`。

### 15.3 三种扩展方式

**① 换业务：加一个 Profile（最常见，不改代码）**

```yaml
profiles:
  code_review:
    display_name: Read-only Code Review
    prompt_preset: analysis
    tools: [search_code, read_file]
    read_only_tools: [search_code, read_file]
    plan_tool: true
    verification: false
    memory: { enabled: false, tool: false }
    approval: { enabled: false, tools: [] }
    protected_paths: ["tests/**", ".git/**", ".env*"]
    loop_guard: { max_repeated_calls: 3, max_blocks: 3 }
    parallelism: { read_only: true }
    plugins: []
```

**② 加一个插件（挂 Hook / 加工具策略）**

```python
# my_plugin.py
from agentrun.harness.policies import ToolPolicyDecision

async def register(ctx):
    async def on_tool_after(payload):
        await ctx.emit_event("my.audit", {"tool": payload["tool_name"], "step": payload["step"]})

    ctx.on("tool.after", on_tool_after)

    class DenyDangerousShell:
        name = "deny_dangerous_shell"
        def evaluate(self, call, state):
            if call.name == "run_command" and "rm -rf" in str(call.arguments.get("command", "")):
                return ToolPolicyDecision(action="block", reason="dangerous command", error_type="plugin_denied")
            return None

    ctx.add_tool_policy(DenyDangerousShell())
```

把 `"module.path:register"` 加进 `allowed_plugins`（部署环境要让模块在 `PYTHONPATH` 上），然后在 Profile 的 `plugins` 或请求的 `config.harness.plugins` 里引用它。轨迹里出现 `harness.plugin` 事件即生效。

**③ 加一个工具（内置或外部 MCP）**

- 外部：在 `harness.yaml` 顶层 `external_mcp_servers` 声明，Profile 用 `mcp_tools` 引用，零代码；
- 内置：在 `mcp_server/server.py` 加 MCP 工具，在 `engine/tools.py` 注册 Schema 与 ToolProxy 校验规则，在 Profile 的 `tools` 里开放。

### 15.4 常见改动与要跑的测试

| 你改了什么 | 至少跑 |
|---|---|
| `context/` 压缩逻辑 | L1（test_context / test_compactor）+ L3 |
| `harness/` 策略/门控/插件 | L1（test_harness / test_security）+ L3 |
| `providers/` 适配 | L1（test_providers / test_provider_enhancements）+ L4 |
| `engine/loop.py` 主循环 | L1 全量 + L3 + L4 |
| `mcp_server/sandbox.py` 沙箱/验证 | L1（test_security / test_tools_validation）+ L2 + L3 |
| `api/main.py` 接口 | L1 + L3（e2e 会打全部接口） |
| 前端 | `tsc --noEmit` + 手动点一遍 |

> 更细的「每类测试覆盖了什么」见 15.5，部署环境实测过的安全/治理行为见 15.6。

### 15.5 单元测试覆盖了什么

`cd backend && pytest -q` 的 127 项测试全部使用假 Provider / 假 Redis / 内存对象，不依赖数据库、模型或 Docker，覆盖：

- **上下文**：分档裁剪、`naive` 对照、完整轮次回收后 tool_call 配对不变量、旧工具结果占位符清理、模型摘要压缩（compactor）、旧 reasoning 清理、压缩前记忆落盘提醒、运行态注入、预算取 min、动态状态不污染 system 稳定前缀；
- **Provider**：OpenAI 兼容请求构造 / 工具调用解析 / 错误映射 / 超时 / 缺失 Key、Mock 计划与窗口溢出、YAML 环境变量插值、fallback 链、Anthropic 请求翻译（system 提升、tool_use/tool_result、并发 tool_result 合并、tool_choice、extended thinking）与 SSE 聚合、OpenAI 侧 tool_choice / reasoning_effort / response_format、熔断跳过与冷却恢复、健康探测；
- **工具与安全**：ToolProxy 路径穿越 / 权限边界 / 超时钳制 / 快照回放 / 外部 MCP 路由；`search_code` / `workspace_diff` / `verify_task` 拒绝 symlink 逃逸；项目指令加载拒绝 symlink；memory 工具路径穿越与 symlink 拒绝、按开关暴露；日志脱敏；git 工作区克隆策略（默认禁 `file://`、ref 校验）；trace consumer 畸形消息直投 DLQ；
- **Harness**：Profile 解析与「只能收紧不能放宽」上限语义、权限规则引擎（allow/ask/deny + protected_paths）、危险命令升级审批、审批风险分级与预览、审批超时上限、Hook 决策语义（block / rewrite / 优先级短路）与超时/错误隔离、外部插件白名单、Profile 绑定 Provider/模型与热加载、计划工具校验、循环守卫只计连续重复（交错 read/edit 不误判）；
- **记忆 / Skills / 子 Agent / 扩展**：项目级记忆 scope、BM25 检索（标识符拆分/中文二元组、相关文档排序高于无关文档）、TTL 过滤与合并阈值、`memory` 配置归一化；Skills 索引导入与按需加载、未知/穿越/非 md 资源拒绝；子 Agent 独立上下文/只读工具限制/摘要截断/成本计入父 run；git baseline 与提交（含禁用 hooks）；progress 往返与 clean-state 门控；角色解析/层级/强制模式与兼容模式；
- **执行与性能**：增量检查点编码/解码/全量回退；事件批量发送与 flush、多 run 共享发布器按 run 分段分配 seq；MCP 连接池复用与过期回收；沙箱 ripgrep 优先与回退；流式增量合并（400 字符/250ms 阈值、只走 SSE 不落 trace）与缓冲重置；`AGENTRUN_GIT_COMMIT` 服务端默认与单次覆盖；OTel no-op 与 InMemory span、Alembic 迁移可加载与无 alembic 回退。

### 15.6 已实测的关键安全与治理特性

以下都是在部署环境（真实 Docker / PostgreSQL / Redis / Kafka）上实测过的行为：

- **Docker 沙箱隔离**：容器内连接外网报 `Network is unreachable`；`sleep 5` 在 1s 超时下 137 强杀；写 `/etc` 返回 `Read-only file system`；`NetworkMode=none`、512MB 内存、1 核、64 PID、`CapDrop=ALL`、`no-new-privileges`；任务结束无残留容器。
- **并发实验**：4 任务并发全部成功、Judge 4/4 完成。
- **死信队列**：非法消息进入 `agentrun.runs.dlq`，不阻塞正常任务。
- **限流**：Redis + Lua 滑窗正确拒绝超出 RPM / TPM 的请求。
- **Harness 治理**：长期记忆写入 / 召回 / 停用；审批通过恢复、拒绝回灌；`update_plan` 计划持久化；重复工具调用被守卫拦截并最终以 `tool_loop` 失败。
- **可插拔 Harness**：`coding_strict` Profile 无需在请求写审批配置即触发 `waiting_approval`，批准后从检查点恢复并验证通过；`coding_audit` Profile 加载示例插件并在轨迹中产生 `harness.plugin`（run.start / tool.after / verification.finished / run.finish）；`read_only_analysis` Profile 将越权的 `edit_file` 以 `harness.policy_blocked` 拦截并回灌模型，任务仍可收敛。
- **Provider 适配**：假 OpenAI 服务端到端验证 Bearer 鉴权、tools 下发、`reasoning_content` 多轮回传、usage 落账。
- **真实模型（qwen4-35b-a3b）**：工具循环修复 `py-fix-001` 并通过隐藏单测；全量回放；`coding_strict` 审批门控自动批准后成功；职责分离 403；子 Agent 隔离只读循环；3 并发 run；运行中取消；审批超时自动拒绝。

---

## 十六、代码阅读顺序与常见疑问

**这一章讲什么**：想深入读源码，从哪看起；以及新人最常问的几个问题。

### 16.1 推荐阅读顺序

1. `backend/agentrun/config.py`、`runtime_config.py` —— 先知道有哪些配置项、默认值是多少；
2. `backend/agentrun/models.py` —— 14 张表，知道数据长什么样；
3. `backend/agentrun/api/main.py` 的 `create_run` / `get_run_trace` / `approve_run` —— 外部的门；
4. `backend/agentrun/worker/runner.py` 的 `process_run` —— 任务怎么被领走、怎么收尾；
5. `backend/agentrun/engine/loop.py` 的 `execute` / `_run_step` —— 心脏，先看主干再看 `_call_model`、`_handle_tool_calls`；
6. `backend/agentrun/harness/runtime.py` —— 治理怎么装配；`policies.py`、`gates.py`；
7. `backend/agentrun/engine/tools.py` —— 工具怎么校验、执行、录快照；
8. `backend/agentrun/mcp_server/sandbox.py` —— 沙箱容器怎么建、验证怎么跑；
9. `backend/agentrun/context/manager.py` —— 上下文怎么裁；
10. `backend/agentrun/providers/openai_compat.py` —— 请求/响应怎么转；
11. `scripts/e2e_smoke.py` —— 把上面全串起来的「活文档」。

### 16.2 常见疑问

**Q：为什么任务提交后不马上有结果？**
A：提交是异步的——`POST /runs` 只负责落库和派发，真正执行在 Worker。轮询 `GET /runs/{id}` 或订阅 SSE `/runs/{id}/stream`。

**Q：`waiting_approval` 卡住了怎么办？**
A：不是坏了，是等你拍板。打开控制台「审批中心」或调 `POST /runs/{id}/approve`。如果设了 `approval.timeout_seconds`，到期会自动拒绝并取消。

**Q：同一个任务再提交一次，会跑两次吗？**
A：带同一个 `Idempotency-Key` 不会，会返回原来的 run（200，头 `Idempotent-Replayed: true`）。换了 key 就是新任务。

**Q：`error: budget_exceeded` 之后 `resume`，预算会重置吗？**
A：不会重置已消耗的 token/成本，但默认会放宽导致失败的上限（步数 +6、Token 预算 ×2、时长 ×2），可以在 resume 的 body 里传 `config` 精确控制。

**Q：模型说「已修复」，为什么状态是 `failed`？**
A：因为还要跑隐藏单测。最终答复不等于任务成功，`verification.result` 会告诉你 `pytest` 的输出。

**Q：回放会花钱吗？**
A：`full` 模式不会（LLM 响应、工具结果、验证结果全部用录制的）；`tool_snapshot` 会（实时调模型，只复用工具结果）。

**Q：我改了测试文件，为什么验证还是失败？**
A：验证前会从可信基线恢复 `tests/`、`conftest.py`、`pytest.ini` 等受保护文件，并在 `verification.result.tampered_protected` 里记录你改过哪些。

**Q：为什么 system prompt 里看不到记忆和已改文件？**
A：这是故意的。它们放在上下文尾部的动态 `user` 消息里，保证 system 前缀稳定，能命中 prompt cache（见 7.3）。

**Q：能不能不开 Docker 只跑单测？**
A：可以，`pytest -q` 完全不需要 Docker / 数据库 / 模型（都是 fake 对象）。但完整跑一个真实任务需要 PostgreSQL + Redis + Kafka + mcp-server + 沙箱镜像。

**Q：怎么换成别的业务，比如做数据分析 Agent？**
A：改三样：工具集（`mcp_server/server.py` 或外部 MCP）、验证规则（`sandbox.py` 的 `verify_task` 或关闭 `verification`）、Profile（`harness.yaml` 加一个）。引擎、调度、审批、记忆都能复用。

---

## 十七、已知限制与路线图

**这一章讲什么**：这套系统现在**做不到**什么、哪些是刻意取舍；这样你在评估它能不能接自己的业务时不会误判。

- **基准任务为合成任务**：当前 50 题是小型、确定性的合成 Python 仓库（参考 SWE-bench 形式），不等同于 SWE-bench 真实仓库难度；已提供 `POST /tasks` 自定义任务入口（`empty / files / local_dir / git` 工作区 + 可选 `test_command`），可接入真实小仓库。
- **实时性**：Kafka trace 写入有亚秒级批量延迟；前端通过 SSE 获得即时事件，断线重连自动快照补偿。
- **回放语义**：`full` 回放依赖源运行 trace 已完全落库；`tool_snapshot` 模式验证结果来自录制。
- **取消粒度**：取消在步骤边界生效（LLM 请求进行中需等待返回）。
- **认证**：单用户 API Token（可选）+ 网关透传角色头（`requester / approver / admin / viewer`），项目级并发 / 频率 / 月成本配额（服务端默认 + 按项目覆盖）；未做完整账号体系与计费账单，生产建议在前端网关加 TLS 与 SSO。
- **竞态边界**：工具调用轮次内崩溃会从上一检查点重放该轮（至少一次语义），`edit_file` 的 `replace` 对已生效修改会因 `old_str` 不匹配报错，不会静默重复修改；极端场景可改用幂等 patch 工具。
- **单机部署**：当前是单机 Docker Compose（沙箱是兄弟容器），不是 K8s Job；跨机扩展需要把沙箱换成 K8s Job / 远程执行器。
- **记忆检索**：BM25 + 置信度/命中加权，未接向量检索（语义召回有限）；可用 `memory.retrieval=lexical` 做对照。
- **路线图**：真实仓库任务导入（大仓库 tar/分支）、Kubernetes Job 沙箱、多租户与配额账户体系、多级审批与审批策略 DSL、记忆向量检索与结构化沉淀、沙箱 socket 隔离/受控出网。

---

## 十八、术语表

| 术语 | 说明 |
|---|---|
| Agent | 模型 + 循环 + 工具，能自主决定下一步动作的运行时 |
| Harness | 包在 Agent 外面的治理与配套（约束/执行/验证/沉淀） |
| Run | 一次任务执行，有独立 id、状态、配置、结果 |
| Task | 任务定义：Issue + 仓库 + 隐藏测试 |
| Benchmark | 内置 50 道基准任务 |
| Custom Task | 用户通过 `POST /tasks` 注册的任务 |
| Profile | `harness.yaml` 里的一组治理声明，是策略天花板 |
| Policy | 白名单 / 权限 / 循环守卫 / 并发等策略组件 |
| Gate | 让 run 暂停等决定的点（审批门控、验证门控） |
| Hook | 生命周期回调（run.start / tool.pre / tool.post / stop_check …） |
| Plugin | 挂在 Hook 上的外部模块（`module:register`） |
| Checkpoint | 每步结束的运行态快照，可从中续跑 |
| Resume | 从检查点继续跑 |
| Replay | 用录制原料零成本重跑 |
| Tool Snapshot | 一次工具调用的录制输入输出 |
| Trace Event | 轨迹事件（`llm.response`、`tool.call` …） |
| RunState | 运行态：消息、已改文件、命令、计划、token、成本、工具日志 |
| failure_reason | 失败分类（14 类 + 早期 2 类） |
| Memory | 跨任务沉淀的经验（`memories` 表 + `/memories` 虚拟 FS） |
| BM25 | 一种经典的关键词相关性打分算法 |
| TTL | 记忆过期时间（`expires_at`） |
| Plan Mode | `update_plan` 维护的计划 |
| Sub-agent | `spawn_agent` 委派的只读子循环 |
| Skills | 按需加载的领域说明包 |
| MCP | Model Context Protocol，工具服务协议 |
| Provider | 模型接入配置（mock / deepseek / glm / custom / claude） |
| Fallback | Provider 降级链 |
| Circuit Breaker | 熔断器：连续失败后暂时跳过 |
| Judge | 独立 LLM 评分（0–5 三维） |
| Experiment | 对照实验：一批任务 + 一套配置 |
| Quota | 项目级配额：并发 / 每小时次数 / 月成本 |
| Principal / Role | 调用方身份与角色（requester / approver / admin / viewer） |
| Actor | 操作者标识（`X-AgentRun-Actor`），用于职责分离与审计 |
| OTel | OpenTelemetry 追踪 |
| Prometheus | `/metrics` 输出的监控文本格式 |

---

## 附录 A：架构图索引

所有图由脚本生成（纯 SVG、内置文字溢出检查），改实现后重绘即可保持文档不过期：

```bash
python scripts/render_diagrams.py         # 14 张系统分主题图 → docs/assets/
python scripts/render_guide_diagrams.py   # 10 张小白指南图 → docs/assets/guide-*.svg
python scripts/build_docs.py              # 重新生成本文档站 docs/index.html + docs/guide/index.html
```

### A.1 系统分主题图（14 张）

| 文件 | 主题 | 对应章节 |
|---|---|---|
| [`architecture.svg`](../assets/architecture.svg) | 架构总览 | [3.3](#33-系统总览图怎么读) |
| [`harness.svg`](../assets/harness.svg) | Harness 治理层与 Profile | [8.1](#81-为什么把治理外置) |
| [`memory.svg`](../assets/memory.svg) | 记忆系统设计 | [7.4](#74-长期记忆跨任务的经验沉淀) |
| [`tools.svg`](../assets/tools.svg) | 工具策略与决策链 | [9.3](#93-第二道防线工具面与权限规则) |
| [`approval.svg`](../assets/approval.svg) | 审批与状态机 | [5.1](#51-状态机一个-run-能处于哪些状态) |
| [`context.svg`](../assets/context.svg) | 上下文工程五阶段 | [7.2](#72-五阶段压缩管线) |
| [`sandbox.svg`](../assets/sandbox.svg) | 安全与沙箱 | [9.4](#94-第三道防线沙箱隔离mcp_serversandboxpy) |
| [`provider.svg`](../assets/provider.svg) | Provider 适配与成本 | [12.1](#121-统一内部协议) |
| [`eval.svg`](../assets/eval.svg) | 评测闭环 | [10.2](#102-两条评估轨道l1-确定性-l2-主观) |
| [`tasks.svg`](../assets/tasks.svg) | 任务接入与工作区 | [10.1](#101-任务来源benchmark-与自定义任务) |
| [`subagent.svg`](../assets/subagent.svg) | 子 Agent | [8.6](#86-子-agentspawn_agent) |
| [`streaming.svg`](../assets/streaming.svg) | 流式输出 | [11.3](#113-流式输出llmdelta) |
| [`git.svg`](../assets/git.svg) | git 集成 | [6.7](#67-第-08-步终态与收尾workerrunnerpy-_post_run) |
| [`telemetry.svg`](../assets/telemetry.svg) | 可观测性与脱敏 | [11.1](#111-事件的两条路) |

### A.2 小白指南图（10 张）

| 文件 | 主题 | 对应章节 |
|---|---|---|
| [`guide-concepts.svg`](../assets/guide-concepts.svg) | 四个核心词 | [第一章](#一先读懂四个词它到底在解决什么问题) |
| [`guide-journey.svg`](../assets/guide-journey.svg) | 一次任务 8 步旅程 | [6.1](#61-八步旅程总览) |
| [`guide-deploy.svg`](../assets/guide-deploy.svg) | 部署地图 | [4.2](#42-九个容器各干什么) |
| [`guide-data.svg`](../assets/guide-data.svg) | 数据模型 14 张表 | [附录 B](#附录-b数据模型与关键表) |
| [`guide-config.svg`](../assets/guide-config.svg) | 配置四层优先级 | [13.1](#131-四层优先级) |
| [`guide-governance.svg`](../assets/guide-governance.svg) | 治理四问 | [9.1](#91-治理四问) |
| [`guide-resume.svg`](../assets/guide-resume.svg) | 续跑 / 回放 / 审批恢复 | [附录 C](#附录-c断点操作对照续跑-回放-审批恢复) |
| [`guide-events.svg`](../assets/guide-events.svg) | 事件与可观测 | [11.1](#111-事件的两条路) |
| [`guide-failures.svg`](../assets/guide-failures.svg) | 失败原因对照表 | [14.1](#141-14-类-failure_reason-对照表) |
| [`guide-testing.svg`](../assets/guide-testing.svg) | 五层测试体系 | [15.1](#151-五层测试各管什么) |

---

## 附录 B：数据模型与关键表

![guide-data](../assets/guide-data.svg)

> **图 20：数据模型** —— 四组表：任务与执行（runs / checkpoints / tool_snapshots / trace_events / token_ledger）、任务定义与评测（benchmark_tasks / custom_tasks / experiments / experiment_items / run_judgements）、治理与记忆（memories / memory_audit / run_approvals）、配额（project_quotas）。

几组关键字段，读代码时对照：

**runs**（一次执行的全部）：`id`、`task_id`、`status`、`provider`、`model`、`config`（JSONB，合并后的完整配置）、`meta`（任务描述）、`prompt`、`result`（JSONB：`final_answer`、`diff`、`tokens`、`cost_usd`、`plan`、`git`、`verification`）、`current_step`、`total_tokens`、`verification_passed`、`failure_reason`、`error`、`project_id`、`created_by`、`resume_count`、`cancel_requested_at`、`started_at`、`finished_at`、`heartbeat_at`。

**checkpoints**：`run_id`、`step_index`、`state`（JSONB：增量 `messages_delta` 或全量 `messages` + 运行态）、`created_at`。唯一约束 `(run_id, step_index)`。

**trace_events**：`run_id`、`seq`、`event_type`、`payload`（JSONB）、`created_at`。`seq` 由 Redis `INCRBY` 分配，同一 run 内唯一递增。

**memories**：`project_id`、`scope`、`kind`（success_pattern / failure_lesson）、`content`、`keywords`、`confidence`、`source_run_id`、`source_task_id`、`content_hash`（唯一）、`active`、`hit_count`、`expires_at`、`updated_at`。

**run_approvals**：`run_id`、`tool_call_id`、`tool_name`、`arguments`、`risk`、`preview`、`decision`、`comment`、`actor`、`actor_role`。

**project_quotas**：`project_id`（唯一）、`max_concurrent_runs`、`max_runs_per_hour`、`monthly_cost_usd`。

---

## 附录 C：断点操作对照（续跑 / 回放 / 审批恢复）

![guide-resume](../assets/guide-resume.svg)

> **图 21：三种「从中断处继续」** —— 01 检查点里存了什么；02 续跑 resume；03 回放 replay；04 审批恢复 approve；底部「怎么选」。

| | 续跑 `resume` | 回放 `replay` | 审批恢复 `approve` |
|---|---|---|---|
| 从哪继续 | 最新检查点 | 源 run 的录制数据 | 暂停时的 `pending_approval` |
| 模型怎么调 | 实时继续 | full：不调；tool_snapshot：实时 | **不重复调**（上一轮的 tool_calls 已给出） |
| 工具怎么执行 | 正常实时执行 | 用录制的快照 | 只执行被批准的那个调用 |
| 花不花钱 | 花（继续累加 token/成本） | full 不花 | 不额外花（除非后续轮次） |
| 常用场景 | `step_limit` / 超时 / 取消后接着跑 | 改引擎/上下文/提示词后回归 | 人点了批准/拒绝 |
| 接口 | `POST /runs/{id}/resume` | `POST /runs/{id}/replay` | `POST /runs/{id}/approve` |

---

## 附录 D：保留期与配额

**保留期**（`AGENTRUN_RETENTION_TRACE_DAYS` / `_RUN_DAYS` / `_MEMORY_DAYS`，0 表示不清理）：worker 周期性清理过期的 `trace_events`、超期的 `runs`（及其关联数据）、超过 N 天未命中的 `memories`（软停用）。清理是有上限的批量操作，不会一次性删爆。

**配额**（`quotas.py`）：

- 检查时机：创建 run（单条）、创建实验（按批内数量预检）；
- 三个维度：`max_concurrent_runs`（活跃 run 含 `queued/running/waiting_approval`）、`max_runs_per_hour`（最近 1 小时创建的 run 数）、`monthly_cost_usd`（本月 `result.cost_usd` 之和）；
- 覆盖：`project_quotas` 表按 `project_id` 覆盖服务端默认；`GET/PUT /projects/{id}/quota`；
- 超限返回 HTTP 429，detail 里说明是哪个维度、当前用量与上限。

---

## 附录 E：文档维护说明

- 本站由 `scripts/build_docs.py` 从 `docs/guide/GUIDE.md` 生成（Markdown 扩展：`tables` / `fenced_code` / `toc` / `sane_lists`）。**要改内容请改 `GUIDE.md`，不要直接编辑 `docs/guide/index.html`**；
- 图由 `scripts/render_diagrams.py`（14 张系统图）与 `scripts/render_guide_diagrams.py`（10 张指南图）生成，改实现后跑一遍两个脚本（会做文字溢出检查，有溢出会非零退出）；
- 首页 `docs/index.html` 由 `build_docs.py` 的 `CARDS` / `build_landing()` 生成；新增章节或改标题时，记得同步更新首页卡片里的锚点链接；
- GitHub Pages 配置：仓库 Settings → Pages → Source 选择 `main` / `/docs`；`docs/.nojekyll` 关闭 Jekyll（因为文件名里有 `_` 和下划线资源时 Jekyll 会忽略它们）；
- 重新发布：`git add docs && git commit && git push origin main`，等待 Pages 构建完成（约 1 分钟）即可在 `https://blankbrains.github.io/AgentRun/` 查看。
