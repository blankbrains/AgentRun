# AgentRun 项目指南

AgentRun 是一个长周期 Agent 的异步执行引擎，也是一套围绕 Agent 运行的治理平台。本文介绍 AgentRun 的定位、架构、核心机制、部署与运维，面向首次接触 Agent、此前未使用过 LangGraph 或类似框架的读者，具备 Python 和 HTTP 基础即可阅读。

建议先读第一至第五章，了解系统结构与一次任务的完整生命周期，其余章节按需查阅。每章开头说明本章主题，图注用于解释配图内容。

仓库地址：<https://github.com/blankbrains/AgentRun>。README 见[此文档](../README.md)，全部 24 张架构图的清单见[附录 A](#附录-a架构图索引)。

---

## 目录

- [一、问题与概念：长周期 Agent 的四个基本问题](#一问题与概念长周期-agent-的四个基本问题)
    - [1.1 一次 LLM 调用与一个 Agent 任务](#11-一次-llm-调用与一个-agent-任务)
    - [1.2 Harness：包在 Agent 核心循环外的治理层](#12-harness包在-agent-核心循环外的治理层)
    - [1.3 直接调用模型的五类问题](#13-直接调用模型的五类问题)
    - [1.4 组件分工：外包项目管理的类比](#14-组件分工外包项目管理的类比)
    - [1.5 AgentRun 的定位：从演示到可运行服务](#15-agentrun-的定位从演示到可运行服务)
- [二、前置知识：本文反复出现的名词](#二前置知识本文反复出现的名词)
- [三、项目定位与整体架构](#三项目定位与整体架构)
    - [3.1 AgentRun 的定位](#31-agentrun-的定位)
    - [3.2 一条请求的完整路径（同步 vs 异步）](#32-一条请求的完整路径同步-vs-异步)
    - [3.3 系统总览图导读](#33-系统总览图导读)
    - [3.4 代码目录地图](#34-代码目录地图)
    - [3.5 核心模块职责](#35-核心模块职责)
    - [3.6 数据与消息设计](#36-数据与消息设计)
- [四、技术栈与九容器部署](#四技术栈与九容器部署)
    - [4.1 技术选型一览](#41-技术选型一览)
    - [4.2 九个容器的职责](#42-九个容器的职责)
    - [4.3 端口与访问入口](#43-端口与访问入口)
    - [4.4 启动步骤（从零到第一个任务）](#44-启动步骤从零到第一个任务)
    - [4.5 接入真实模型：三个环境变量](#45-接入真实模型三个环境变量)
- [五、核心概念速查表](#五核心概念速查表)
    - [5.1 状态机：一个 run 能处于哪些状态](#51-状态机一个-run-能处于哪些状态)
    - [5.2 控制台上的任务视图](#52-控制台上的任务视图)
- [六、一次任务的完整生命周期](#六一次任务的完整生命周期)
    - [6.1 一次任务的八步旅程](#61-一次任务的八步旅程)
    - [6.2 第 01–02 步：提交与幂等（api/main.py: create_run）](#62-第-0102-步提交与幂等apimainpy-create_run)
    - [6.3 第 03–04 步：Kafka 派发与 Worker 认领（worker/runner.py: process_run）](#63-第-0304-步kafka-派发与-worker-认领workerrunnerpy-process_run)
    - [6.4 第 05 步：引擎的单步循环（engine/loop.py: _run_step）](#64-第-05-步引擎的单步循环enginelooppy-_run_step)
    - [6.5 第 06 步：工具在沙箱中的执行链路（engine/tools.py + mcp_server/sandbox.py）](#65-第-06-步工具在沙箱中的执行链路enginetoolspy-mcp_serversandboxpy)
    - [6.6 第 07 步：检查点与续跑](#66-第-07-步检查点与续跑)
    - [6.7 第 08 步：终态与收尾（worker/runner.py: _post_run）](#67-第-08-步终态与收尾workerrunnerpy-_post_run)
- [七、上下文工程与长期记忆](#七上下文工程与长期记忆)
    - [7.1 上下文压缩的动机](#71-上下文压缩的动机)
    - [7.2 五阶段压缩管线](#72-五阶段压缩管线)
    - [7.3 稳定前缀与 prompt cache](#73-稳定前缀与-prompt-cache)
    - [7.4 长期记忆：跨任务的经验沉淀](#74-长期记忆跨任务的经验沉淀)
    - [7.5 与记忆配套的两个机制](#75-与记忆配套的两个机制)
- [八、Harness 治理层：可插拔的策略壳](#八harness-治理层可插拔的策略壳)
    - [8.1 治理外置的设计取舍](#81-治理外置的设计取舍)
    - [8.2 Profile 字段速查](#82-profile-字段速查)
    - [8.3 Profile 作为策略上限：请求只能收紧](#83-profile-作为策略上限请求只能收紧)
    - [8.4 审批门控：运行暂停与恢复](#84-审批门控运行暂停与恢复)
    - [8.5 生命周期 Hook 与插件](#85-生命周期-hook-与插件)
    - [8.6 子 Agent：spawn_agent](#86-子-agentspawn_agent)
    - [8.7 Skills：渐进披露](#87-skills渐进披露)
    - [8.8 外部 MCP 工具联邦](#88-外部-mcp-工具联邦)
- [九、安全与治理：四道防线](#九安全与治理四道防线)
    - [9.1 治理的四个问题](#91-治理的四个问题)
    - [9.2 第一道防线：身份与角色（auth.py）](#92-第一道防线身份与角色authpy)
    - [9.3 第二道防线：工具面与权限规则](#93-第二道防线工具面与权限规则)
    - [9.4 第三道防线：沙箱隔离（mcp_server/sandbox.py）](#94-第三道防线沙箱隔离mcp_serversandboxpy)
    - [9.5 第四道防线：验证完整性](#95-第四道防线验证完整性)
    - [9.6 其它治理点](#96-其它治理点)
- [十、任务接入与评测闭环](#十任务接入与评测闭环)
    - [10.1 任务来源：benchmark 与自定义任务](#101-任务来源benchmark-与自定义任务)
    - [10.2 两条评估轨道：L1 确定性 + L2 主观](#102-两条评估轨道l1-确定性-l2-主观)
    - [10.3 对照实验](#103-对照实验)
    - [10.4 适配其他业务场景](#104-适配其他业务场景)
- [十一、观测、事件与回放](#十一观测事件与回放)
    - [11.1 事件的分发与落库](#111-事件的分发与落库)
    - [11.2 事件类型清单](#112-事件类型清单)
    - [11.3 流式输出（llm.delta）](#113-流式输出llmdelta)
    - [11.4 回放（POST /runs/{id}/replay）](#114-回放post-runsidreplay)
- [十二、模型接入（Provider 适配）](#十二模型接入provider-适配)
    - [12.1 统一内部协议](#121-统一内部协议)
    - [12.2 内置 Profile 与配置](#122-内置-profile-与配置)
    - [12.3 OpenAI 兼容适配器的细节（providers/openai_compat.py）](#123-openai-兼容适配器的细节providersopenai_compatpy)
    - [12.4 Anthropic 原生适配器（providers/anthropic.py）](#124-anthropic-原生适配器providersanthropicpy)
    - [12.5 健康探测与熔断](#125-健康探测与熔断)
- [十三、配置体系与 API 一览](#十三配置体系与-api-一览)
    - [13.1 四层优先级](#131-四层优先级)
    - [13.2 默认运行配置](#132-默认运行配置)
    - [13.3 关键环境变量](#133-关键环境变量)
    - [13.4 API 一览（前缀 /api/v1）](#134-api-一览前缀-apiv1)
- [十四、故障排查与上线检查清单](#十四故障排查与上线检查清单)
    - [14.1 失败原因对照表（failure_reason）](#141-失败原因对照表failure_reason)
    - [14.2 排障的三个入口](#142-排障的三个入口)
    - [14.3 常见现场与处理](#143-常见现场与处理)
    - [14.4 上线前检查清单](#144-上线前检查清单)
- [十五、测试体系与扩展开发](#十五测试体系与扩展开发)
    - [15.1 五层测试的职责](#151-五层测试的职责)
    - [15.2 本地开发环境](#152-本地开发环境)
    - [15.3 三种扩展方式](#153-三种扩展方式)
    - [15.4 改动范围与对应测试](#154-改动范围与对应测试)
    - [15.5 单元测试覆盖了什么](#155-单元测试覆盖了什么)
    - [15.6 已实测的关键安全与治理特性](#156-已实测的关键安全与治理特性)
- [十六、代码阅读顺序与常见疑问](#十六代码阅读顺序与常见疑问)
    - [16.1 推荐阅读顺序](#161-推荐阅读顺序)
    - [16.2 常见问题](#162-常见问题)
- [十七、技术选型：候选方案、取舍与面试表达](#十七技术选型候选方案取舍与面试表达)
    - [17.1 整体架构：自研引擎，而不是 LangGraph 或 Temporal](#171-整体架构自研引擎而不是-langgraph-或-temporal)
    - [17.2 基础设施：Kafka + Redis + PostgreSQL 为什么都要有](#172-基础设施kafka-redis-postgresql-为什么都要有)
    - [17.3 检查点：增量消息 + 结构化运行态](#173-检查点增量消息-结构化运行态)
    - [17.4 工具层：MCP + ToolProxy，以及为什么不用 RAG 选工具](#174-工具层mcp-toolproxy以及为什么不用-rag-选工具)
    - [17.5 沙箱：为什么是 Docker，以及安全边界](#175-沙箱为什么是-docker以及安全边界)
    - [17.6 上下文：自研分层压缩，token 为什么用估算](#176-上下文自研分层压缩token-为什么用估算)
    - [17.7 长期记忆：为什么先不上向量数据库](#177-长期记忆为什么先不上向量数据库)
    - [17.8 模型接入：薄适配层，不直接套 LiteLLM](#178-模型接入薄适配层不直接套-litellm)
    - [17.9 Harness 治理：Profile、Policy 链与 Hook](#179-harness-治理profilepolicy-链与-hook)
    - [17.10 观测：SSE 直播与 Kafka 账本为什么分开](#1710-观测sse-直播与-kafka-账本为什么分开)
    - [17.11 评测：自建 benchmark、难度分层与一次负结果](#1711-评测自建-benchmark难度分层与一次负结果)
    - [17.12 前端与数据层：够用即可](#1712-前端与数据层够用即可)
    - [17.13 面试速答卡](#1713-面试速答卡)
- [十八、学习心得](#十八学习心得)
    - [18.1 先证明评测有效，再谈优化](#181-先证明评测有效再谈优化)
    - [18.2 功能更多不等于效果更好](#182-功能更多不等于效果更好)
    - [18.3 真正难的是状态机的边角语义](#183-真正难的是状态机的边角语义)
    - [18.4 安全要默认拒绝，规则本身也要能被测试](#184-安全要默认拒绝规则本身也要能被测试)
    - [18.5 把模型当成会失败的外部依赖](#185-把模型当成会失败的外部依赖)
    - [18.6 能观测到，才谈得上定位](#186-能观测到才谈得上定位)
    - [18.7 测试分层，mock 不是走过场](#187-测试分层mock-不是走过场)
    - [18.8 工程上要克制](#188-工程上要克制)
    - [18.9 如果重做，会提前做的几件事](#189-如果重做会提前做的几件事)
- [十九、已知限制与路线图](#十九已知限制与路线图)
- [二十、术语表](#二十术语表)
- [附录 A：架构图索引](#附录-a架构图索引)
    - [A.1 系统分主题图（14 张）](#a1-系统分主题图14-张)
    - [A.2 指南图（10 张）](#a2-指南图10-张)
- [附录 B：数据模型与关键表](#附录-b数据模型与关键表)
- [附录 C：断点操作对照（续跑 / 回放 / 审批恢复）](#附录-c断点操作对照续跑-回放-审批恢复)
- [附录 D：保留期与配额](#附录-d保留期与配额)
- [附录 E：文档维护说明](#附录-e文档维护说明)
> 页面左侧的侧边栏是同一份目录，阅读时会自动高亮当前所在章节。

---

## 一、问题与概念：长周期 Agent 的四个基本问题

本章说明贯穿全书的四个基本概念及其关系，并由此引出 AgentRun 要解决的问题。后续章节均以本章的定义为前提。

### 1.1 一次 LLM 调用与一个 Agent 任务

一次 LLM 调用是请求-响应式的：客户端发送消息，模型返回文本，请求即结束。模型本身不保存状态，无法读取本地文件，也不能执行命令。

以修复仓库中的一处缺陷为例，单次调用不足以完成任务。模型需要先了解仓库结构，读取相关代码，再提出修改；而写文件、执行命令需要由运行时完成；修改后还要运行测试，测试失败则把报错反馈给模型继续修改。这一过程可能重复多轮，耗时从数分钟到数十分钟不等。

「模型决定下一步动作，运行时执行并把结果交回模型」的循环称为 Agent。把多轮循环组织起来、允许中途失败、暂停或由人审批的任务，称为长周期任务（long-horizon task）。

![guide-concepts](../assets/guide-concepts.svg)

> 图 1：四个核心概念。左上对比「一次 LLM 调用」与「一个 Agent 任务」；左下给出 LLM、Agent、Harness、长周期任务的定义；右上是直接调用模型的五类常见问题；右下是 AgentRun 的六层结构。

### 1.2 Harness：包在 Agent 核心循环外的治理层

Harness 原意是马具，在 AI 工程中指包在 Agent 核心循环之外的一整套配套设施：约束、预算、沙箱、记忆、上下文压缩、检查点、审批与观测。

模型负责推理，输出「调用 read_file 读取 app/service.py」这样的意图；Harness 负责判断该调用能否执行、实际执行、把结果返回给模型，并在任务结束后保存可复用的经验。

AgentRun 既不是模型，也不是另一个 LangChain，而是 Agent 的运行底座：给定一个任务，让模型在可控、可恢复、可观测的条件下完成它。

### 1.3 直接调用模型的五类问题

用一个 while 循环反复调用模型与工具时，通常会出现以下几类问题，AgentRun 的大部分设计正是针对这些问题。

| 问题 | 具体表现 | AgentRun 的处理方式 | 详见 |
|---|---|---|---|
| 死循环 | 模型反复调用同一个工具，token 和费用持续上涨 | 循环守卫拦截连续重复调用，同时受步数、token 和成本预算约束 | [第七章](#七上下文工程与长期记忆)、[第八章](#八harness-治理层可插拔的策略壳) |
| 越权操作 | 模型执行 `rm -rf`，或者修改测试文件让验证通过 | 权限规则、受保护路径、危险命令升级审批、Docker 沙箱 | [第九章](#九安全与治理四道防线) |
| 上下文溢出 | 几十轮工具输出之后窗口被占满，模型开始出错 | 五阶段的上下文压缩，配合稳定前缀 | [第七章](#七上下文工程与长期记忆) |
| 中途中断 | 进程重启、超时或断网之后，已完成的进度全部丢失 | 每步保存检查点，支持续跑和取消 | [第六章](#六一次任务的完整生命周期) |
| 无法复盘 | 出现问题后执行过程不可追溯，难以定位原因 | 全量轨迹事件、工具快照、确定性回放 | [第十一章](#十一观测事件与回放) |

### 1.4 组件分工：外包项目管理的类比

可以借助外包项目管理来理解各组件的分工：

- 需求方提出任务、查看进度，并在关键节点确认。
- FastAPI 相当于前台，接收需求并登记，给出受理编号（run_id）。
- Kafka 相当于待办池，所有需求先排队，前台繁忙时也不会丢单。
- Worker 相当于项目经理，从待办池领取任务、安排执行、跟踪进度并记录结果。
- AgentEngine 是执行者，逐轮查看资料、动手修改、检查结果并记录过程。
- Harness 是公司的规章制度与质检环节，规定能做什么、不能做什么、成本上限以及异常处理方式。
- Docker 沙箱是有监控的隔离工位，只能在指定目录操作，资源有限，任务结束后清理。
- PostgreSQL、Redis、Kafka 分别承担档案室、白板和消息通道的角色。

### 1.5 AgentRun 的定位：从演示到可运行服务

在本地运行一个 Agent 演示并不困难，但将其作为服务端任务稳定运行数分钟、数十步、上百次工具调用，需要解决另一类问题。实际业务中常见的四类问题如下。

| 问题 | 朴素实现的后果 | AgentRun 的做法 |
|---|---|---|
| 长耗时请求超时，中断后丢进度 | HTTP 超时、任务重提、状态丢失 | 接入与执行解耦，Kafka 加 Worker 池；运行态和检查点持久化；支持取消与续跑 |
| 多轮工具调用导致上下文溢出 | 报错，或粗暴截断后丢失关键状态 | 五阶段上下文预算压缩；完整轮次回收；关键运行态单独恢复并注入 |
| 模型直接改代码、执行命令 | 误删文件、命令注入、资源耗尽 | 工具代理层校验加 Docker 沙箱（禁网、只读根、资源限额、超时终止），以及自动测试验证 |
| 调优依赖感觉，改动无法量化回归 | 换模型或改 prompt 之后不知道效果变好还是变差 | 轨迹录制、确定性回放、双层评估、A/B 对照实验 |

AgentRun 沿用「极简核心循环加扩展解耦」的思路，并补充了生产环境需要的四项能力：并发与持久化、上下文硬约束、沙箱隔离与验证、可回放评估。

---

## 二、前置知识：本文反复出现的名词

下表列出后文反复出现的名词、简要解释及其在 AgentRun 中的对应物，已熟悉这些概念的读者可以跳过。

| 名词 | 解释 | 在 AgentRun 里的对应 |
|---|---|---|
| HTTP / REST | 客户端与服务器之间请求-响应的通信方式 | 所有接口都是 `GET/POST /api/v1/...` |
| SSE | 服务器通过一条长 HTTP 响应持续向客户端推送消息，比 WebSocket 简单 | 前端实时时间线使用 SSE |
| Kafka | 消息队列，生产者写入日志，消费者按自己的进度读取，两边解耦 | `agentrun.runs` 派发任务，`agentrun.trace` 传递事件 |
| Redis | 内存数据库，读写快，支持过期时间、原子自增和发布订阅 | 锁、限流滑窗、幂等键、取消标记、事件推送 |
| PostgreSQL | 关系数据库，支持事务和 JSON 字段 | 任务、检查点、轨迹、记忆、审批等全部状态 |
| Docker 容器 | 把程序和运行环境打包在一起的隔离进程 | 每个任务分配一个沙箱容器，用完即删 |
| JSON Schema | 用 JSON 描述工具需要哪些参数 | 每个工具定义里的 `parameters` |
| Bearer / Header | 通过请求头传递凭证或身份 | `X-API-Key`、`X-AgentRun-Roles`、`X-AgentRun-Actor` |
| 渐进披露 | 先给目录，需要时再展开细节 | Skills 只把索引放进 system prompt，正文按需加载 |
| 熔断 | 连续失败后暂停调用一段时间，避免整体被拖垮 | 工具连续失败、Provider 连续失败都会触发熔断 |
| 滑动窗口限流 | 在时间窗口内统计请求次数或 token 数，超出就拒绝 | Redis 加 Lua 实现的 RPM 和 TPM 限流 |
| 幂等 | 同一个请求重复发送多次，效果与发送一次相同 | `Idempotency-Key`，重复提交返回同一个 run |

阅读与操作只需要 `curl`、`docker logs` 和少量 Python 基础，不需要了解前端，也不需要掌握 Kafka 的内部原理。

---

## 三、项目定位与整体架构

本章说明 AgentRun 提供的核心能力与边界、一条请求在系统中的流动路径，以及代码的分层结构。

### 3.1 AgentRun 的定位

AgentRun 是一个长周期 Agent 异步执行引擎与 Harness 治理平台，主要提供五类能力。

1. 异步执行。任务提交后立即返回，后台 Worker 负责运行，不阻塞调用方。
2. 可恢复执行。每一步保存检查点，失败、取消或审批暂停之后都能从断点继续。
3. 治理。包括工具白名单、权限规则、人工审批、预算控制、循环守卫、沙箱隔离和审计脱敏。
4. 经验沉淀。包括长期记忆、任务计划和进度契约，使后续任务复用已有经验。
5. 评测。自带 50 道基准题、隐藏单测验证、LLM Judge、对照实验和确定性回放。

系统边界也需要明确，避免误解：

- 它不是聊天机器人界面。虽然附带一个观测控制台，但主要入口是 API。
- 它不训练也不内置模型，通过 Provider 适配器调用外部模型，支持 OpenAI 兼容接口和 Anthropic 原生接口。
- 它目前是单机 Docker Compose 部署，定位是内部平台或小规模业务，不是 Kubernetes 级别的多租户 SaaS。

### 3.2 一条请求的完整路径（同步 vs 异步）

```
客户端 --POST /runs--> FastAPI --写库--> PostgreSQL
                         |-- 发 Kafka agentrun.runs --> Worker（后台）
客户端 <--201 run_id-- FastAPI
Worker --跑引擎--> 调工具（MCP）--> 沙箱容器
Worker --发事件--> Redis Pub/Sub --> SSE --> 浏览器
Worker --发事件--> Kafka agentrun.trace --> trace-consumer --> PostgreSQL
```

请求路径有三个要点。第一，提交是异步的：`POST /runs` 只负责接收并登记请求，不等模型执行完成就返回 201。第二，查询有两种方式：轮询 `GET /runs/{id}`，或订阅 SSE 接口 `/runs/{id}/stream`。第三，事件走两条通道：Redis 向浏览器即时推送，快到可能丢失；Kafka 负责落库，稍慢但最终一致。

### 3.3 系统总览图导读

![architecture](../assets/architecture.svg)

> 图 2：AgentRun 架构总览。自上而下依次是 01 客户端、02 FastAPI 接入（REST 与 SSE）、03 Kafka 总线、04 Worker 执行层（左列为 Worker 生命周期，中列为 AgentEngine 六步循环，右列为 Harness 治理层），底部是 05 存储、06 模型与工具、07 轨迹与评测。灰色虚线表示间接调用或异步链路。

图中真正同步的只有 02 内部从收到请求到返回的链路。04 中间的「精简内核」与右侧「Harness 治理层」之间的双向箭头表示内核每执行一步都要向治理层确认该操作是否允许。底部三列是各层共用的基础设施。

### 3.4 代码目录地图

```
AgentRun/
├── backend/agentrun/           ← 后端全部 Python 代码
│   ├── api/main.py             ← FastAPI 路由、SSE、启动与关闭
│   ├── worker/runner.py        ← Kafka 消费、加锁、对账、续跑、收尾
│   ├── engine/                 ← 执行内核：loop.py 主循环、tools.py 工具代理、events.py 事件、limiter.py 限流、checkpoint.py 检查点
│   ├── harness/                ← 治理层：Profile、策略、审批门控、Hook、插件、子 Agent、Skills
│   ├── context/                ← 上下文压缩：manager.py 五阶段、compactor.py 模型摘要
│   ├── providers/              ← 模型适配：openai_compat.py、anthropic.py、mock.py、chain.py、health.py
│   ├── mcp_server/             ← MCP 工具服务与 Docker 沙箱管理（sandbox.py）
│   ├── eval/                   ← LLM Judge、实验报告
│   ├── trace_consumer/         ← 独立进程：Kafka trace 批量落库
│   ├── memory.py / quotas.py / tasks.py / retention.py / progress.py / git_ops.py / telemetry.py / auth.py
│   └── models.py / config.py / runtime_config.py / db.py / serializers.py / tool_registry.py / workspace_diff.py
├── frontend/                   ← React 18 + Vite + TS 观测控制台
├── config/providers.yaml       ← 模型 Provider 清单
├── config/harness.yaml         ← 声明式 Harness Profile
├── benchmarks/tasks/           ← 50 道基准题（每题 meta.json + repo/ + tests/）
├── docker-compose.yml          ← 服务编排
├── docs/                       ← 文档站与 24 张图
└── scripts/                    ← e2e 脚本、绘图脚本、文档构建脚本
```

建议的阅读顺序是：先阅读 `config.py`、`runtime_config.py`、`models.py`，再阅读 `api/main.py` 的 `create_run` 和 `worker/runner.py` 的 `process_run`，然后是 `engine/loop.py` 的 `_run_step`，最后阅读 `harness/runtime.py`、`engine/tools.py` 和 `mcp_server/sandbox.py`。更细的说明见[第十六章](#十六代码阅读顺序与常见疑问)。

### 3.5 核心模块职责

| 模块 | 职责 |
|---|---|
| `api/main.py` | FastAPI 路由：任务创建、查询、取消、续跑、审批、回放、Judge，以及 SSE、实验、Benchmark、记忆、配额、指标 |
| `worker/runner.py` | Kafka 消费池、租约锁、心跳、对账、续跑与回放编排、Judge 触发、记忆沉淀、周期事件 flush |
| `engine/loop.py` | 可恢复的 Agent 主循环：上下文构建、限流、LLM 重试、工具调度、审批门控、循环守卫、验证闭环、熔断、检查点 |
| `engine/state.py`、`engine/errors.py` | RunState（消息、运行态、计划、工具日志、检查点序列化），失败分类与熔断器 |
| `engine/checkpoint.py` | 检查点增量编码（`messages_delta` 加 `_messages_ref`），以及沿链回放解码 |
| `engine/tools.py` | ToolProxy：参数校验、路径与命令边界、超时钳制、快照录制与回放、外部 MCP 路由 |
| `engine/limiter.py` | Redis 加 Lua 的单脚本滑动窗口，同时统计 RPM 和 TPM |
| `engine/events.py` | Redis Pub/Sub 推送 SSE，Kafka trace 批量发布，按 run 分段分配 seq 并负责 flush 和脱敏 |
| `engine/replay.py` | 回放用的 Provider，按录制内容返回 LLM 响应 |
| `engine/lock.py` | Redis 租约锁，执行期续期，防止多个 Worker 重复执行同一任务 |
| `context/manager.py`、`context/compactor.py` | 规范消息与五阶段预算压缩，可选的模型摘要折叠 |
| `harness/runtime.py` | 加载 Profile（按 mtime 热更新）、合并请求覆盖、装配策略、Hook、插件和外部工具 |
| `harness/policies.py` | `ApprovalPolicy`、`LoopGuardPolicy`、`WhitelistPolicy`、`ParallelismPolicy`、`PermissionPolicy`（allow/ask/deny 加 protected_paths） |
| `harness/gates.py` | `ApprovalGate` 负责审批门控、风险预览和裁决解析，`VerificationGate` 负责验证结果整形与反馈，`build_memory_block` 负责合并记忆块 |
| `harness/risk.py` | 审批风险分级与预览，轨迹脱敏（`redact_secrets` 与 `redact_payload`） |
| `harness/hooks.py`、`harness/plugins.py` | 生命周期 Hook 总线（决策 Hook、优先级、5 秒超时、错误隔离），以及 `module:register` 插件加载和白名单 |
| `harness/subagent.py`、`harness/skills.py`、`harness/plan.py`、`harness/memory_tool.py` | 子 Agent、Skills 渐进披露、内置 `update_plan`、内置 `memory` 工具 |
| `providers/` | 统一内部协议，具体实现包括 `openai_compat.py`、`anthropic.py`、`mock.py`、`chain.py`（降级链）、`health.py`（熔断）、`registry.py` |
| `mcp_server/` | FastMCP 工具服务与 Docker 沙箱管理，包括容器参数、验证、容器数量上限、非 root 运行、TTL 回收 |
| `memory.py` | 长期记忆的 BM25 检索、TTL、合并、审计、注入与沉淀 |
| `quotas.py` | 项目级配额（并发数、每小时次数、月成本）检查与用量统计 |
| `retention.py` | 保留期清理：按天数删除过期 run、trace，停用过期记忆，每批限量 |
| `tasks.py` | 自定义任务的工作区物化（empty、files、local_dir、git）与元数据解析 |
| `progress.py`、`git_ops.py`、`telemetry.py`、`auth.py` | 进度契约与 clean-state 检查；git baseline 与提交；OpenTelemetry 追踪（不可用时降级为空操作）；角色体系 |
| `trace_consumer/runner.py` | 独立消费组，批量幂等写入 `trace_events` 和 `token_ledger`，失败批次进入 DLQ |
| `eval/` | LLM Judge、实验报告与对比 |
| `benchmarks.py`、`workspace_diff.py` | 基准任务加载与校验，工作区 diff 计算 |
| `models.py`、`db.py`、`serializers.py` | SQLAlchemy 异步模型与建表（使用 advisory lock 防止并发竞态），以及序列化 |
| `config.py`、`runtime_config.py`、`prompts.py`、`mcp_client.py` | 设置项、运行配置默认值与 clamp、提示词与项目指令加载、MCP 客户端池 |
| `frontend/` | React 18、Vite、TypeScript 观测控制台 |

### 3.6 数据与消息设计

PostgreSQL 共有 14 张表：`runs`、`checkpoints`、`tool_snapshots`、`trace_events`、`token_ledger`、`benchmark_tasks`、`custom_tasks`、`experiments`、`experiment_items`、`run_judgements`、`memories`、`memory_audit`、`run_approvals`、`project_quotas`。字段说明见[附录 B](#附录-b数据模型与关键表)。

Kafka 有四个 topic：`agentrun.runs` 用于任务派发和重派，`agentrun.runs.dlq` 和 `agentrun.trace.dlq` 是两个死信队列，`agentrun.trace` 承载轨迹事件与 token 账本。

Redis 里的 key 分为几类：幂等键（`agentrun:idem:create:<key>` 和 `agentrun:idem:body:<key>`）、任务租约锁（`agentrun:lock:run:<id>`）、取消标记、事件序号（`agentrun:run:<id>:seq`）、限流滑窗（Lua 原子脚本）和 SSE 发布订阅频道（`agentrun:events:<id>`）。

---

## 四、技术栈与九容器部署

部署由九个容器组成，职责各不相同。本节先说明各容器的职责、端口与数据目录的连接方式，再给出启动步骤。

### 4.1 技术选型一览

| 层 | 选型 | 选择理由 |
|---|---|---|
| 接入 | FastAPI + Pydantic v2 | 异步、自动生成 OpenAPI 文档、类型校验完整 |
| 数据库 | PostgreSQL 16 + SQLAlchemy 2 async | 需要 JSONB 存消息和状态，事务和并发表现稳定 |
| 缓存与协调 | Redis 7 | 锁、限流、幂等、发布订阅都依赖它 |
| 消息队列 | Kafka 3.9，KRaft 单节点，无需 ZooKeeper | 把任务派发和轨迹落库解耦，便于重放和处理死信 |
| 模型调用 | httpx 手写 OpenAI 兼容适配器和 Anthropic 适配器 | 不引入 SDK 依赖，字段完全可控，便于实现流式和重试 |
| 工具执行 | FastMCP（streamable HTTP）加 Docker SDK | 工具可以独立部署，也便于接入外部 MCP 服务 |
| 前端 | React 18 + Vite + TypeScript | 体积小，构建产物交给 Nginx 托管 |
| 迁移 | Alembic | 表结构演进时可以保留已有数据 |

每一层的候选方案、取舍理由和面试表达见[第十七章](#十七技术选型候选方案取舍与面试表达)。

### 4.2 九个容器的职责

![guide-deploy](../assets/guide-deploy.svg)

> 图 3：部署地图。01 外部入口，包括浏览器 8080、Swagger 8000/docs 和 curl；02 四个应用容器，即 api、worker、trace-consumer、mcp-server；03 中间件，即 PostgreSQL、Redis、Kafka；04 每个任务一个的沙箱容器，包括工作区挂载、执行限制和验证沙箱。

| 容器 | 镜像 | 启动命令 | 职责 | 对外端口 |
|---|---|---|---|---|
| `postgres` | postgres:16-alpine | 官方入口 | 14 张表：任务、检查点、轨迹、记忆、审批、实验等 | 内部 5432 |
| `redis` | redis:7-alpine | 官方入口 | 锁、幂等、限流、取消标记、SSE 频道、事件 seq | 内部 6379 |
| `kafka` | apache/kafka:3.9.0 | KRaft 单节点 | `agentrun.runs`、`agentrun.trace` 及两个 DLQ | 内部 9092 |
| `api` | 后端镜像 | `uvicorn agentrun.api.main:app` | 路由、SSE、审批、实验、记忆、指标 | 宿主 8000 |
| `worker` | 后端镜像 | `python -m agentrun.worker.runner` | 消费任务、执行引擎、对账、收尾 | 无 |
| `trace-consumer` | 后端镜像 | `python -m agentrun.trace_consumer.runner` | 批量把事件写入 PostgreSQL | 无 |
| `mcp-server` | 后端镜像 | `python -m agentrun.mcp_server.server` | 暴露四个编码工具和验证工具，管理沙箱容器 | 内部 8765 |
| `web` | 前端镜像 | Nginx | 托管控制台静态文件，反向代理 `/api/`，SSE 不缓冲 | 宿主 8080 |
| `sandbox` | agentrun-sandbox:latest | 不常驻，按需创建 | 实际执行检索、读写和命令的隔离容器 | 无 |

数据路径有一项约束需要说明：mcp-server 通过挂载的 `/var/run/docker.sock` 创建兄弟容器，它传给 Docker API 的挂载路径由宿主机 Docker 解析，因此必须是宿主机上真实存在的路径。AgentRun 约定使用 `/opt/agentrun/data`，容器内外保持同一路径，这样 mcp-server 容器内指定 `/opt/agentrun/data/runs/<id>/workspace` 时，宿主机能够找到同一目录。

### 4.3 端口与访问入口

| 入口 | 地址 | 说明 |
|---|---|---|
| 控制台 | `http://<服务器>:8080` | 侧边栏可填写 API Token 和角色，服务端开启校验时需要 |
| Swagger | `http://<服务器>:8000/docs` | 可在浏览器中直接调试接口 |
| 健康检查 | `http://<服务器>:8000/api/v1/health` | 返回 db、redis、kafka、mcp 的状态 |
| 指标 | `http://<服务器>:8000/api/v1/metrics` | Prometheus 文本格式 |

### 4.4 启动步骤（从零到第一个任务）

前提是一台 Linux 服务器，已安装 Docker 与 docker compose 插件，配置不低于 4 核 8GB。

```bash
# 1. 建数据目录（容器内外同路径）
sudo mkdir -p /opt/agentrun/data
sudo chown -R $USER:$USER /opt/agentrun

# 2. 准备环境变量（不填 Key 时默认使用 mock，可离线跑通全链路）
cp .env.example .env

# 3. 构建镜像：先构建沙箱（内含 pytest），再构建后端和前端
docker compose --profile build-only build sandbox
docker compose build

# 4. 启动全部服务
docker compose up -d
docker compose ps

# 5. 验证
curl http://127.0.0.1:8000/api/v1/health
```

首次启动会完成两件事：自动建表或执行迁移（优先使用 Alembic，失败时回退到 `create_all`），以及从 `benchmarks/tasks/*/meta.json` 导入 50 道基准题。

提交第一个任务：

```bash
curl -X POST http://127.0.0.1:8000/api/v1/runs \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: demo-001" \
  -d '{"task_id":"py-fix-001","provider":"mock"}'
```

返回的 JSON 中包含 `id`，即 run_id。打开控制台的 `/runs/<run_id>` 页面可以查看实时时间线。`provider` 为 `mock` 时不需要 API Key，Mock 模型按题目预置的 `mock_plan` 逐步执行，适合首次验证全链路。

### 4.5 接入真实模型：三个环境变量

`config/providers.yaml` 内置 `mock`、`deepseek`、`glm`、`custom`、`claude` 五个 Profile。以自定义的 OpenAI 兼容端点（如 vLLM、Ollama、模型网关或 Qwen）为例：

```bash
# .env
CUSTOM_LLM_BASE_URL=http://<模型网关>/v1
CUSTOM_LLM_API_KEY=sk-xxxx
CUSTOM_LLM_MODEL=qwen4-35b-a3b

# 如果希望默认使用它而不是 mock
AGENTRUN_DEFAULT_PROVIDER=custom
AGENTRUN_JUDGE_PROVIDER=custom
```

修改 `.env` 后执行 `docker compose up -d api worker`，使容器重新读取环境变量。`custom` Profile 的 `requires_api_key` 为 false，填写 Key 后请求会带上 `Authorization: Bearer`。也可以在单次请求中指定：`{"task_id":"py-fix-001","provider":"custom"}`。

模型网关只支持 OpenAI 风格的 `/chat/completions` 时，使用 `custom` 即可；需要 Anthropic 原生 Messages API 和 extended thinking 时使用 `claude` Profile，细节见[第十二章](#十二模型接入provider-适配)。

---

## 五、核心概念速查表

下表列出后文反复出现的 20 个词，阅读时遇到不熟悉的术语可回到此处对照。

| 词 | 英文或代码名 | 含义 |
|---|---|---|
| 任务定义 | benchmark task / custom task | 任务内容：Issue 描述、仓库快照、隐藏测试 |
| 一次执行 | run | 某个任务的一次具体执行，有独立的 id、状态、配置和结果 |
| 运行状态 | status | `queued`、`running`、`waiting_approval`、`succeeded`、`failed`、`cancelled` |
| 轨迹 | trace event | 执行过程中发生的事件，例如 `llm.response`、`tool.call` |
| 检查点 | checkpoint | 每一步结束时的快照，可用于续跑 |
| 工具快照 | tool snapshot | 某次工具调用的输入输出，回放时直接复用 |
| 失败原因 | failure_reason | 17 个取值，例如 `step_limit`、`test_failed`、`budget_exceeded` |
| Profile | harness profile | 服务端声明的一组治理策略，包括工具、审批、记忆等 |
| 策略 | policy | 白名单、权限、循环守卫、并发、审批等组件 |
| 门控 | gate | 需要暂停并等待外部决定的环节，例如审批和验证 |
| Hook | lifecycle hook | 生命周期回调，例如 `run.start`、`tool.pre`、`tool.post`、`stop_check` |
| 插件 | plugin | 通过 `module:register` 注册到 Hook 的外部代码 |
| 长期记忆 | memory | 跨任务沉淀的经验，包括成功做法和失败教训 |
| 计划 | plan | `update_plan` 工具维护的待办清单，存在运行态和检查点里 |
| 子 Agent | spawn_agent | 主 Agent 委派的只读子循环，只回传摘要 |
| Skills | progressive disclosure | 工作区里的领域说明包，按需加载 |
| 回放 | replay | 用录制的 LLM 响应和工具结果重跑，不产生模型费用 |
| 对照实验 | experiment | 一批任务在统一配置下运行，比较通过率、token 和耗时 |
| Judge | LLM Judge | 独立模型对结果打 0 到 5 分 |
| 配额 | quota | 项目级并发数、每小时次数和月成本上限 |

### 5.1 状态机：一个 run 能处于哪些状态

![approval](../assets/approval.svg)

> 图 4：Run 状态机与审批。左半部分是状态流转，从 `queued` 到 `running`，命中审批时进入 `waiting_approval`，最终落到 `succeeded`、`failed`、`cancelled`；右上是风险分级与预览的说明；下方是审批记录和事件载荷。

状态机有三个要点。终态只有 `succeeded`、`failed`、`cancelled` 三个。`waiting_approval` 是暂停状态而非终态：批准后重新入队继续执行，拒绝则把拒绝原因回灌给模型。任何异常最终落到 `failed`，具体原因见 `failure_reason`，对照表在[第十四章](#十四故障排查与上线检查清单)。

### 5.2 控制台上的任务视图

控制台的「任务总览」页由四部分组成：顶部统计卡片显示任务总数、执行中数量、单测通过率、平均 token 和平均耗时；下方为状态筛选（全部、执行中、等待审批、排队中、成功、失败、已取消）；主体是任务列表，显示任务、状态、步数、token、耗时和提交人；右上角为「新建任务」按钮。

任务详情页左侧是 SSE 实时滚动的时间线，右侧是检查点、Token 账本、验证证据、Diff、审批记录、成本等卡片。

「审批中心」页把所有处于 `waiting_approval` 的 run 汇总为一张收件箱，列出被门控的调用、风险等级、预览内容和已决或未决状态。

其余页面包括：Benchmark 任务集（题目列表与详情）、对照实验与评估（实验列表、实验详情与 A/B 对比）、长期记忆与经验（记忆列表、审计与停用）、模型 Provider 适配（Provider 状态与健康探测）。

---

## 六、一次任务的完整生命周期

本节以真实任务 `py-fix-001`（修复一处边界判断缺陷）为例，从提交到结束逐步展开，每一步都对应代码位置、数据库变化和界面上的可见现象。

### 6.1 一次任务的八步旅程

![guide-journey](../assets/guide-journey.svg)

> 图 5：一次任务从提交到结束的 8 个步骤。01 提交、02 落库与幂等、03 派发 Kafka、04 Worker 认领、05 引擎循环、06 工具在沙箱执行、07 每步检查点、08 终态与收尾。每步右侧为控制台上的可见现象。下半张图将第 05 步细分为 8 个子环节。

以下逐步展开，每一步给出文件名和函数名，便于对照源码阅读。

### 6.2 第 01–02 步：提交与幂等（`api/main.py: create_run`）

用户点击「新建任务」时，控制台发出以下请求：

```http
POST /api/v1/runs
Content-Type: application/json
Idempotency-Key: demo-001

{"task_id": "py-fix-001", "provider": "custom"}
```

API 依次执行以下步骤。

1. 鉴权与角色。如果服务端开启了 `AGENTRUN_AUTH_REQUIRE_ROLES=true`，会检查 `X-AgentRun-Roles` 里是否包含 `requester`。
2. 解析任务。`task_id` 先在 `benchmark_tasks` 中查找，未找到再查 `custom_tasks`，均未找到则返回 404。也可以在请求体中直接内联 `task` 字段即时注册。
3. 合并配置。`normalize_run_config` 把请求里的 `config` 深合并到默认配置上，再做范围钳制，例如 `max_steps` 最大为 60。
4. 幂等处理。请求带有 `Idempotency-Key` 时，用 Redis 的 `SET NX` 占位，值为预分配的 run_id。键已存在时，同一请求体重复提交会返回之前的 run，状态码 200，响应头带 `Idempotent-Replayed: true`；同一键但请求体不同返回 409，属于客户端错误。
5. 项目配额。按 `project_id` 检查并发数、每小时次数和月成本，超出返回 429。
6. 写入数据库。往 `runs` 表插入一行，`status` 为 `queued`，同时保存完整的 `config` 快照、任务描述 `meta`、`project_id` 和 `created_by`。
7. 派发。把 run_id 发到 Kafka 的 `agentrun.runs`。

先写库再发 Kafka，是因为顺序反过来时 Worker 收到消息可能查不到对应的 run。先写库时，Kafka 发送失败会由 API 返回错误供调用方重试；发送成功但消费失败的情况由对账机制处理。

幂等占位在 `api/main.py: _reserve_idempotency`：用 `SET NX` 预分配 run_id，重复请求命中已有记录时再比对请求体哈希，不一致返回 409：

```python
acquired = await redis.set(lock_key, str(run_id), nx=True, ex=86400)
if acquired:
    await redis.set(body_key, body_hash, ex=86400)
    return lock_key, None, run_id          # 新请求：调用方用这个预分配的 run_id 入库
existing_id = await redis.get(lock_key)
...
stored_hash = await redis.get(body_key)
if stored_hash and stored_hash != body_hash:
    raise HTTPException(status_code=409, detail="Idempotency-Key was already used with a different request body")
response.status_code = 200
response.headers["Idempotent-Replayed"] = "true"
return None, run_to_dict(existing_run), existing_run.id
```

顺序上必须先按预分配的 `run_id` 写库、再发 Kafka，否则重放时会找不到这一行。

### 6.3 第 03–04 步：Kafka 派发与 Worker 认领（`worker/runner.py: process_run`）

Worker 是后台进程，按 `WORKER_MAX_CONCURRENCY`（默认 2）启动多个协程并发消费 `agentrun.runs`。收到一条消息后：

1. 读取 run。从数据库读出该行，若状态已不是 `queued`（例如已取消），则跳过。
2. 抢锁。用 Redis 的 `SET NX` 设置租约锁 `agentrun:lock:run:<run_id>`，只有获得锁的 Worker 才能执行，避免多个副本同时运行同一任务。执行期间定时续期，即心跳。
3. 标记运行中。把 `status` 改为 `running`，记录 `started_at`。
4. 准备环境。解析任务元数据（Issue、test_command、mock_plan），`prepare_run_workspace` 把仓库快照复制到 `data/runs/<run_id>/workspace`，同时生成 `data/runs/<run_id>/base` 作为可信基线。开启 `git_commit` 时在此创建 git baseline。
5. 连接工具。从 `MCPClientPool` 取一个 MCP 会话，Worker 级复用，过期自动重建。
6. 启动引擎。调用 `AgentEngine.execute()`。

抢锁用的是 `engine/lock.py: RunLock`，续期和释放都走 Lua 脚本，保证只有锁的持有者才能延长或删除它：

```python
_RENEW_LUA = """
if redis.call('GET', KEYS[1]) == ARGV[1] then
  return redis.call('EXPIRE', KEYS[1], ARGV[2])
end
return 0
"""
_RELEASE_LUA = """
if redis.call('GET', KEYS[1]) == ARGV[1] then
  return redis.call('DEL', KEYS[1])
end
return 0
"""

@classmethod
async def acquire(cls, redis, run_id: str, owner: str, ttl_seconds: int = 300) -> "RunLock | None":
    token = f"{owner}:{uuid.uuid4().hex}"
    key = f"agentrun:lock:run:{run_id}"
    ok = await redis.set(key, token, nx=True, ex=ttl_seconds)
    return cls(redis, key, token, ttl_seconds) if ok else None
```

### 6.4 第 05 步：引擎的单步循环（`engine/loop.py: _run_step`）

每一轮 step 都按固定顺序执行八件事，这一节是整套系统最核心的部分。

| 环节 | 做什么 | 代码位置 | 相关事件 |
|---|---|---|---|
| 构建上下文 | 按预算裁剪历史消息，注入运行态、记忆、计划和 Skills 索引 | `context/manager.py: build` | `context.built`、`context.compacted` |
| 限流 | Redis 加 Lua 滑窗检查 provider 的 RPM 和 TPM，超出时等待或失败 | `engine/limiter.py` | 无 |
| 调用模型 | 发送 messages 和 tools，处理流式、重试、降级和成本记账 | `engine/loop.py: _call_model` | `llm.response`、`llm.delta`、`llm.retry` |
| 处理回复 | 有 `tool_calls` 就进入工具分支，没有就是最终答复 | `_handle_tool_calls`、`_handle_final_answer` | 无 |
| 策略链 | 白名单、权限规则、循环守卫、审批门控 | `harness/runtime.py: evaluate_tool_policies` | `harness.policy_blocked`、`guard.tool_loop`、`approval.requested` |
| 执行工具 | ToolProxy 校验，调用 MCP，读取沙箱结果并录制快照 | `engine/tools.py: ToolProxy` | `tool.call`、`tool.result` |
| 验证 | 模型给出最终答复后运行隐藏单测，失败日志回灌后继续 | `harness/gates.py: VerificationGate` | `verification.result` |
| 保存检查点 | 写 `checkpoints`，刷新消息和运行态 | `_save_checkpoint` | `checkpoint.saved` |


模型给出的最终答复不等于任务成功。模型给出答复后，系统还要在全新的禁网沙箱中运行隐藏单测 `verify_task`，通过后才判定为 `succeeded`。失败时将 `pytest` 的退出码和报错尾部作为一条用户消息回灌，由模型继续修改。

工具调用是模型输出的意图。模型返回的 `tool_calls` 中只有工具名和 JSON 参数，实际执行由运行时完成。模型可能给出不存在的工具名或错误的参数，ToolProxy 会拒绝并将错误返回给模型，模型在下一轮可以看到该错误。

只读工具可以并发执行。同一轮的 `search_code` 和 `read_file` 通过 `asyncio.gather` 并行，结果仍按原顺序记录。写工具和命令始终串行。

每一步都可能提前结束，例如步数用完（`step_limit`）、超出预算（`budget_exceeded`）、超时（`timeout`）、循环守卫连续拦截（`tool_loop`）。原因对照见第十四章。

引擎的主循环在 `engine/loop.py: _execute_inner`，结构精简：检查取消与心跳、强制预算上限、执行一轮、发出 `step.end`，异常统一交给 `_finalize_*` 收尾：

```python
while True:
    await self._check_cancel()
    await self._heartbeat()
    self._enforce_limits(state)
    heartbeat_task = asyncio.create_task(self._heartbeat_loop())
    try:
        await self._run_step(state)
    finally:
        heartbeat_task.cancel()
        ...
        await self._flush_events()
        await self._publish_hook("step.end", {"step": state.step_index, "tokens": self._tokens_dict(), "profile": self.harness.name})
```

单步编排 `_run_step` 只有十行，策略均下沉到 `harness/`：

```python
async def _run_step(self, state: RunState) -> None:
    step = state.step_index
    response, latency_ms, handle = await self._call_model(state, step)   # 内含上下文构建与流式
    await self._flush_llm_deltas()
    await self._account_llm_response(state, step, response, latency_ms, handle)
    state.messages.append(Message_from_response(response))

    if response.tool_calls:
        await self._handle_tool_calls(state, step, response)              # 内含策略链/审批/守卫
        return
    await self._handle_final_answer(state, step, response)                # 内含验证与终态
```

工具调用分支里的治理顺序在 `_execute_tool_calls` 中：策略链拦截 → 审批门控 → 拒绝回灌 → 循环守卫 → 放行执行：

```python
decision = self._evaluate_tool_policies(state, call)
if decision is not None:
    await self._record_policy_block(state, call, decision)   # 拦截并回灌给模型
    i += 1
    continue

if not skip_gate and not self.replay_mode and self._requires_approval(call):
    raise RunFailure("approval_gate_error", f"tool '{call.name}' requires approval but was not gated")

decision_info = decisions.get(call.id)
if decision_info and decision_info.get("decision") == "rejected":
    result = self._rejected_result(call, str(decision_info.get("comment") or ""))
    await self._record_tool_execution(state, call, result)   # approval_rejected 回灌
    i += 1
    continue

blocked, _sig, _preview, repeats = self._check_tool_loop(state, call)
if blocked:
    state.loop_blocks += 1
    await self._emit("guard.tool_loop", {"step": state.step_index, "tool_name": call.name,
                                         "repeat_count": repeats, "loop_blocks": state.loop_blocks})
    if state.loop_blocks >= self.harness.max_loop_blocks:
        raise RunFailure("tool_loop", f"repeated identical tool call '{call.name}' blocked {state.loop_blocks} times")
```

循环守卫在 `harness/policies.py: LoopGuardPolicy.check`，只统计**连续**重复的签名，读文件、改文件再读一遍校验不会被误判：

```python
def check(self, state: RunState, call: ToolCall) -> LoopCheck:
    signature = self.signature(call)
    consecutive = 0
    for entry in reversed(state.tool_call_log[-self.window:]):
        if entry.get("signature") != signature:
            break
        consecutive += 1
    return LoopCheck(blocked=consecutive >= self.max_repeated_calls, signature=signature,
                     preview=json.dumps(call.arguments or {}, ensure_ascii=False)[:160], repeats=consecutive)
```

**限流**在每次调用模型前执行，位于 `engine/limiter.py: RateLimiter.acquire`。键按 `agentrun:rl:<provider>:<model>` 隔离，一个 Lua 脚本同时维护请求数与 token 数两个窗口：成员为 `<tokens>:<request_id>`，按毫秒时间戳计分，先用 `ZREMRANGEBYSCORE` 清掉窗口外的记录，再判断 `count + 1 > rpm` 或 `sum + cost > tpm`。超出时脚本返回最早成员还需等待的毫秒数，客户端在 `max_wait_seconds`（默认 30 秒，对应配置 `limits.rate_limit_max_wait_seconds`）内退避重试，超时抛出 `RateLimitExceeded` 并转为 `rate_limited` 失败。预留的 token 数是按上下文估算的，响应返回后 `adjust` 用实际 `usage.total_tokens` 通过第二个 Lua 脚本改写成员分值；模型调用出错时以 0 调 `adjust` 释放预留：

```python
_ACQUIRE_LUA = """
local key = KEYS[1]
local now = tonumber(ARGV[1]); local window = tonumber(ARGV[2])
local rpm = tonumber(ARGV[3]); local tpm = tonumber(ARGV[4])
local cost = tonumber(ARGV[5]); local member = ARGV[6]
redis.call('ZREMRANGEBYSCORE', key, 0, now - window)
local entries = redis.call('ZRANGE', key, 0, -1)
local count = #entries
local sum = 0
for i = 1, count do
  local c = string.match(entries[i], '^(%-?%d+)')
  if c then sum = sum + tonumber(c) end
end
local rpm_exceeded = (rpm > 0) and (count + 1 > rpm)
local tpm_exceeded = (tpm > 0) and (sum + cost > tpm)
if rpm_exceeded or tpm_exceeded then
  local retry = window
  local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
  if oldest[2] then retry = math.max(0, tonumber(oldest[2]) + window - now) end
  return {0, count, sum, retry}
end
redis.call('ZADD', key, now, tostring(cost) .. ':' .. member)
redis.call('PEXPIRE', key, window + 5000)
return {1, count + 1, sum + cost, 0}
"""

# 引擎侧（_call_model）：先预留，拿到真实 usage 后修正
handle = await self.limiter.acquire(
    provider=self.provider_name, model=self.model, estimated_tokens=estimate,
    rpm=int(self.profile.rate_limit.rpm), tpm=int(self.profile.rate_limit.tpm),
    window_seconds=int(self.profile.rate_limit.window_seconds),
    max_wait_seconds=float(self.limits.get("rate_limit_max_wait_seconds", 30)),
)
...
await self.limiter.adjust(handle, usage.total_tokens)   # _account_llm_response
```

**工具熔断**在 `engine/loop.py: _execute_tool_calls` 中按连续基础设施失败计数。`CircuitBreaker` 位于 `engine/errors.py`，阈值取 `limits.circuit_breaker_failures`（默认 5，最小 2）：每次工具结果 `infra_error=True` 时计数加一，一旦达到阈值就发 `circuit_breaker.tripped` 事件并以 `circuit_breaker` 失败结束 run；任何一次正常结果都会把连续计数清零。它只统计沙箱、MCP 这类基础设施错误，模型写错参数或改错代码导致的工具报错不计入：

```python
if result.infra_error:
    if self.breaker.record_failure():
        await self._emit("circuit_breaker.tripped", {
            "step": state.step_index,
            "consecutive_failures": self.breaker.consecutive_failures,
            "threshold": self.breaker.failure_threshold,
            "last_error": _truncate(result.content, 400),
        })
        raise RunFailure("circuit_breaker",
                         f"tool circuit breaker opened after {self.breaker.consecutive_failures} consecutive infrastructure failures")
else:
    self.breaker.record_success()
```

### 6.5 第 06 步：工具在沙箱中的执行链路（`engine/tools.py` + `mcp_server/sandbox.py`）

以一次 `edit_file` 调用为例，完整的链路如下。

```
模型返回 tool_call: edit_file(path="app/service.py", old_str=..., new_str=...)
  → ToolProxy 校验：参数 schema、路径必须相对、不能越出工作区、不能是受保护路径
  → 策略链：Profile 是否允许 edit_file，权限规则是 allow、ask 还是 deny，循环守卫是否拦截
  → 审批门控：如果 Profile 或请求要求审批，整轮暂停为 waiting_approval
  → MCP 调用工具：mcp-server 取到该 run 的沙箱容器，不存在则创建
  → 沙箱内执行修改，工作区通过 bind mount 挂载
  → 返回 {ok, changed, replaced_count, ...}
  → 结果写入 tool_snapshots 表供回放使用，同时把 tool.result 事件推给 SSE
```

沙箱容器按 run 分配，任务结束后删除，另外有 60 秒的周期任务回收过期容器。容器的具体限制见[第九章](#九安全与治理四道防线)。

### 6.6 第 07 步：检查点与续跑

每步结束都会往 `checkpoints` 写一行。早期版本每次都存全量消息，现在使用增量编码（`engine/checkpoint.py`）。

如果当前消息列表等于上一步的消息列表加上若干新消息，也就是严格的前缀扩展，只保存新增部分 `messages_delta` 和一个指向上一行的 `_messages_ref`，读写量从 O(步数²) 降到 O(步数)。如果历史被改写过，例如模型摘要压缩折叠了旧轮次，或者这是第一步，就存全量 `messages`。

读取时 `decode_checkpoint` 从最近一个全量快照开始沿链回放，还原完整状态。API `/runs/{id}/checkpoints/{step}` 返回的是解码后的完整状态。

检查点里除了消息，还有 `modified_files`（改过的文件）、`commands`（执行过的命令）、`last_verification`（上次验证结果和失败日志尾部）、`plan`（计划）、`tool_call_log`（最近的工具调用，供循环守卫使用）、`tokens` 和 `cost_usd`（已消耗的用量），以及审批暂停时的 `pending_approval`。

这些运行态比消息更重要。消息摘要压缩会丢失早期细节，但「修改过哪些文件、上次测试失败的原因」这类工作状态必须保留，并在每一步重新注入 system prompt。

增量编码在 `engine/checkpoint.py: encode_checkpoint`。只有消息列表是上一步的严格前缀扩展时才写 `messages_delta`，否则写全量：

```python
if (
    prev_step is not None
    and prev_messages is not None
    and len(message_dicts) >= len(prev_messages)
    and message_dicts[: len(prev_messages)] == prev_messages
    and len(message_dicts) > len(prev_messages)
):
    delta = message_dicts[len(prev_messages):]
    stored[_MESSAGES_KEY] = {"base_step": prev_step, "count": len(prev_messages)}
    stored["messages_delta"] = delta
    stored["message_count"] = len(message_dicts)
    return stored, message_dicts

stored["messages"] = message_dicts
stored["message_count"] = len(message_dicts)
return stored, message_dicts
```

写入在 `engine/loop.py: _save_checkpoint`，用 `ON CONFLICT (run_id, step_index) DO UPDATE` 保证同一步重跑幂等，同时刷新 `runs` 上的步数、token 和心跳：

```python
stmt = pg_insert(Checkpoint).values(run_id=self.run_id, step_index=state.step_index, state=checkpoint_state, created_at=now)
stmt = stmt.on_conflict_do_update(
    index_elements=["run_id", "step_index"],
    set_={"state": stmt.excluded.state, "created_at": now},
)
await session.execute(stmt)
await session.execute(update(Run).where(Run.id == self.run_id).values(
    current_step=state.step_index, total_prompt_tokens=state.prompt_tokens,
    total_completion_tokens=state.completion_tokens, total_tokens=state.total_tokens,
    total_llm_latency_ms=state.total_llm_latency_ms, heartbeat_at=now,
))
```

### 6.7 第 08 步：终态与收尾（`worker/runner.py: _post_run`）

引擎结束后，无论成功还是失败，Worker 都会做以下收尾。

1. 写结果。更新 `run.status`、`verification_passed`、`result` JSON（包含 `final_answer`、`diff`、`tokens`、`cost_usd`、`plan` 以及可选的 `git` 字段）和 `finished_at`。
2. 发终态事件。`run.finished`、`run.failed` 或 `run.cancelled`，这些事件强制 flush，保证尽快落库。
3. 记忆沉淀。只有 `succeeded` 且验证通过才写成功经验，任务级失败写失败教训，基础设施错误不写。
4. LLM Judge。如果配置里开启了 `evaluation.judge.enabled`，或者实验带了 `judge_enabled`，会调用独立模型打分。
5. git 提交。如果开启了 `git_commit.enabled`，把工作区改动提交，并把 commit 和文件清单写进 `result.git`。
6. 释放锁。删除 Redis 租约锁。


---

## 七、上下文工程与长期记忆

模型单次能看到的文本有上限。本章第一部分说明对话变长后的上下文处理方式，第二部分说明系统如何跨任务保留经验。

### 7.1 上下文压缩的动机

模型本身是无状态的，每次调用都需要发送完整的对话历史。每读取一个文件、每执行一条命令，工具输出可能有数千字，几轮之后历史就会超过模型窗口（默认预算 24K token）。超出后要么直接报错，要么被迫丢弃早期内容，而早期内容通常包含任务描述和已修改的文件信息。

AgentRun 的做法是不原地修改规范消息，而是在每次调用模型前临时组装一份派生 prompt，原文始终保留在运行态和检查点里。

### 7.2 五阶段压缩管线

![context](../assets/context.svg)

> 图 6：上下文工程。包括完整轮次分组、分档裁剪、完整轮次回收、强制深压缩重试、关键运行态恢复。右侧是稳定前缀和易变块的摆放位置。

压缩逻辑在 `context/manager.py`，按以下顺序执行。

1. 结构分组。`system` 消息和最初的任务描述（第一条 `user` 消息）受保护不动，其余消息按「一条 `assistant(tool_calls)` 加上紧随的若干 `tool` 结果」打包成一个完整轮次组。这样分组是为了在后续回收时不拆散 tool_call 与其结果：一旦拆散，模型会看到一个没有对应调用的结果，或一个没有结果的调用，多数 API 会直接返回 400。
2. 分档裁剪。单个工具输出过长时保留头尾、裁掉中间。`tool_output` 配置了三档阈值：超过 1500 token 裁到 800，超过 6000 token 裁到 400，兜底上限 200。
3. 分级加压。仍然超出预算时，对更旧的轮次使用更严格的阈值继续压缩。
4. 完整轮次回收。从最旧的组开始整组移除，替换为有长度上限的摘要块 `[Compacted history ...]`，默认预算 600 token。
5. 强制深压缩重试。如果 Provider 返回上下文超限错误 `ContextOverflowError`，自动降低保留轮数再裁剪一次重试。
6. 运行态恢复。已修改的文件、执行过的命令、上次验证失败日志尾部、连续失败次数和当前计划从检查点取出重新注入。摘要可以丢，工作状态不能丢。

分档阈值和回收顺序都在 `_BuildOptions` 与 `_apply_reclamation_stages` 里，`force=True`（上下文超限重试）时把保留轮数降为 1：

```python
@dataclass
class _BuildOptions:
    tier1_trigger: int = 1500; tier1_keep: int = 800
    tier2_trigger: int = 6000; tier2_keep: int = 400
    hard_keep: int = 200; keep_recent: int = 3
    enable_trunc: bool = True; enable_compact: bool = True

@staticmethod
def _apply_reclamation_stages(asm, opts, budget, stats):
    keep = max(1, opts.keep_recent)
    # 更旧的轮次用 tier2 阈值再裁两次
    if opts.enable_trunc and asm.total_tokens() > budget and len(asm.groups) > keep:
        asm.truncate_tool_messages(asm.groups[:-keep], opts.tier2_trigger, opts.tier2_keep)
        asm.truncate_tool_messages(asm.groups[:-keep], opts.tier2_keep, opts.tier2_keep)
    # 整轮回收：先从保留 recent，不够再保留 1
    if opts.enable_compact:
        asm.reclaim_rounds(budget, keep)
        asm.reclaim_rounds(budget, 1)
    # 仍然超预算则硬截断剩余内容
    if opts.enable_trunc and asm.total_tokens() > budget:
        asm.truncate_tool_messages(asm.groups, opts.hard_keep, opts.hard_keep)
```

这几步在 `context/manager.py: ContextManager` 中按固定顺序调用，其中「结构分组」是整套压缩的基础：`assistant(tool_calls)` 和它的 `tool` 结果必须留在同一组里。

```python
def build(self, messages, runtime_state=None, *, extra_tokens=0, budget_tokens=None, force=False, ...):
    budget = int(budget_tokens or self.effective_budget())
    before = estimate_messages_tokens(messages) + extra_tokens
    ...
    opts = _BuildOptions.from_config(self.ctx, force)
    work = [self._clone_message(m) for m in messages]
    if opts.clear_reasoning:
        self._clear_old_reasoning(work, stats)          # 只保留最近 1 轮 reasoning
    prefix, groups = self.partition(work)               # system+首条 user 为前缀，其余按轮分组
    state_text = render_runtime_state(runtime_state)    # 改过的文件、命令、失败日志、计划
    asm = _ContextAssembler(self, prefix, groups, state_text, memory_block, extra_tokens, stats, opts, progress_block)

    self._apply_truncation_stages(asm, opts, stats, force)   # 1 分档裁剪 tool 输出
    self._apply_clear_stage(asm, opts, budget, stats)        # 2 旧结果替换为 [cleared ...] 占位符
    self._apply_reclamation_stages(asm, opts, budget, stats) # 3 分级加压 + 4 整轮回收 + 5 兜底回收
    ...
```

`partition` 按轮分组，`reclaim_rounds` 从最旧的组开始整组移除并压缩为摘要，保证不将 `tool_call` 与其结果分离：

```python
@staticmethod
def partition(messages: list[Message]) -> tuple[list[Message], list[list[Message]]]:
    work = [ContextManager._clone_message(m) for m in messages]
    prefix_end = 0
    while prefix_end < len(work) and work[prefix_end].role == "system":
        prefix_end += 1
    if prefix_end < len(work) and work[prefix_end].role == "user":
        prefix_end += 1
    prefix = work[:prefix_end]
    groups: list[list[Message]] = []
    i = prefix_end
    while i < len(work):
        msg = work[i]
        if msg.role == "assistant":
            group = [msg]
            j = i + 1
            while j < len(work) and work[j].role == "tool":
                group.append(work[j])
                j += 1
            groups.append(group)
            i = j
        else:
            groups.append([msg])
            i += 1
    return prefix, groups

def reclaim_rounds(self, budget: int, min_groups: int) -> None:
    while self.total_tokens() > budget and len(self.groups) > min_groups:
        dropped = self.groups.pop(0)
        self.dropped_lines.extend(self.describe_group(dropped, self.group_numbers.pop(0)))
        self.stats.reclaimed_rounds += 1
        self.reclaimed = True
```

最终组装时，运行态、记忆、压缩摘要和 flush 提醒统一放入尾部的一条 `user` 消息，前面的 system 与早期历史保持逐字节不变，以命中 prompt cache：

```python
if extra_blocks:
    block = "[Harness context - authoritative runtime state, refreshed each step]\n" + "\n\n".join(extra_blocks)
    dynamic = Message(role="user", content=block)
    if body and body[-1].role == "assistant" and body[-1].tool_calls:
        body.insert(len(body) - 1, dynamic)   # 不插在 tool_call 与 tool 结果之间
    else:
        body.append(dynamic)
```

除此之外还有几个可以在配置里开关的增强项：

- 旧工具结果占位符。更早的工具输出不删除调用记录，只把内容替换为 `[cleared ...]`，思路类似 Anthropic 的 `clear_tool_uses`。
- 旧 reasoning 清理。只保留最近 1 轮的 `reasoning_content`，因为思考过程占用 token 很多。
- 记忆落盘提醒。发生压缩时在尾部提示模型，如有需要保留的内容，此时通过 memory 工具写入。
- 模型摘要压缩。`enable_model_compaction` 打开后，在确定性压缩仍不足时调用模型生成结构化摘要来折叠旧轮次，实现见 `context/compactor.py: model_compact`。摘要提示词固定要求五段内容：Goal / task、What has been tried and learned、Files inspected or modified、Current state and what remains to do、Open questions / risks，并明确要求只陈述对话中出现过的事实。只替换 `older` 的完整轮次组，最近 `keep_recent_rounds` 轮原文保留；摘要作为一条 `user` 消息放在被丢弃轮次的位置，system 前缀不变。单次调用上限 `max_input_tokens=16000`、`max_output_tokens=700`；任何异常或空摘要都返回 `None` 并回退到确定性压缩，不会让 run 失败。每个 run 只触发一次（`_model_compact_done`），成功后发 `context.compacted` 事件（`source=model`）。

### 7.3 稳定前缀与 prompt cache

多数模型网关会对 prompt 前缀做缓存，命中后可节省费用与延迟，命中条件是前缀逐字节相同。

因此 AgentRun 把上下文分成两段。稳定段包括角色说明、工具使用规则、项目指令（`AGENTS.md` 等）和 Skills 索引，在一次 run 内保持不变，位于最前面。易变段包括当前步数、已改文件、记忆、计划和进度，统一放入尾部的一条 `user` 消息，不进入前缀。

这也是 `context.built` 事件中的 system 消息保持干净、运行态始终出现在末尾的原因。

### 7.4 长期记忆：跨任务的经验沉淀

![memory](../assets/memory.svg)

> 图 7：记忆系统设计。左半部分是写入链路，验证通过写成功经验，置信度 0.8；任务级失败写失败教训，置信度 0.55。右半部分是召回与注入。底部是 `/memories` 虚拟文件系统和治理边界。

写入逻辑在 `memory.py: MemoryStore.write_from_run`：

- `succeeded` 且验证通过，写入 `kind=success_pattern`，置信度 0.8。
- 任务级失败（`test_failed`、`step_limit`、`context_overflow`、`tool_loop`、`circuit_breaker`），写入 `kind=failure_lesson`，置信度 0.55。
- 基础设施错误（认证失败、网络中断、沙箱不可用等）不写入。这些属于环境问题而非经验，写入会污染记忆。
- 内容按 hash 去重。库中已有相似度高的记录时（Jaccard 相似度达到 `memory.merge_threshold`，默认 0.8），合并到已有记录上，刷新内容并提高置信度，不插入新行。
- 可设置 TTL。`memory.ttl_days` 大于 0 时写入 `expires_at`，召回时过滤过期记录，保留期任务会停用过期记忆。

写入与合并的关键代码在 `memory.py: MemoryStore.write_from_run`：只有验证通过的成功和任务级失败会落库；同 `scope+kind` 下 Jaccard 相似度达到阈值的旧记录被合并，而非重复插入：

```python
if run.status == "succeeded" and run.verification_passed is True:
    kind = "success_pattern"
    content = f"Verified fix in {run.task_id}: {final_answer} | key change: {changed_line[:160]} | modified: {files}"
    confidence = 0.8
elif run.status == "failed" and run.failure_reason in (
    "test_failed", "step_limit", "context_overflow", "tool_loop", "circuit_breaker",
):
    kind = "failure_lesson"
    content = f"Failed run on {run.task_id} ({run.failure_reason}): {run.error or ''} | last verification: {verification_tail}"
    confidence = 0.55
else:
    return None                                    # 基础设施错误不写记忆

content_hash = hashlib.sha256(f"{scope}|{kind}|{normalized}".encode("utf-8")).hexdigest()
...
if merge_threshold > 0:
    candidates = (await session.execute(select(Memory).where(
        Memory.active.is_(True), Memory.scope == scope, Memory.kind == kind, Memory.project_id == project,
    ))).scalars().all()
    best_row, best_sim = None, 0.0
    for row in candidates:
        sim = jaccard_similarity(new_tokens, search_tokens(str(row.content or "")))
        if sim >= merge_threshold and sim > best_sim:
            best_row, best_sim = row, sim
    if best_row is not None:                       # 合并：刷新内容、提高置信度、记审计
        best_row.content = content if (len(content) >= len(best_row.content or "") or confidence >= float(best_row.confidence)) else best_row.content
        best_row.confidence = max(float(best_row.confidence), confidence)
        best_row.updated_at = now
        await self.audit(memory_id=best_row.id, project_id=project, scope=scope,
                         action="merged", actor="worker", detail={"similarity": round(best_sim, 4)}, session=session)
        await session.commit()
        return best_row
```

召回逻辑在 `MemoryStore.retrieve`：

- 作用域分为 `category`（按任务类别）、`task`（按题目）和 `global`。多项目部署时带 `project:<id>` 前缀隔离。
- 候选池取最近 200 条活跃且未过期的记录，用 BM25 打分。中文按二元组切分，代码标识符按下划线和驼峰拆分。得分再叠加置信度乘 0.6、命中次数（上限 5）乘 0.05、同作用域加权和同任务加权。
- 取前 `max_items` 条（默认 3），在 `token_budget`（默认 350）内截断后注入。
- 配置 `memory.retrieval: "lexical"` 可切回旧的「关键词重合」打分，用于对照实验。
- 召回在引擎启动时由 `loop._load_memory_context` 一次完成，放入上下文尾部，不在收尾阶段补查。事件 `memory.retrieved` 记录模式和分数。

打分公式在 `MemoryStore.retrieve` 中只有几行：相关度乘 1.0，加置信度乘 0.6，加命中次数（上限 5）乘 0.05，同作用域加 0.4，同题加 0.25。BM25 为纯 Python 实现：

```python
scored: list[tuple[float, float, Memory]] = []
for row, rel in zip(rows, relevance):
    score = rel * 1.0 + float(row.confidence) * 0.6 + min(int(row.hit_count or 0), 5) * 0.05
    if row.scope == scope:
        score += 0.4                 # 精确作用域优先于 global
    if row.source_task_id == str(task_meta.get("id") or ""):
        score += 0.25                # 同题略微优先
    scored.append((score, rel, row))
scored.sort(key=lambda triple: triple[0], reverse=True)
selected = [row for _, _, row in scored[:max_items]]
if selected:
    for row in selected:
        row.hit_count = int(row.hit_count or 0) + 1
        row.last_hit_at = now
    await session.commit()
```

模型也可以通过内置的 `memory` 工具操作一个虚拟文件系统 `/memories`：

| 命令 | 作用 |
|---|---|
| `view` | 查看目录或指定文件 |
| `create` | 新建文件 |
| `str_replace` | 替换文件中的一段，要求 `old_str` 唯一匹配 |
| `insert` | 在指定行之后插入 |
| `delete` | 删除文件 |

该工具不经过沙箱，直接读写服务端为该 run 准备的目录，按 run 隔离，路径穿越和 symlink 一律拒绝。目录索引会注入上下文尾部，模型据此了解可查看的文件。

### 7.5 与记忆配套的两个机制

计划（Plan Mode）。内置 `update_plan` 工具，模型传入待办清单 `{items:[{step,status}]}`，引擎校验后写入 `RunState.plan`，发出 `plan.updated` 事件并存入检查点，压缩后仍保留，结束时写入 `result.plan`。该能力不是必需的，但在长任务中可防止模型偏离目标，也便于人工查看进度。

进度契约 `AGENTRUN_PROGRESS.md`。工作区中的一个 Markdown 文件，上半部分供人阅读，下半部分是给机器读的 JSON 代码块，记录 `completed`、`next` 和 `blockers`。启动时注入 prompt，跨 run 保留。开启 `progress.clean_state_check` 后，存在未解决的 blockers 时不允许结束，发出 `progress.clean_state_failed` 事件并把 blockers 回灌给模型继续处理。

---

## 八、Harness 治理层：可插拔的策略壳

治理机制通过 Profile 接入引擎。本章说明 Profile 的「天花板」语义，以及审批、权限、Hook、插件、子 Agent 和 Skills 各自的职责。

### 8.1 治理外置的设计取舍

如果治理逻辑固化在引擎中，每接入一个新业务（例如从「改代码」换成「审合同」），就必须修改核心代码，容易引入新的缺陷。

AgentRun 的做法是精简内核加可插拔治理层。内核 `engine/loop.py` 只按固定顺序做八步编排，不写任何业务策略。治理逻辑集中在 `harness/` 目录，由 Profile 声明，运行时装配成策略、Hook 和插件。更换业务时只需在 `config/harness.yaml` 中新增一个 Profile，或在插件中注册几个 Hook，内核代码无需改动。

![harness](../assets/harness.svg)

> 图 8：Harness 治理层。01 是 Profile 声明的字段；02 是四个内置 Profile 的对比；03 是装配链路，从配置到 Runtime，再到策略、门控、Hook 和插件；04 是 Hook 事件清单与错误隔离。

### 8.2 Profile 字段速查

一个 Profile 在 `config/harness.yaml` 中的写法：

```yaml
profiles:
  coding_strict:
    display_name: Coding Fix Harness (Strict Approval)
    prompt_preset: coding                 # 系统提示词预设，也可以直接写 system_prompt
    tools: [search_code, read_file, edit_file, run_command]
    read_only_tools: [search_code, read_file]
    plan_tool: true                       # 暴露 update_plan
    verification: true                    # 最终答复后运行隐藏测试
    approval: { enabled: true, tools: [edit_file, run_command] }
    permissions:                          # allow / ask / deny 规则
      - action: deny
        tool: run_command
        command: '\brm\s+-[a-zA-Z]*r[a-zA-Z]*\s+/'
        reason: recursive delete of filesystem root is forbidden
    protected_paths: ["tests/**", "conftest.py", ".git/**", ".env*"]   # 写工具直接拦截
    memory: { enabled: true, write_enabled: true, tool: true, scope_mode: category }
    loop_guard: { max_repeated_calls: 3, max_blocks: 3 }
    parallelism: { read_only: true }
    subagent: { enabled: true, max_steps: 4 }
    skills: { enabled: true }
    plugins: []                           # module.path:register，必须在白名单内
```

四个内置 Profile：

| Profile | 工具 | 计划 | 验证 | 审批 | 记忆 | 适用场景 |
|---|---|---|---|---|---|---|
| `coding`（默认） | 四个编码工具 | 开 | 开 | 关 | 开 | 通用代码修复 |
| `coding_strict` | 四个编码工具 | 开 | 开 | `edit_file`、`run_command` | 开 | 生产仓库，安全要求高 |
| `coding_audit` | 四个编码工具 | 开 | 开 | 关 | 开 | 演示插件加载，启用了 `audit_log` |
| `read_only_analysis` | `search_code`、`read_file` | 开 | 关 | 关 | 关 | 只读代码理解与问答 |

### 8.3 Profile 作为策略上限：请求只能收紧

这是 Harness 设计里最关键的一条规则：Profile 是服务端设定的策略上限。

| 场景 | 允许 | 结果 |
|---|---|---|
| 在 `coding_strict` 基础上，请求额外让 `read_file` 也要审批 | 是，属于收紧 | 生效，并记录在 `config.harness.explicit` |
| 在 `coding_strict` 下，请求把 `approval.enabled` 设为 false 想关掉审批 | 否，属于放宽 | 忽略，仍然审批 |
| 在 `read_only_analysis` 下，请求打开 `memory` 或写工具 | 否，属于放宽 | 忽略或拦截 |
| 请求引用不在 `allowed_plugins` 中的插件 | 否 | 直接抛出 `HarnessConfigError` |
| 请求引用服务端未声明的外部 MCP | 否 | 工具面不包含它 |

这样设计的原因是，如果请求可以放宽策略，Profile 就失去意义，任何调用方都能把审批关掉。请求显式设置的治理项会被记录到 `config.harness.explicit`，运行时合并时只在 Profile 允许的范围内生效。

合并逻辑在 `harness/runtime.py: _resolve_overrides`。审批只能加工具、不能关开关，超时取两者较小值；循环阈值只能调小：

```python
spec_gate_on = bool(spec_approval.get("enabled", False))
gate_tools: set[str] = set()
if spec_gate_on:
    gate_tools.update(str(t) for t in (spec_approval.get("tools") or ["run_command"]))
if bool(req_approval.get("enabled", False)):
    gate_tools.update(str(t) for t in (req_approval.get("tools") or ["run_command"]))
# timeout: profile may set an upper bound; a request may only shorten it.
spec_timeout = int(spec_approval.get("timeout_seconds") or 0)
req_timeout = int(req_approval.get("timeout_seconds") or 0)
timeout_seconds = min(spec_timeout, req_timeout) if (spec_timeout and req_timeout) else (spec_timeout or req_timeout)
effective["approval"] = {
    "enabled": bool(spec_gate_on or req_gate_on),          # 请求无法关闭 Profile 的审批
    "tools": sorted(gate_tools) if gate_tools else ["run_command"],
    "timeout_seconds": timeout_seconds,
}
...
if is_explicit("tools"):
    req_tools = effective.get("tools") or {}
    req_repeat = int(req_tools.get("max_repeated_calls", tools_cfg["max_repeated_calls"]))
    tools_cfg["max_repeated_calls"] = min(int(tools_cfg["max_repeated_calls"]), req_repeat)  # 只能更严
```

### 8.4 审批门控：运行暂停与恢复

审批可以由两种配置触发：Profile 里的 `approval`，或者请求里的 `approval`，后者必须在 Profile 允许的范围内。流程如下。

1. 这一轮模型返回了若干 `tool_calls`，其中某个工具命中审批规则，来源可能是 `approval.tools`，也可能是权限规则的 `ask`。
2. 引擎不在这一轮继续执行任何工具，而是把整个 run 暂停为 `waiting_approval`，保存检查点。检查点里的 `pending_approval` 包含 step、待裁决调用列表和 `gated_ids`。
3. 每个待裁决调用附带 `risk`（low、medium、high）和 `preview`。`edit_file` 显示 old 和 new 的摘要，`run_command` 显示命令和工作目录。风险分级在 `harness/risk.py`：只读类为 low，普通编辑和命令为 medium，依赖清单、`rm -rf`、`curl/wget`、`git push/reset`、`pip install` 这类为 high。
4. 前端顶部出现审批横幅，「审批中心」页也会出现一条待办。调用 `POST /runs/{id}/approve` 提交裁决。`approved` 会执行被门控的调用并继续循环，此过程不会重复调用模型，因为模型上一轮已经给出了 tool_calls。`rejected` 不执行，返回一个 `approval_rejected` 错误给模型，让它换方案。可以只裁决某一个 `tool_call_id`，也可以一次性裁决全部。
5. 超时机制。`approval.timeout_seconds` 到期后，Worker 自动拒绝并取消 run，写入 `approval.expired` 事件，`failure_reason` 为 `approval_timeout`。Profile 可以设置上限，请求只能缩短。
6. 职责分离。`AGENTRUN_APPROVAL_REQUIRE_SEPARATE_ACTOR=true` 时，审批人的 actor 不能等于提交人，身份取 `X-AgentRun-Actor`。审计记录会写入 `actor` 和 `actor_role`。

暂停与恢复由 `harness/gates.py: ApprovalGate` 和 `engine/loop.py` 配合完成。门控判断先查 `approval.tools`，再查权限规则的 `ask`：

```python
class ApprovalGate:
    def requires_approval(self, call: ToolCall, *, replay: bool = False) -> bool:
        """A call is gated if the approval policy names its tool, or a permission
        ``ask`` rule matches it. Replay and malformed calls are never gated."""
        if self.approval.requires(call, replay_mode=replay):
            return True
        if not replay and not call.parse_error and self.permissions.requires_approval(call):
            return True
        return False

    def build_pending(self, step, tool_calls, gated, created_at) -> dict[str, Any]:
        return {
            "step": step,
            "created_at": created_at,
            "tool_calls": [c.to_dict() for c in tool_calls],
            "gated_ids": [c.id for c in gated],
            "risks": {c.id: assess_risk(c.name, c.arguments) for c in gated},
            "previews": {c.id: tool_preview(c.name, c.arguments) for c in gated},
        }
```

批准后走 `_resume_pending_approval`，不重新调用模型，只执行被批准的调用；拒绝则把 `approval_rejected` 作为工具结果回灌：

```python
@staticmethod
def rejected_result(call: ToolCall, comment: str = "") -> ToolExecutionResult:
    reason = f"Tool call rejected by operator{': ' + comment if comment else ''}"
    return ToolExecutionResult(
        content=json.dumps({"ok": False, "error": reason, "error_type": "approval_rejected"}, ensure_ascii=False),
        is_error=True,
        duration_ms=0,
        meta={"approval_rejected": True},
    )
```

### 8.5 生命周期 Hook 与插件

Hook 是在固定时机被调用的回调。各事件的触发时机和用途如下。

| Hook 事件 | 触发时机 | 用途 |
|---|---|---|
| `run.start` | run 开始 | 初始化外部系统、审计 |
| `context.built` | 每次上下文组装完成 | 检查或修改 prompt |
| `llm.request`、`llm.response` | 每次调用模型前后 | 记录、改写 |
| `tool.pre`、`tool.post` | 每次工具调用前后 | 决策 Hook，可以 `allow=False` 阻断，也可以改写参数或结果 |
| `plan.updated` | 计划更新 | 审计、通知 |
| `approval.required` | 命中审批 | 接入自定义审批渠道 |
| `verification.finished` | 验证结束 | 追加检查 |
| `stop_check` | 模型给出最终答复、准备结束前 | 决策 Hook，可否决并让模型继续工作 |
| `step.end` | 每步结束 | 指标上报 |
| `run.finish` | run 结束 | 清理、通知 |
| `memory.updated` | memory 工具修改了文件 | 审计 |

插件是一个 `async def register(ctx)` 函数，以 `"module.path:register"` 形式引用，通过 `ctx` 注册 Hook、工具策略、自定义事件和清理函数。仓库自带一个示例 `agentrun.harness.examples.audit_log:register`，`coding_audit` Profile 就使用了它，每次 Hook 触发都会发一条 `harness.plugin` 轨迹事件。

插件的安全边界有三条。插件只能来自 `config/harness.yaml` 的 `allowed_plugins` 白名单或 Profile 内的声明，请求引用未授权模块会直接报错。每个 Hook 回调有 5 秒超时（`asyncio.wait_for`），超时或异常只记录并跳过，不会影响主循环。`HookOutcome(allow=False)` 可以阻断，`updated` 可以改写参数或结果，`priority` 按降序执行，支持短路。

Hook 总线的核心是 `harness/hooks.py: HookBus.publish`。观测类 Hook 的异常被记录后继续执行后续回调，决策类 Hook 遇到第一个阻断结果立即短路：

```python
DECISION_HOOKS: frozenset[str] = frozenset({"tool.pre", "tool.post", "stop_check"})

async def publish(self, event: str, payload: dict[str, Any], *, timeout_seconds: float = 5.0) -> HookResult:
    result = HookResult(event=event)
    decision_hook = event in DECISION_HOOKS
    for registration in list(self._handlers.get(event, [])):
        handler = registration.handler
        result.handled += 1
        try:
            outcome = handler(payload)
            if inspect.isawaitable(outcome):
                outcome = await asyncio.wait_for(outcome, timeout=timeout_seconds)
        except asyncio.TimeoutError:
            result.errors.append(f"TimeoutError: hook handler exceeded {timeout_seconds}s")
            continue
        except Exception as exc:  # plugin failures must never break a run
            result.errors.append(f"{type(exc).__name__}: {exc}")
            continue
        if not isinstance(outcome, HookOutcome):
            continue
        if outcome.updated:
            result.updated = {**(result.updated or {}), **outcome.updated}
        if outcome.allow is False:
            result.blocked = True
            result.message = outcome.message or f"blocked by harness hook '{event}'"
            if decision_hook:
                break
    return result
```

插件注册入口在 `harness/plugins.py: load_plugins`。`register(ctx)` 失败会抛出 `HarnessConfigError`，不会静默丢掉治理行为：

```python
module_name, _, attr = spec.partition(":")
attr = attr or "register"
module = importlib.import_module(module_name)         # 失败即 HarnessConfigError
entry = getattr(module, attr, None)
if entry is None or not callable(entry):
    raise HarnessConfigError(f"harness plugin '{spec}' has no callable entry '{attr}'")
entry(ctx)                                             # ctx.on / ctx.add_tool_policy / ctx.emit_event
```

### 8.6 子 Agent：`spawn_agent`

主 Agent 需要进行「在代码库中定位某处实现」这类只读探索时，可以把子任务委派给子 Agent。其特点如下。

- 子 Agent 有独立的对话上下文，不继承主会话历史，探索过程不会污染主上下文。
- 子 Agent 只能使用只读工具。`CHILD_ALLOWED_TOOLS = {"search_code", "read_file"}` 是硬白名单，即使调用方传入更宽的工具列表，`SubAgentRunner` 也会将其裁剪掉。
- 因此子 Agent 在结构上无法嵌套 `spawn_agent`，也不能调用 `edit_file` 或 `run_command`。
- 步数上限为 1 到 8，默认取 Profile 里的 `subagent.max_steps`，通常是 4。输出截断到 6000 字符。
- 子调用消耗的 token 和成本计入同一个 run，`max_tokens_per_run` 和 `max_cost_usd` 统一生效。返回后还会做一次步内预算检查。
- 子调用出现异常不会导致主循环崩溃，而是返回 `{ok:false, error:...}` 形式的摘要。
- 主 Agent 只看到 `spawn_agent` 的返回 JSON，包含 `ok`、`summary`、`steps`、`tokens`、`error`。执行过程记录在 `subagent.finished` 事件里。

只读白名单在 `harness/subagent.py` 中实现双重限制：构造时裁剪调用方传入的工具列表，每次子工具调用前再检查一次：

```python
CHILD_ALLOWED_TOOLS: frozenset[str] = frozenset({"search_code", "read_file"})

class SubAgentRunner:
    def __init__(self, *, provider, model, tool_proxy, read_only_tools, max_steps=4, ...):
        ...
        self.read_only_tools = [t for t in read_only_tools if t in CHILD_ALLOWED_TOOLS]  # 传入更宽也会被裁剪
        self.max_steps = max(1, min(8, int(max_steps)))

    async def _run_child_tool(self, call: ToolCall, step_index: int) -> str:
        if call.name not in self.read_only_tools or call.name not in CHILD_ALLOWED_TOOLS:
            return json.dumps({"ok": False, "error": f"tool '{call.name}' is not available to a read-only sub-agent",
                               "error_type": "tool_not_allowed"}, ensure_ascii=False)
        result = await self.tool_proxy.execute(call.name, call.arguments, step_index)
        return result.content
```

子循环本身是一个精简版引擎：独立 `messages` 列表、最多 `max_steps` 轮，异常时返回 `SubAgentResult(error=...)` 而不向上抛出，token 通过 `on_usage` 记回父 run：

```python
async def run(self, task: str, context: str = "", *, step_index: int = 0) -> SubAgentResult:
    messages = [Message(role="system", content=_child_system_prompt()),
                Message(role="user", content=self._child_prompt(task, context))]
    tools = [item for item in self._tool_definitions() if item["function"]["name"] in self.read_only_tools]
    for _ in range(self.max_steps):
        ...
        try:
            response = await self.provider.chat(request)
        except Exception as exc:
            return SubAgentResult(summary=f"sub-agent failed: {type(exc).__name__}: {exc}", steps=steps, tokens=tokens, error=str(exc))
        if self.on_usage is not None:
            self.on_usage(response)                 # token/成本计入父 run
        if not response.tool_calls:
            return SubAgentResult(summary=(response.content or "").strip(), steps=steps, tokens=tokens)
```

![subagent](../assets/subagent.svg)

> 图 9：子 Agent。01 主 Agent 发起委派；02 子循环的六个特征，包括独立消息、只读工具、步数预算、输出预算、失败隔离、用量记账；03 `CHILD_ALLOWED_TOOLS` 硬白名单；04 事件、预算归属与开关。

### 8.7 Skills：渐进披露

Skills 是按需加载的领域说明包，放在工作区里：

```
.agentrun/skills/<name>/SKILL.md      （或 skills/<name>/SKILL.md）
---
name: deploy-checklist
description: 发布前检查清单
---
（正文放在这里，可以很长）
```

常驻上下文的只有索引。system prompt 只注入一行 `[Skills] - deploy-checklist: 发布前检查清单`。模型判断需要时调用内置的 `skill` 工具，传入 `{name, resource?}`，正文或随附的资源 `.md` 才会被读入。限制方面，最多 50 个技能，单个文件 40k，单次加载 16k，symlink、路径穿越和非 `.md` 文件都会被拒绝。Profile 的 `skills.enabled` 控制开关，默认开启。

这种方式解决了系统提示词放不下所有领域知识的问题：先给模型一份目录，需要细节时再展开。

Skills 的索引与加载在 `harness/skills.py: SkillLibrary`。`prompt_index()` 只把名字和一行描述放进 system prompt，正文在 `load()` 时才读，且只接受技能目录内的单个 `.md` 文件名：

```python
MAX_SKILLS = 50
MAX_SKILL_FILE_CHARS = 40_000
MAX_LOADED_CHARS = 16_000

def load(self, name: str, resource: str | None = None) -> tuple[str | None, str | None]:
    """Return ``(text, error)`` for a skill (or one of its extra .md files)."""
    info = self.skills.get(name)
    if info is None:
        return None, f"unknown skill '{name}'; available skills: {', '.join(sorted(self.skills)) or '(none)'}"
    skill_dir = (self.workspace / info.path).parent
    filename = SKILL_FILENAME
    if resource:
        cleaned = str(resource).strip().replace("\\", "/")
        if not cleaned.endswith(".md") or "/" in cleaned or ".." in cleaned:
            return None, "resource must be a plain .md file name inside the skill directory"
        filename = cleaned
    target = skill_dir / filename
    if not target.is_file():
        return None, f"resource '{filename}' not found"
    text = _safe_read(target, self.workspace)      # 拒绝 symlink、越出工作区、超大文件
    if not text:
        return None, f"skill file '{filename}' is unreadable or too large"
    if len(text) > MAX_LOADED_CHARS:
        text = text[: MAX_LOADED_CHARS - 40] + "\n...[skill truncated]..."
    return f"[Skill: {info.name} — {filename}]\n{text}", None
```

### 8.8 外部 MCP 工具联邦

除了内置的四个编码工具，还可以接入外部 MCP Server 作为工具：

```yaml
# config/harness.yaml 顶层
external_mcp_servers:
  - name: github
    url: http://host.docker.internal:9100/mcp
    prefix: github
```

Profile 里通过 `mcp_tools: ["mcp__github__*"]` 或精确名称引用。工具会自动发现，以 `mcp__github__<tool>` 的名字暴露给模型。`tool_registry.py` 统一管理内置和外部工具的元数据。外部工具不走沙箱，因为它本身就是独立服务，默认也不参与并发。外部 MCP 只能来自服务端 `external_mcp_servers` 声明，请求无法自行添加。

---

## 九、安全与治理：四道防线

安全设计分为四层，从调用方身份一直覆盖到沙箱隔离。本节依次说明每层阻止了哪些操作，以及验证结果如何避免被模型篡改。

### 9.1 治理的四个问题

![guide-governance](../assets/guide-governance.svg)

> 图 10：治理的四个问题。身份对应角色体系；可用工具对应 Profile 与白名单；修改范围对应权限规则和受保护路径；成本上限对应预算、配额和熔断。底部是审批、职责分离、脱敏、审计四个横切关注点。

### 9.2 第一道防线：身份与角色（`auth.py`）

| 角色 | 可以做什么 | 不能做什么 |
|---|---|---|
| `viewer` | 读取所有接口 | 任何写操作 |
| `requester` | 创建、取消、续跑、回放任务，创建实验 | 审批、停用记忆、注册任务、修改配额 |
| `approver` | 审批 | 创建任务，除非同时具备 requester 角色 |
| `admin` | 全部，隐含 approver 和 requester | 无 |

角色来自网关或调用方传入的头：`X-AgentRun-Roles`（逗号分隔）、`X-AgentRun-Role`、`X-Forwarded-Groups`。`AGENTRUN_AUTH_REQUIRE_ROLES=true` 时强制校验，不满足返回 403。默认是 false，属于兼容开放模式。生产环境建议设为 true，由网关统一注入角色头。

`AGENTRUN_API_TOKEN` 是可选项。设置后，除 `/health` 等公开端点外，所有请求都要带 `X-API-Key` 或 `Authorization: Bearer`。比较使用 `hmac.compare_digest`，不接受 URL 查询参数里的 token。

角色解析在 `auth.py: resolve_principal`，三种角色头按顺序读取，未知角色被丢弃，没有角色头时由 `has_roles(..., allow_anonymous=True)` 兼容放行：

```python
def resolve_principal(headers: object) -> Principal:
    actor = (
        get("x-agentrun-actor") or get("x-forwarded-user") or get("x-forwarded-preferred-username") or ""
    ).strip()[:128] or "anonymous"

    raw_roles = _split(get("x-agentrun-roles"))
    if not raw_roles:
        raw_roles = _split(get("x-agentrun-role"))
    if not raw_roles:
        raw_roles = _split(get("x-forwarded-groups"))
    present = bool(raw_roles)
    roles = tuple(r for r in raw_roles if r in KNOWN_ROLES)
    return Principal(actor=actor, roles=roles, role_header_present=present, raw_roles=tuple(raw_roles))

def has_roles(principal: Principal, *required: str, allow_anonymous: bool = True) -> bool:
    if any(principal.has(role) for role in required):
        return True
    if allow_anonymous and not principal.role_header_present:
        return True       # 未开启强制角色时的兼容路径
    return False
```

### 9.3 第二道防线：工具面与权限规则

暴露给模型的内置工具固定为 `search_code`、`read_file`、`edit_file`、`run_command` 四个编码工具，加上按 Profile 开关的 `update_plan`、`memory`、`skill`、`spawn_agent`。Profile 的 `tools` 列表决定其中哪些对模型可见。白名单策略 `WhitelistPolicy` 在工具执行前还会再检查一次，即使模型从历史里看到了未开放的工具名，也会被拒绝并回灌 `tool_not_allowed`。

权限规则引擎 `PermissionPolicy` 按工具名、路径 glob 和命令正则匹配，支持三种动作：`allow` 显式放行，`ask` 升级为人工审批，`deny` 直接拒绝并回灌 `permission_denied`。

受保护路径 `protected_paths` 用于写工具，一旦触碰就直接拦截，错误类型为 `protected_path`。默认清单是 `tests/**`、`conftest.py`、`pytest.ini`、`tox.ini`、`setup.cfg`、`pyproject.toml`、`sitecustomize.py`、`usercustomize.py`、`.git/**`、`.env`、`.env.*`。

危险命令会升级为人工审批。内置一组危险命令正则，覆盖 `rm -rf`、`curl/wget`、`git push --force`、`pip install`、修改依赖清单等，命中后不是静默拒绝，而是交给人工判断是否放行。

权限规则引擎的核心在 `harness/policies.py: PermissionPolicy.evaluate`：受保护路径优先拦截，其次按规则顺序检查 `deny`，`ask` 不在这一层阻断，而是交给审批门控：

```python
def evaluate(self, call: ToolCall, state: RunState) -> ToolPolicyDecision | None:
    protected = self._protected_hit(call)
    if protected is not None:
        return ToolPolicyDecision(
            action="block",
            reason=f"path '{call.arguments.get('path')}' is protected ({protected}); modify application code instead",
            error_type="protected_path",
        )
    matched = self._matching(call)
    for rule in matched:
        if rule.action == "deny":
            return ToolPolicyDecision(
                action="block",
                reason=rule.reason or f"permission rule denied {call.name}",
                error_type="permission_denied",
            )
    # ask rules are enforced by the approval gate, not by blocking here
    return None
```

策略链的调用顺序在 `harness/runtime.py: HarnessRuntime.evaluate_tool_policies`：权限规则优先于白名单，白名单优先于插件策略，第一个 `block` 短路，插件策略异常只记录不影响主循环：

```python
def evaluate_tool_policies(self, call: Any, state: Any) -> Any:
    decision = self.permissions.evaluate(call, state)
    if decision is not None and decision.action == "block":
        return decision
    decision = self.whitelist.evaluate(call, state)
    if decision is not None and decision.action == "block":
        return decision
    for policy in self.extra_policies:
        try:
            outcome = policy.evaluate(call, state)
        except Exception as exc:  # a broken plugin policy must not crash the run
            logger.warning("harness tool policy '%s' failed: %s", getattr(policy, "name", "?"), exc)
            continue
        if outcome is not None and outcome.action == "block":
            return outcome
    return None
```

### 9.4 第三道防线：沙箱隔离（`mcp_server/sandbox.py`）

每个 run 使用一个独立的 Docker 容器，创建参数如下。

| 参数 | 值 | 防护目标 |
|---|---|---|
| `network_mode` | `none` | 完全禁网，`curl` 和 `pip install` 直接失败，防止外泄和下载恶意代码 |
| `read_only` | `True`，根文件系统只读 | 无法修改系统文件，无法写 `/etc` |
| 挂载 | 只挂载 `data/runs/<id>/workspace` 和 64M 的 `/tmp` tmpfs | 工作区以外的宿主机文件不可见 |
| `mem_limit` | 512 MB | 防止内存耗尽 |
| `nano_cpus` | 1.0 核 | 防止占满 CPU |
| `pids_limit` | 64 | 防止 fork 炸弹 |
| `cap_drop` | `ALL` | 去掉所有 Linux capability |
| `security_opt` | `no-new-privileges:true` | 防止提权 |
| 命令超时 | `timeout -s KILL`，默认 45s，上限 120s | 防止命令长时间挂起 |
| 输出上限 | 默认 30000 字符，再按上下文阈值裁剪 | 控制单次输出规模 |
| 并发上限 | `AGENTRUN_SANDBOX_MAX_CONTAINERS`，默认 8 | 防止耗尽宿主机资源 |
| 运行用户 | `AGENTRUN_SANDBOX_USER`，可选非 root | 进一步降权 |
| 生命周期 | 任务结束自动删除，另有 60 秒周期回收过期容器 | 不留下残留容器 |

这些限制集中在 `mcp_server/sandbox.py: SandboxManager._container_kwargs` 一个函数里：

```python
def _container_kwargs(self, run_id: str, workspace: Path, *, command: Any) -> dict[str, Any]:
    mem = f"{int(self.settings.sandbox_memory_mb)}m"
    kwargs: dict[str, Any] = {
        "image": self.settings.sandbox_image,
        "command": command,
        "detach": True,
        "name": f"agentrun-sbx-{run_id[:8]}-{uuid.uuid4().hex[:6]}",
        "working_dir": "/workspace",
        "network_mode": "none",
        "mem_limit": mem,
        "memswap_limit": mem,
        "nano_cpus": int(float(self.settings.sandbox_cpu_limit) * 1_000_000_000),
        "pids_limit": int(self.settings.sandbox_pids_limit),
        "read_only": True,
        "tmpfs": {"/tmp": "rw,nosuid,nodev,size=64m"},
        "cap_drop": ["ALL"],
        "security_opt": ["no-new-privileges:true"],
        "volumes": {str(workspace): {"bind": "/workspace", "mode": "rw"}},
        "environment": {"HOME": "/tmp", "TMPDIR": "/tmp", "PYTHONPATH": "/workspace", ...},
        "labels": {"agentrun.managed": "true", "agentrun.run_id": run_id},
    }
    if self.settings.sandbox_user:
        kwargs["user"] = self.settings.sandbox_user   # 可选非 root
    return kwargs
```

![sandbox](../assets/sandbox.svg)

> 图 11：安全与沙箱。三层防线分别是工作区边界、命令权限和容器隔离。验证前的完整性保护包括从基线恢复受保护文件和篡改检测。

### 9.5 第四道防线：验证完整性

验证需要单独防护，是因为如果模型能修改测试文件或 `conftest.py`，它就可以让测试通过，而不是真正修好 bug。

`verify_task` 按以下步骤执行：

1. 把工作区复制到一个全新的 `eval_workspace`，不在原工作区内直接执行测试。
2. 从可信基线恢复受保护文件，包括 `tests/`、`conftest.py`、`pytest.ini` 和各类配置。即使模型改过，也会被覆盖回去。
3. 预检篡改。对比 `protected_paths` 在基线和当前工作区的 hash，把被改动过的文件记录到 `tampered_protected`，随结果事件一起返回。
4. 注入隐藏测试。这些测试对模型不可见，只在验证沙箱中出现。
5. 在全新的禁网沙箱里运行 `test_command`，默认是 `pytest -q`，环境变量带 `PYTHONNOUSERSITE=1`。
6. 返回 `{passed, exit_code, output, tampered_protected}`。

模型在工作区中可见的 `tests/` 只是题目自带的公开测试，真正的验收测试在验证阶段才会被复制进去。

篡改比对在 `mcp_server/sandbox.py: verify_task` 里执行，先复制出独立评测目录，再从基线恢复受保护文件并对比差异：

```python
async def verify_task(self, run_id, test_command, timeout_seconds=120, hidden_tests=None, ...):
    ...
    tampered_protected = await asyncio.to_thread(
        self._prepare_eval_workspace, workspace, eval_dir, baseline_dir, hidden_tests
    )
    result = await self._run_verification(eval_dir, test_command, timeout_seconds)
    return {**result, "tampered_protected": sorted(set(tampered_protected))[:20]}
```

引擎侧在 `engine/loop.py: _verify` 里把结果交给 `VerificationGate` 整形：失败日志截断后回灌给模型继续修，`tampered` 非空时额外发一条 `harness.policy_blocked` 事件，标记为 `protected_path`：

```python
outcome = self.verification_gate.build(data, attempt=attempt, replayed=bool(data.get("replayed", False)))
verification = outcome.verification
state.last_verification = {**verification, "output": _truncate(verification["output"], 4000)}
if not outcome.passed:
    state.verification_failures += 1
if outcome.tampered:
    await self._emit("harness.policy_blocked",
                     self.verification_gate.tampered_trace(state.step_index, outcome.tampered, self.harness.name))
await self._emit("verification.result", self.verification_gate.result_trace(outcome, state.step_index))
```

### 9.6 其它治理点

轨迹脱敏在 `harness/risk.py` 的 `redact_secrets` 和 `redact_payload` 中实现。写入前把 `sk-...`、`ghp_...`、`AKIA...`、`xox-...`、`Bearer ...`、`key=value` 和私钥块替换为 `[REDACTED]`。`AGENTRUN_PRIVACY_REDACT_TRACES` 默认为 true，`llm.delta` 的流式文本也会先脱敏再发送。

路径安全方面，所有文件工具拒绝绝对路径、`..` 穿越和 symlink，由 `_safe_workspace_file` 统一校验。加载项目指令和 Skills 时同样拒绝 symlink。

git 工作区克隆策略上，自定义任务 `workspace.type=git` 默认拒绝 `file://`，否则调用方可以把宿主机任意目录克隆进沙箱。需要时可以用 `AGENTRUN_ALLOW_LOCAL_GIT_CLONE=true` 显式开启。`ref` 只允许 `[A-Za-z0-9._/-]`，防止参数注入。克隆完成后会剥离指向工作区外的 symlink。

审计方面，`runs.created_by`、`run_approvals` 的 `actor`、`actor_role`、`risk`、`decision`、`time`，以及 `memory_audit` 的记录都完整保留。

配额由 `quotas.py` 按 `project_id` 限制并发 run 数、每小时 run 数和月成本，服务端有默认值，`project_quotas` 表可以按项目覆盖。创建 run 或实验前检查，超出返回 429。

配额判断是 `quotas.py: evaluate_quota` 里的三个独立分支，`pending_runs` 让批量实验能一次预检整批：

```python
def evaluate_quota(limits: ProjectQuotaLimits, usage: dict[str, Any], pending_runs: int = 1) -> None:
    if limits.max_concurrent_runs > 0 and int(usage.get("active_runs", 0)) + pending_runs > limits.max_concurrent_runs:
        raise QuotaExceeded(project_id, "max_concurrent_runs", limits.max_concurrent_runs, projected, "...")
    if limits.max_runs_per_hour > 0 and int(usage.get("runs_last_hour", 0)) + pending_runs > limits.max_runs_per_hour:
        raise QuotaExceeded(project_id, "max_runs_per_hour", limits.max_runs_per_hour, projected, "...")
    month_cost = float(usage.get("month_cost_usd", 0.0) or 0.0)
    if limits.monthly_cost_usd > 0 and month_cost >= limits.monthly_cost_usd:
        raise QuotaExceeded(project_id, "monthly_cost_usd", limits.monthly_cost_usd, month_cost, "...")
```

---

## 十、任务接入与评测闭环

内置的 50 道题之外，还可以接入自己的任务。本章同时说明如何比较两套配置的效果。

### 10.1 任务来源：benchmark 与自定义任务

![tasks](../assets/tasks.svg)

> 图 12：任务接入。包括四种工作区来源（empty、files、local_dir、git）、从注册到执行的链路，以及平台化治理（project_id、幂等、审计、Profile 绑定）。

| 来源 | 注册方式 | 说明 |
|---|---|---|
| Benchmark | 启动时自动从 `benchmarks/tasks/*/meta.json` 导入 | 50 道内置题：30 easy（6 类单文件缺陷）、15 medium（双模块交互）、5 hard（多模块算法与状态机） |
| 自定义任务 | `POST /tasks` 注册，或在 `POST /runs` 里内联 `task` | 注册后立即可用，持久化在 `custom_tasks` 表 |
| 现有目录 | `workspace: {"type": "local_dir", "path": "..."}` | 复制服务端 `data/custom_sources` 下的目录 |
| Git 仓库 | `workspace: {"type": "git", "url": "...", "ref": "..."}` | `git clone --depth 1`，超时 180s，受 git 克隆策略约束 |
| 内联文件 | `workspace: {"type": "files", "files": {"a.py": "..."}}` | 最多 500 个文件，单文件 500k 字符，总量 5M |
| 空工作区 | `workspace: {"type": "empty"}` | 从零开始写 |

注册一个自定义任务的示例：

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

之后照常调用 `POST /runs {"task_id": "my-bug-001"}` 即可。

`test_command` 留空表示不做自动验证，模型给出最终答复即判定成功，生产环境不建议这样使用。`workspace` 不写时默认为 `empty`。

### 10.2 两条评估轨道：L1 确定性 + L2 主观

![eval](../assets/eval.svg)

> 图 13：评测闭环。01 基准任务的三要素，即仓库快照、隐藏单测、Mock 计划；02 L1 确定性判定；03 L2 LLM Judge 的三维评分；04 对照实验与 A/B 对比。

L1 是确定性评估。隐藏单测 `pytest -q` 的退出码为 0 才算通过，这是唯一的客观依据，Judge 评分不能覆盖它。

L2 是 LLM Judge，实现在 `eval/judge.py`。它把 Issue、最终答复、验证结果和 diff 一并发送给一个独立模型，要求返回 JSON，包含 `score` 总分、`correctness`、`regression_safety`、`explanation_quality` 三个维度的 0 到 5 分以及一句评语。解析时做了容错：去掉 markdown 围栏并查找第一个 `{`。Judge 消耗的 token 同样记入 `token_ledger`。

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

一个实验是一批任务加一套统一配置，`config` 中可以叠加上下文策略、模型、Profile 和限额等任意配置。报告（`eval/report.py: build_experiment_summary` 与 `experiment_report`）汇总：

- 总数 `total`、已完成数 `completed`、通过数 `passed`；
- `pass_rate`（通过数除以总数）与 `pass_rate_completed`（只按已完成项计算）；
- `avg_tokens`、`total_tokens`、`avg_duration_ms`；
- `avg_judge_score` 与已评分数量 `judged`；
- `failure_breakdown`，按 `failure_reason` 统计失败分布；
- `status`（`completed` / `running` / `empty`）与 `progress`。

`GET /experiments/compare?a=<id>&b=<id>` 返回 B 减 A 的变化量，包括 `pass_rate_delta`、`pass_rate_completed_delta`、`avg_tokens_delta`、`avg_tokens_delta_pct`、`avg_duration_ms_delta`、`avg_judge_score_delta`，以及逐题差异表和双方失败分布。

常见的实验包括 `naive` 与 `optimized` 上下文策略对比、不同模型或 Provider 对比、`coding` 与 `coding_strict` 对比，以及开启和关闭子 Agent 的对比。

2026-12-22 用真实模型 `qwen4-35b-a3b` 在 50 题上跑过一次 naive 与 optimized 的对照（两组各 50 题，`max_steps=12`）：naive 44/50（88.0%），optimized 42/50（84.0%），平均 Token（全部任务口径）16,239 对 22,369。原因、两种均值口径和后续实验设计见 [17.11](#1711-评测自建-benchmark难度分层与一次负结果)。

### 10.4 适配其他业务场景

AgentRun 的引擎、沙箱、记忆、审批和评估都与具体业务解耦。原生演示的是 Python 仓库的缺陷修复；替换工具集、沙箱或验证规则、基准任务这三处，即可作为其他长周期 Agent 业务的执行底座。

| 业务场景 | 需要改什么 | 可以直接复用的能力 |
|---|---|---|
| 代码修复 / SWE Agent（当前原生） | 已内置：仓库快照、四个编码工具、隐藏单测验证 | 全链路直接可用 |
| 数据分析 / BI Agent | 工作区放 CSV、Parquet 或 SQL 脚本；工具换成 `sql_query`、`python_exec`、`render_chart`；验证改为结果断言，例如行数、数值容差、非空校验 | 沙箱执行 Python、`workspace_diff` 留痕、写库操作走审批、上下文压缩处理大结果集、实验对比分析口径 |
| 自动化运维 / 故障自愈 | 工具换成日志查询、指标查询、白名单内的命令；危险操作加入 `approval.tools` 强制人工审批 | 审批门控、熔断器、超时终止、检查点续跑、幂等防重复触发、完整审计轨迹 |
| 深度研究 / 企业知识库问答 | 工具换成检索、网页抓取、文档解析；关闭 Docker 代码验证，验证层改为引用完整性或事实一致性校验；长期记忆沉淀已核实的结论 | 上下文预算压缩，多文档不超出上下文窗口；长期记忆跨任务复用；LLM Judge 评分；Kafka 异步落库不阻塞主链路 |
| 多步骤内容生产 / 营销运营 | 工具换成素材检索、文案生成、发布接口；复杂任务用 `update_plan` 拆解；发布前用 `approval` 门控人工确认 | 计划模式、审批门控、只读工具并发、token 和耗时可见、A/B 实验比较不同 prompt 或模型 |
| 客服 / 工单 / 售后处理 | 工具换成工单系统、订单查询、知识库；按业务类别沉淀长期记忆；退款、改单等敏感操作走审批 | 按 `category` 隔离的长期记忆、审批门控、幂等键防重复提交、失败分类便于定位 |
| 金融 / 合规文档审阅 | 工具换成合同解析、条款比对、规则校验；高风险操作人工审批；结果用独立 Judge 评分 | 全量 Trace 与快照审计、确定性回放复现审阅过程、对照实验验证不同模型版本 |
| 模型 / Prompt 评测平台 | 按 `benchmarks/tasks/*/meta.json` 格式批量导入自己的任务；把 `config` 当作实验变量 | `experiments` 批量执行、通过率与 token 汇总、失败归因分布、A/B 对比、回放做回归验证 |
| 企业内部通用 Agent 平台 | 保留执行层和治理层，业务侧按需接入外部 MCP Server，配置 OpenAI 兼容端点 | 并发异步调度、Redis 限流、Provider 适配、SSE 可观测、控制台可二次开发 |

替换通常涉及三个扩展点，一般只改配置或新增模块，不改引擎核心：

1. 换工具。内置工具在 `mcp_server/server.py` 新增或替换，在 `engine/tools.py` 注册定义与校验规则；外部工具在 `harness.yaml` 的 `external_mcp_servers` 中声明，由注册表自动发现，支持 `mcp__<server>__*` 通配。
2. 换沙箱与验证。修改 `mcp_server/sandbox.py` 的镜像、挂载和限额，以及 `verify_task` 的验证命令，例如把 `pytest -q` 换成自定义验收脚本；不需要代码沙箱的业务可关闭 `verification`。
3. 换基准数据。按现有 `meta.json` 格式往 `benchmarks/tasks/` 放任务，或直接通过 `POST /tasks`、`POST /runs` 内联 `task` 接入自己的任务。

配置层面已开放的开关包括上下文策略、步数、时长和 token 上限、重试与退避、熔断阈值、工具超时、审批开关与受控工具、记忆开关与预算、只读并发、Mock 延迟等，均定义在 `runtime_config.py`，实验时可逐项覆盖做 A/B。

---

## 十一、观测、事件与回放

执行过程留下的记录有三个去向。本章说明前端实时时间线的数据来源、Kafka 不可用时的影响，以及如何在不产生模型费用的情况下重放一次运行。

### 11.1 事件的分发与落库

![guide-events](../assets/guide-events.svg)

> 图 14：事件与可观测。01 是一次 run 的典型事件时间线，从 `run.started`、`context.built`、`llm.response`、`tool.call`、`tool.result`、`checkpoint.saved`、`verification.result` 到 `run.finished`；02 是事件的三路去向，即 SSE、Kafka 落库和指标；03 是前端时间线的读法。

| 去向 | 机制 | 特点 |
|---|---|---|
| SSE | Redis Pub/Sub 频道 `agentrun:events:<run_id>` | 即时，可能丢；断线重连时先收到 `snapshot` |
| 落库 | Kafka `agentrun.trace`，由 trace-consumer 批量写入 `trace_events` 和 `token_ledger` | 稍慢，最终一致；失败批次进入 `agentrun.trace.dlq` |
| 指标 | `/metrics` 从 PostgreSQL 聚合；可选的 OpenTelemetry span | 供监控使用 |

事件发布器 `EventPublisher`（`engine/events.py`）把普通事件缓冲起来，默认 16 条或 0.5 秒触发一次（构造参数 `batch_size=16`、`flush_interval_seconds=0.5`）。刷新时用一次 `INCRBY` 为同一批里每个 run 分配连续的 seq，多个 run 共享同一个发布器时按 `run_id` 分段，不会串号，然后并行发送到 Kafka 和 Redis。`llm.delta`、终态、审批、验证这类需要立即到达的事件会强制 flush。Worker 另有 1 秒的周期 flush，避免收尾阶段的事件滞留在缓冲区。

trace 落库由独立进程 `trace_consumer/runner.py: TraceConsumer` 完成。它使用独立消费组、`enable_auto_commit=False`、`max_poll_records=200`，单批阈值 `batch_size=100`、`flush_interval=0.4` 秒；拉取不到新消息且缓冲区非空时也会立即 flush。写入时 `trace_events` 与 `token_ledger` 都按 `event_id` 做 `ON CONFLICT DO NOTHING` 的幂等插入，事务提交后再手动 commit offset。JSON 解析失败的畸形消息不进入缓冲区，直接投递到 `agentrun.trace.dlq`；数据库写入失败的整批消息按原始字节（`raw_buffer` 与事件列表一一对应）重放到 DLQ，然后继续消费。`token.usage` 事件单独写入 `token_ledger`，其余写入 `trace_events`：

```python
batches = await self.consumer.getmany(timeout_ms=400, max_records=200)
...
if isinstance(event, dict):
    self.buffer.append(event)
    self.raw_buffer.append(raw)
...
if self.buffer and (len(self.buffer) >= self.batch_size or now - self._last_flush >= self.flush_interval):
    await self.flush()
```

```python
stmt = pg_insert(TraceEvent).values(trace_rows)
stmt = stmt.on_conflict_do_nothing(index_elements=["event_id"])
await session.execute(stmt)
if token_rows:
    stmt = pg_insert(TokenLedger).values(token_rows)
    stmt = stmt.on_conflict_do_nothing(index_elements=["event_id"])
    await session.execute(stmt)
await self.consumer.commit()
```

### 11.2 事件类型清单

`GET /api/v1/meta` 的 `event_types` 列出了全部事件类型：

`run.started`、`context.built`、`context.overflow_retry`、`context.compacted`、`llm.delta`、`llm.response`、`llm.retry`、`tool.call`、`tool.result`、`checkpoint.saved`、`verification.result`、`circuit_breaker.tripped`、`memory.retrieved`、`memory.written`、`memory.updated`、`approval.requested`、`approval.resolved`、`approval.expired`、`plan.updated`、`guard.tool_loop`、`harness.policy_blocked`、`harness.plugin`、`subagent.finished`、`progress.clean_state_failed`、`git.committed`、`run.finished`、`run.failed`、`run.cancelled`。

### 11.3 流式输出（`llm.delta`）

模型网关支持 `stream=true` 时，增量内容会实时推给前端。

Provider 层解析 SSE：OpenAI 侧处理 content、reasoning 和 tool_calls，Anthropic 侧处理 text_delta、thinking_delta 和 input_json_delta。引擎层做合并节流，同一种 `kind`（content 或 reasoning）累计到 400 字符，或距离上次发送超过 250 毫秒，就发一条 `llm.delta`。这类事件只走 SSE，不写 trace 表，否则事件数量会大幅膨胀；文本在发送前先脱敏。前端把连续的、相同 `step` 和 `kind` 的增量折叠成一条，标出「已合并 N 段」。`limits.llm_stream` 设为 false 可关闭流式，非流式路径的行为不变。

![streaming](../assets/streaming.svg)

> 图 15：流式输出。Provider 解析 SSE，引擎按 400 字符或 250 毫秒合并，只走 SSE 不落库，前端折叠展示。

### 11.4 回放（`POST /runs/{id}/replay`）

回放用于验证改动没有引入回归：取一个已经完成的 run，用录制的原始数据重新执行一次，再比较结果。

| 模式 | LLM 响应 | 工具结果 | 验证结果 | 成本 | 用途 |
|---|---|---|---|---|---|
| `full` | 录制 | 录制 | 录制 | 0 | 改引擎、上下文或提示词后验证行为不变 |
| `tool_snapshot` | 实时 | 录制 | 录制 | 只有模型费用 | 更换模型时对比表现 |

前提是源 run 的 trace 已经完全落库，否则返回 409。录制内容保存在 `tool_snapshots` 表和 trace 事件里。创建回放时，API 会检查源 run 是否已终态，以及是否存在 `run.finished` / `run.failed` / `run.cancelled` 终态事件，任一条件不满足即返回 409；Worker 在 `_prepare_replay` 中若发现 `full` 模式缺少录制的 LLM 响应，会以 `replay_source_not_ready` 提前失败。

---

## 十二、模型接入（Provider 适配）

不同厂商的模型通过适配器接入。本章同时说明出错时的重试、降级、熔断与成本核算。

### 12.1 统一内部协议

业务层只和内部对象打交道：`Message`、`ToolCall`、`ChatRequest`、`ChatResponse`、`Usage`；各厂商 API 的差异都在适配器内处理。

![provider](../assets/provider.svg)

> 图 16：Provider 适配。包括协议适配、fallback 降级链、健康熔断、成本核算与熔断、观测脱敏。

### 12.2 内置 Profile 与配置

`config/providers.yaml` 支持 `${VAR}` 和 `${VAR:-default}` 两种环境变量插值形式。

| Profile | type | 默认模型与地址 | 说明 |
|---|---|---|---|
| `mock` | mock | 按题目 `mock_plan` 执行 | 离线确定性，不需要 Key 即可验证全链路 |
| `deepseek` | openai_compatible | `deepseek-chat` @ `https://api.deepseek.com/v1` | 开启 `pass_reasoning_content` |
| `glm` | openai_compatible | `glm-4-plus` @ `https://open.bigmodel.cn/api/paas/v4` | 可用 `GLM_MODEL` 覆盖模型名 |
| `custom` | openai_compatible | 由 `CUSTOM_LLM_*` 决定 | 任意 OpenAI 风格端点 |
| `claude` | anthropic | `claude-sonnet-4-5` @ `https://api.anthropic.com/v1` | 原生 Messages API，支持 extended thinking |

新增一个端点只需要加一段 YAML：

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

几个常用字段：

- `fallbacks: [glm, deepseek]` 配置降级链。遇到限流、超时、网络错误或 5xx 这类可重试错误时切换到下一个 Provider；鉴权或配置错误不会切换，换一个 Provider 也会失败。
- `price_input_per_m` 和 `price_output_per_m` 用于按实际应答方的单价计算 `cost_usd`，选择应答方的依据是 `ProviderChain.last_provider_name`。
- `breaker_failures` 和 `breaker_cooldown_seconds` 控制熔断。连续可重试失败达到阈值后，该 Provider 在冷却期内被熔断，降级链跳过它。
- `pass_reasoning_content` 在多轮工具调用时把 assistant 的思考内容原样回传，DeepSeek 等模型需要该字段。

降级链实现在 `providers/chain.py: ProviderChain`。它只对 `RateLimitError`、`ProviderTimeoutError`、`NetworkError`、`ServerError` 四类可重试异常切换；鉴权、配置或请求格式错误直接抛出。每次失败按 `breaker_failures` 记入 `ProviderHealth`，成功则清零。当链上所有 Provider 都处于熔断状态时，`candidates` 为空会回退为 `[0]`，仍然尝试主 Provider 一次，而不是直接失败：

```python
candidates: list[int] = []
for idx, provider in enumerate(self.providers):
    profile = provider.profile
    if self._breaker_enabled(profile) and self.health.is_open(
        self.names[idx], float(getattr(profile, "breaker_cooldown_seconds", 0.0) or 0.0)
    ):
        logger.info("provider '%s' circuit is open; skipping", self.names[idx])
        continue
    candidates.append(idx)
if not candidates:/n    candidates = [0]                                   # 全部熔断时仍尝试主 Provider
for pos, idx in enumerate(candidates):
    try:/n        response = await self.providers[idx].chat(request)
        self.health.record_success(self.names[idx])
        self.last_provider_name = self.names[idx]
        return response
    except _RETRYABLE as exc:/n        last_error = exc
        if self._breaker_enabled(self.providers[idx].profile):
            self.health.record_failure(self.names[idx], ...)
        if pos + 1 < len(candidates):
            continue                                   # 降级到下一个
        raise
```

### 12.3 OpenAI 兼容适配器的细节（`providers/openai_compat.py`）

请求构造方面，处理 `messages` 转换、`tools` 下发、`tool_choice`（auto、required、none 或指定工具）、`reasoning_effort`、`response_format`，以及流式所需的 `stream` 和 `stream_options.include_usage`。

响应解析方面，处理 `content`、`tool_calls`、`reasoning_content` 和 `usage`。工具参数的 JSON 解析失败时会保留 `parse_error` 交给引擎回灌，不会直接崩溃。`usage` 缺失时用本地估算补齐。

错误归一化把不同状态映射为统一的异常类型：429 对应 `RateLimitError` 并解析 `Retry-After`，超时对应 `ProviderTimeoutError`，网络错误对应 `NetworkError`，5xx 对应 `ServerError`，401 和 403 对应 `AuthError`，带有上下文超限特征的响应对应 `ContextOverflowError` 并触发深压缩重试，其余 4xx 对应 `InvalidRequestError`。

### 12.4 Anthropic 原生适配器（`providers/anthropic.py`）

Anthropic 适配器直接调用 `/v1/messages`，不做 OpenAI 模拟。

内部消息转 Anthropic 时，`system` 提升为顶层字段；assistant 的 `tool_calls` 转为 `tool_use` 块；`role=tool` 转为 `user` 消息里的 `tool_result`，并发产生的多个工具结果会合并到同一条 user 消息；function 工具转为 `name`、`description` 和 `input_schema`。

Anthropic 响应转内部消息时，`text` 映射为 content，`thinking` 映射为 reasoning_content，`tool_use` 映射为 ToolCall，`stop_reason` 映射为 finish_reason。

请求参数方面，`tool_choice` 的 auto、required、none 分别映射为 `auto`、`any`、`none`，指定工具时映射为 `{type: tool, name}`。`reasoning_effort` 的 low、medium、high、xhigh 映射为 extended thinking 的 `budget_tokens`，分别是 1024、2048、4096、8192，同时保证 `max_tokens` 大于预算并设置 `temperature=1.0`。

流式响应解析 `message_start`、`content_block_start`、`content_block_delta` 和 `message_delta` 事件。

### 12.5 健康探测与熔断

`GET /api/v1/providers/health` 返回每个 Provider 的熔断状态，包括 closed 或 open、失败计数和冷却剩余时间。带 `?probe=true` 时会额外发起一次主动探测，请求 `health_path` 或 `/models`，超时 5 秒，不会抛出异常。

熔断器在 Worker 进程内维护，是一个 `ProviderHealth` 单例，只影响执行链路。由于 api 与 worker 是两个容器，各自维护一份状态，API 容器里的健康端点反映的是 API 进程自身的状态。需要集中告警时可查看 `/metrics` 或开启 OpenTelemetry。

OpenTelemetry 由 `telemetry.py` 提供，通过 `AGENTRUN_OTEL_ENABLED`、`AGENTRUN_OTEL_ENDPOINT`、`AGENTRUN_OTEL_SERVICE_NAME` 配置。未启用或依赖缺失时所有接口退化为空操作。启用后引擎产生三个 span：`agentrun.run`（属性包括 run_id、task_id、profile、provider、model，结束时附带 status、steps、total_tokens、cost_usd）、`agentrun.llm.call`（run_id、step、provider、model、message_count、tool_count，结束时附带 latency_ms、total_tokens、tool_calls）与 `agentrun.tool.call`（tool_name、approved，结束时附带 duration_ms、is_error、infra_error）。

---

## 十三、配置体系与 API 一览

配置项来自四个层次，覆盖顺序决定最终生效的值；本章同时列出系统提供的全部接口。

### 13.1 四层优先级

![guide-config](../assets/guide-config.svg)

> 图 17：配置优先级。第 1 层代码默认值（`runtime_config.py`），第 2 层服务端配置（`.env`、`providers.yaml`、`harness.yaml`），第 3 层请求级 `config` 覆盖，第 4 层 Profile 天花板。

优先级从高到低为：

1. 请求显式设置。写在 `POST /runs` 的 `config` 中，并被记入 `config.harness.explicit` 的治理项；请求优先，但只在 Profile 允许的范围内生效。
2. Profile 声明。由 `config.harness.profile` 选中的 Profile，作为上限约束。
3. 服务端配置。`.env` 中的 `AGENTRUN_*`、`providers.yaml` 和 `harness.yaml`。
4. 代码默认值。由 `DEFAULT_RUN_CONFIG` 兜底。

几条特殊规则：`harness.yaml` 和 `providers.yaml` 修改后无需重启，运行时按文件 mtime 判断是否重新加载；`AGENTRUN_GIT_COMMIT=true` 只修改服务端默认值，请求中显式写了 `git_commit.enabled` 时仍以请求为准；Profile 可绑定 `provider` 和 `model`，请求未写时使用绑定值，写了以请求为准；所有数值字段都会 clamp 到合法范围，避免 `max_steps: 99999` 这类值。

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

请求里只需要写要改动的部分，其余自动继承。例如只改步数：`{"limits": {"max_steps": 24}}`。

### 13.3 关键环境变量

| 变量 | 默认 | 说明 |
|---|---|---|
| `AGENTRUN_DEFAULT_PROVIDER` | `mock` | 默认 Provider |
| `AGENTRUN_JUDGE_PROVIDER` | `mock` | Judge 默认 Provider |
| `AGENTRUN_API_TOKEN` | 空 | 设置后启用 Bearer 鉴权 |
| `AGENTRUN_AUTH_REQUIRE_ROLES` | `false` | 设为 true 时写操作必须带角色头，生产环境建议开启 |
| `AGENTRUN_APPROVAL_REQUIRE_SEPARATE_ACTOR` | `false` | 审批人必须不同于提交人 |
| `AGENTRUN_APPROVAL_TIMEOUT_SECONDS` | `0` | 审批超时秒数，0 表示不超时 |
| `AGENTRUN_PRIVACY_REDACT_TRACES` | `true` | 轨迹脱敏 |
| `AGENTRUN_PROJECT_MAX_CONCURRENT_RUNS`、`_RUNS_PER_HOUR`、`_MONTHLY_COST_USD` | `0` | 项目配额的服务端默认值，0 表示不限 |
| `AGENTRUN_RETENTION_TRACE_DAYS`、`_RUN_DAYS`、`_MEMORY_DAYS` | `30`、`90`、`0` | 保留期清理 |
| `AGENTRUN_SANDBOX_MAX_CONTAINERS` | `8` | 沙箱并发上限 |
| `AGENTRUN_SANDBOX_USER` | 空 | 沙箱内运行用户，例如 `1000:1000` |
| `AGENTRUN_GIT_COMMIT` | `false` | 默认开启 git 提交 |
| `AGENTRUN_ALLOW_LOCAL_GIT_CLONE` | `false` | 允许 `file://` 克隆 |
| `AGENTRUN_OTEL_ENABLED`、`_ENDPOINT`、`_SERVICE_NAME` | `false`、空、`agentrun` | OpenTelemetry |
| `WORKER_MAX_CONCURRENCY` | `2` | Worker 并发数 |
| `API_PORT`、`WEB_PORT` | `8000`、`8080` | 宿主机端口 |

### 13.4 API 一览（前缀 `/api/v1`）

| 方法 | 路径 | 说明 | 需要角色 |
|---|---|---|---|
| GET | `/health` | DB、Redis、Kafka、MCP 健康检查 | 公开 |
| GET | `/meta` | 默认配置、事件类型、状态列表、策略开关 | 读 |
| GET | `/providers` | Provider 列表，已脱敏 | 读 |
| GET | `/providers/health` | 熔断状态，`?probe=true` 主动探测 | 读 |
| GET | `/harness/profiles` | Profile 目录 | 读 |
| GET | `/stats/overview` | 总览统计 | 读 |
| GET | `/metrics` | Prometheus 文本指标 | 读 |
| GET | `/benchmarks/tasks` | 基准题目录，支持 `category`、`difficulty`、`search` | 读 |
| GET | `/benchmarks/tasks/{id}` | 题目详情 | 读 |
| POST | `/tasks` | 注册自定义任务 | admin |
| GET | `/tasks` | 自定义任务列表 | 读 |
| POST | `/runs` | 创建任务，头 `Idempotency-Key` | requester |
| GET | `/runs` | 列表，支持 `status`、`task_id`、`provider`、`project_id` 和分页 | 读 |
| GET | `/runs/{id}` | 详情、结果、diff 和最近的 Judge | 读 |
| GET | `/runs/{id}/trace` | 轨迹和 Token 账本，支持 `after_id` 增量与 `limit` 分页 | 读 |
| GET | `/runs/{id}/checkpoints` | 检查点摘要列表，`/checkpoints/{step}` 返回完整状态 | 读 |
| GET | `/runs/{id}/stream` | SSE，依次推送 `snapshot`、`run_event`、`end` | 读 |
| POST | `/runs/{id}/cancel` | 取消任务 | requester、approver、admin |
| POST | `/runs/{id}/resume` | 续跑，可带 `{config}` | requester、approver、admin |
| POST | `/runs/{id}/approve` | 审批 `{decision, tool_call_id?, comment?}` | approver、admin |
| POST | `/runs/{id}/replay` | 回放 `{mode, config?}` | requester、approver、admin |
| POST | `/runs/{id}/judge` | 触发 Judge | requester、approver、admin |
| GET | `/runs/{id}/judgements` | Judge 记录 | 读 |
| POST | `/experiments` | 创建对照实验 | requester、approver、admin |
| GET | `/experiments` | 实验列表，支持 `project_id` 过滤 | 读 |
| GET | `/experiments/{id}` | 实验报告 | 读 |
| GET | `/experiments/compare?a=&b=` | A/B 对比 | 读 |
| GET | `/memories` | 记忆列表，支持 `scope`、`kind`、`include_inactive` | 读 |
| DELETE | `/memories/{id}` | 软停用记忆 | approver、admin |
| GET | `/memories/audit` | 记忆审计 | 读 |
| GET | `/approvals/pending` | 跨 run 的待审批收件箱 | 读 |
| GET、PUT | `/projects/{id}/quota` | 项目配额，PUT 需要 admin | 读、admin |

严格角色模式下的调用示例：

```bash
BASE=http://127.0.0.1:8000/api/v1
H='-H Content-Type:application/json -H X-AgentRun-Roles:requester -H X-AgentRun-Actor:alice'

# 提交
RUN=$(curl -s -X POST $BASE/runs $H -H "Idempotency-Key: $(uuidgen)" \
  -d '{"task_id":"py-fix-001","provider":"custom"}' | python -c "import sys,json;print(json.load(sys.stdin)['id'])")

# 查看状态
curl -s $BASE/runs/$RUN | python -m json.tool | head -40

# 查看轨迹，只看最后 10 条
curl -s "$BASE/runs/$RUN/trace?limit=10" | python -c "import sys,json;[print(e['type']) for e in json.load(sys.stdin)['events']]"

# 实时流
curl -N $BASE/runs/$RUN/stream

# 由另一个 actor 审批
curl -s -X POST $BASE/runs/$RUN/approve \
  -H "Content-Type: application/json" -H "X-AgentRun-Roles: approver" -H "X-AgentRun-Actor: bob" \
  -d '{"decision":"approved"}'
```


---

## 十四、故障排查与上线检查清单

出现失败时先查看 `failure_reason`。本章列出每类原因的含义与排查入口、常见报错的处理方式，以及接入真实业务前的检查清单。

### 14.1 失败原因对照表（failure_reason）

![guide-failures](../assets/guide-failures.svg)

> 图 18：失败原因对照表。每一行依次为原因、含义、排查入口与处理方式。

| failure_reason | 含义 | 排查入口 | 处理方式 |
|---|---|---|---|
| `step_limit` | 步数用完 | `current_step` 等于 `max_steps`，轨迹最后几轮 | `resume` 续跑会自动加 6 步，或者调大 `max_steps` |
| `budget_exceeded` | token 或成本超出预算 | `result.tokens` 和 `cost_usd` | `resume` 会翻倍预算，或调大 `limits` |
| `timeout` | 超过 `max_run_seconds` | 耗时超过 900 秒 | `resume` 会翻倍时长 |
| `test_failed` | 隐藏单测未通过，模型也未继续修复 | `verification.result.output` 的尾部 | 查看失败日志，续跑后由模型继续修改 |
| `tool_loop` | 连续调用相同工具和参数，被守卫拦截 3 次 | `guard.tool_loop` 事件的 signature | 换模型或调整提示词，确认工具返回是否让模型困惑 |
| `circuit_breaker` | 工具连续出现基础设施失败 | `circuit_breaker.tripped` 事件 | 检查 MCP 和沙箱容器是否健康 |
| `context_overflow` | 上下文超限，深压缩重试后仍失败 | `context.overflow_retry` 事件 | 调小 `keep_recent_rounds` 或换更大窗口的模型 |
| `rate_limited` | Provider 限流，等待超时 | `llm.retry` 事件，`providers.yaml` 的 `rate_limit` | 调大限流配额，或者换 Provider、加 fallback |
| `llm_error` | 模型调用重试次数耗尽 | `llm.retry` 事件，worker 日志 | 查看 `/providers/health` 与模型网关状态 |
| `auth_error` | API Key 无效或缺失 | `/providers` 里的 `api_key_configured` | 填写 `.env` 的 Key，重启容器 |
| `invalid_request` | 请求被 Provider 拒绝 | worker 日志里的响应体 | 检查模型名、`max_tokens` 和 tools 格式 |
| `provider_config` | Provider 配置错误 | 启动日志里的 `ProviderConfigError` | 检查 `providers.yaml` 和 type 字段 |
| `sandbox_error` | 沙箱或 MCP 不可用 | worker 日志，`docker ps` | 检查 mcp-server、docker.sock 和沙箱镜像 |
| `approval_gate_error` | 审批门控自身异常 | `approval.*` 事件，`pending_approval` | 查看 `run_approvals` 和 worker 日志 |
| `cancelled` | 被用户取消 | `cancel_requested_at`、`run.cancelled` 事件 | 可以从检查点 `resume` |
| `approval_timeout` | 审批超时自动拒绝 | `approval.expired` 事件、`run_approvals` | 调大 `approval.timeout_seconds` 后重提 |
| `internal_error` | 未预期的异常 | worker 日志里的 traceback | 带上 traceback 提 issue |

表中 17 个取值里，14 个由引擎的 `RunFailure` 抛出，`cancelled` 与 `approval_timeout` 由取消和审批超时流程写入，`internal_error` 来自未捕获的异常。Worker 在进入引擎之前还会写入三种早期失败：`invalid_task`（任务不存在）、`workspace_error`（工作区准备失败）、`replay_source_not_ready`（回放时源 run 的 trace 尚未完全落库）。

### 14.2 排障的三个入口

```bash
# 1. 看 run 的最后状态与失败原因
curl -s http://127.0.0.1:8000/api/v1/runs/<id> | python -m json.tool | grep -E 'status|failure_reason|error|verification_passed'

# 2. 看轨迹最后 20 条事件，确认卡在哪一步
curl -s "http://127.0.0.1:8000/api/v1/runs/<id>/trace?limit=20" | python -c "
import sys, json
for e in json.load(sys.stdin)['events']:
    print(e['seq'], e['type'], str(e['payload'])[:120])
"

# 3. 看 worker 日志
docker logs --tail 100 app-worker-1
```

### 14.3 常见现场与处理

| 现场 | 可能原因 | 处理方式 |
|---|---|---|
| 提交返回 403 | 开启了角色校验但没有带角色头，或者角色不够 | 带上 `X-AgentRun-Roles: requester` 或 admin |
| 提交返回 429 | 项目配额超限 | `GET /projects/{id}/quota` 查看用量，用 `PUT` 调大或等时间窗过去 |
| 任务一直 `queued` | Worker 未启动、Kafka 不通，或对账未触发 | `docker compose ps`、`docker logs app-worker-1`，查看 `/health` 中的 kafka 状态 |
| 任务一直 `running` 不动 | 模型请求超时正在重试，或 Worker 已退出 | 查看 worker 日志和 `/providers/health`，对账会自动重派失联任务 |
| 卡在 `waiting_approval` | 无人审批 | 打开控制台「审批中心」，或调用 `POST /runs/{id}/approve` |
| 模型反复报告无法读取文件 | 沙箱或 MCP 异常 | 查看 worker 是否报 `sandbox_error`，用 `docker ps` 检查是否有遗留的沙箱容器 |
| 模型反复调用同一工具 | 工具返回内容引起误解，或参数错误被拒 | 查看 `tool_loop` 事件的 signature 和 `tool.result` 中的报错 |
| 验证失败但模型声称已修复 | 模型修改的测试文件被恢复，或修改本身有误 | 查看 `verification.result` 的 `tampered_protected` 和 `output` |
| 修改 `.env` 不生效 | 容器未重启 | `docker compose up -d api worker` |
| 修改 `harness.yaml` 不生效 | 文件路径不对，容器内路径为 `/app/config/harness.yaml` | 确认容器内文件；mtime 热加载只对存在或已挂载的文件有效 |
| `docker compose up` 报 `fork/exec /usr/sbin/iptables` | 宿主机 iptables 软链丢失 | `docker run --rm --network=none -v /:/hostfs:rw alpine ln -sfn /usr/sbin/iptables-nft /hostfs/usr/sbin/iptables` |

### 14.4 上线前检查清单

- [ ] `.env` 已设置 `AGENTRUN_AUTH_REQUIRE_ROLES=true`，由网关统一注入 `X-AgentRun-Roles`；
- [ ] 设置了 `AGENTRUN_API_TOKEN`，前提是网关本身不做认证；
- [ ] `AGENTRUN_APPROVAL_REQUIRE_SEPARATE_ACTOR=true`，`AGENTRUN_APPROVAL_TIMEOUT_SECONDS` 设置了合理值；
- [ ] `AGENTRUN_PRIVACY_REDACT_TRACES=true`，这是默认值；
- [ ] 项目配额（并发、每小时次数、月成本）设置为非 0；
- [ ] 默认 Provider 指向真实模型，`/providers/health?probe=true` 返回正常；
- [ ] 沙箱镜像 `agentrun-sandbox:latest` 已构建，`AGENTRUN_SANDBOX_MAX_CONTAINERS` 与机器规格匹配；
- [ ] `AGENTRUN_ALLOW_LOCAL_GIT_CLONE=false`，这是默认值；
- [ ] 保留期 `RETENTION_*` 按磁盘容量规划设置；
- [ ] 迁移已到最新版本：`docker exec app-api-1 alembic current`；
- [ ] 三套 e2e 通过：mock 40/40、真实模型 10/10、稳定性 6/6；
- [ ] 备份策略已确定：PostgreSQL 定期 dump，加上 `/opt/agentrun/data` 目录的备份。

---

## 十五、测试体系与扩展开发

代码改动前后都有对应的测试可以运行。本章同时说明如何扩展工具、插件和 Profile，以及如何在本地搭建开发环境。

### 15.1 五层测试的职责

![guide-testing](../assets/guide-testing.svg)

> 图 19：五层测试体系。L1 单元测试 156 项，L2 基准校验 50 题，L3 Mock 端到端 40 项，L4 真实模型端到端 10 项，L5 稳定性巡检 6 项，每一层都给出了命令和用途。

| 层 | 命令 | 数量 | 需要什么 |
|---|---|---|---|
| L1 单元 | `cd backend && pytest -q` | 156 | 什么都不需要，使用假 Provider 和假 Redis |
| L2 基准校验 | `python benchmarks/build_tasks.py --validate` 与 `build_advanced_tasks.py --validate` | 50 题 | 只需要 Python |
| L3 Mock e2e | `python scripts/e2e_smoke.py --base-url ... --roles admin,approver,requester` | 40 | 已部署的服务 |
| L4 真实模型 e2e | `python scripts/e2e_real_model.py --base-url ... --provider custom` | 10 | 已部署的服务加模型 |
| L5 稳定性 | `python scripts/e2e_stability.py --base-url ... --provider custom` | 6 | 同上 |

在 Windows 上运行单测时，依赖安装在 `项目代码实现/.deps`，命令如下：

```
cd backend && PATH="../../.deps/pywin32_system32:$PATH" PYTHONPATH="../../.deps;../../.deps/win32;../../.deps/win32/lib;." python -m pytest tests -q
```

L3、L4、L5 在服务器上运行时，可用 `docker cp` 将脚本复制进 `app-api-1` 执行，脚本只依赖标准库 `urllib`。真实模型 e2e 会自动批准 `coding_strict` 的审批门控，使用不同的 actor，并验证职责分离返回 403。

### 15.2 本地开发环境

```bash
# 后端：单测不依赖 Docker，完整运行需要 PostgreSQL、Redis 和 Kafka
cd backend
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
pytest -q

# 前端
cd frontend
npm install
npm run dev      # 开发模式，代理 /api 到 localhost:8000
npm run build    # 产物在 dist/
npx tsc --noEmit # 类型检查
```

也可以只启动中间件 `docker compose up -d postgres redis kafka`，然后在本地运行 `uvicorn agentrun.api.main:app --reload` 与 `python -m agentrun.worker.runner`。

### 15.3 三种扩展方式

第一种是更换业务，新增一个 Profile，这是最常见的做法，不需要改代码。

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

第二种是新增插件，注册 Hook 或添加工具策略。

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

将 `"module.path:register"` 加入 `allowed_plugins`，部署环境需保证模块位于 `PYTHONPATH` 上，然后在 Profile 的 `plugins` 或请求的 `config.harness.plugins` 中引用。轨迹中出现 `harness.plugin` 事件即表示插件已生效。

第三种是加工具，分内置和外部两种。外部工具在 `harness.yaml` 顶层的 `external_mcp_servers` 声明，Profile 用 `mcp_tools` 引用，不需要写代码。内置工具在 `mcp_server/server.py` 添加 MCP 工具，在 `engine/tools.py` 注册 Schema 和 ToolProxy 校验规则，再在 Profile 的 `tools` 里开放。

### 15.4 改动范围与对应测试

| 改动范围 | 至少运行哪些 |
|---|---|
| `context/` 压缩逻辑 | L1 的 test_context 和 test_compactor，加 L3 |
| `harness/` 策略、门控、插件 | L1 的 test_harness 和 test_security，加 L3 |
| `providers/` 适配 | L1 的 test_providers 和 test_provider_enhancements，加 L4 |
| `engine/loop.py` 主循环 | L1 全量，加 L3 和 L4 |
| `mcp_server/sandbox.py` 沙箱与验证 | L1 的 test_security 和 test_tools_validation，加 L2 和 L3 |
| `api/main.py` 接口 | L1 加 L3，e2e 会调用全部接口 |
| 前端 | `tsc --noEmit`，再手动操作一遍 |

每类测试具体覆盖了什么见 15.5，部署环境实测过的安全与治理行为见 15.6。

### 15.5 单元测试覆盖了什么

`cd backend && pytest -q` 的 156 项测试全部使用假 Provider、假 Redis 和内存对象，不依赖数据库、模型或 Docker。覆盖范围包括：

- 上下文：分档裁剪、`naive` 对照、完整轮次回收后 tool_call 配对不变量、旧工具结果占位符清理、模型摘要压缩、旧 reasoning 清理、压缩前的记忆落盘提醒、运行态注入、预算取最小值、动态状态不污染 system 稳定前缀。
- Provider：OpenAI 兼容请求构造、工具调用解析、错误映射、超时、缺失 Key；Mock 计划与窗口溢出；YAML 环境变量插值；fallback 链；Anthropic 请求翻译（system 提升、tool_use 与 tool_result、并发 tool_result 合并、tool_choice、extended thinking）与 SSE 聚合；OpenAI 侧的 tool_choice、reasoning_effort、response_format；熔断跳过与冷却恢复；健康探测。
- 工具与安全：ToolProxy 的路径穿越、权限边界、超时钳制、快照回放、外部 MCP 路由；`search_code`、`workspace_diff`、`verify_task` 拒绝 symlink 逃逸；项目指令加载拒绝 symlink；memory 工具的路径穿越与 symlink 拒绝以及按开关暴露；日志脱敏；git 工作区克隆策略（默认禁 `file://`、ref 校验）；trace consumer 把畸形消息直接投递 DLQ。
- Harness：Profile 解析与「只能收紧不能放宽」的上限语义；权限规则引擎（allow、ask、deny 加 protected_paths）；危险命令升级审批；审批风险分级与预览；审批超时上限；Hook 决策语义（block、rewrite、优先级短路）与超时和错误隔离；外部插件白名单；Profile 绑定 Provider 和模型以及热加载；计划工具校验；循环守卫只计连续重复，交错的 read 和 edit 不会被误判。
- 记忆、Skills、子 Agent 与扩展：项目级记忆 scope；BM25 检索（标识符拆分、中文二元组、相关文档排序高于无关文档）；TTL 过滤与合并阈值；`memory` 配置归一化；Skills 索引导入与按需加载，未知资源、路径穿越和非 md 文件被拒绝；子 Agent 的独立上下文、只读工具限制、摘要截断和成本计入父 run；git baseline 与提交（包括禁用 hooks）；progress 往返与 clean-state 门控；角色解析、层级、强制模式与兼容模式。
- 执行与性能：增量检查点的编码、解码和全量回退；事件批量发送与 flush，多 run 共享发布器时按 run 分段分配 seq；MCP 连接池复用与过期回收；沙箱 ripgrep 优先与回退；流式增量合并（400 字符或 250 毫秒阈值、只走 SSE 不落 trace）与缓冲重置；`AGENTRUN_GIT_COMMIT` 服务端默认与单次覆盖；OpenTelemetry 的空操作与 InMemory span；Alembic 迁移可加载以及缺少 alembic 时的回退。
- 引擎主循环与上下文补充：`_run_step` 分派、审批暂停与 `_WaitApproval`、循环守卫、工具熔断、`_call_model` 可重试错误退避与 `ContextOverflowError` 强制深压缩重试、验证失败回灌与成功终结、`_maybe_model_compact` 只执行一次且异常不影响 run；force 深压缩更激进、摘要块有界且不进 system 前缀、记忆块只注入 optimized、分区前缀保护、截断不触碰 assistant/system、预算下限钳制。
- 契约与回归：`list_runs` 的 q 搜索、分页与总数量、项目头优先级、`overview` 项目过滤、trace 快照上限、取消路径的 `cost_usd`、内联任务同 ID 不同定义返回 409、未决审批决策辅助函数、危险命令正则只在命令词位置匹配。

### 15.6 已实测的关键安全与治理特性

以下行为均在部署环境中实测验证，环境为真实的 Docker、PostgreSQL、Redis 和 Kafka。

- Docker 沙箱隔离：容器内连接外网报 `Network is unreachable`；`sleep 5` 在 1 秒超时下被信号 137 强制终止；写 `/etc` 返回 `Read-only file system`；`NetworkMode=none`、512MB 内存、1 核、64 PID、`CapDrop=ALL`、`no-new-privileges` 均已确认；任务结束没有残留容器。
- 并发实验：4 个任务并发全部成功，Judge 4/4 完成。
- 死信队列：非法消息进入 `agentrun.runs.dlq`，不阻塞正常任务。
- 限流：Redis 加 Lua 滑窗正确拒绝了超出 RPM 和 TPM 的请求。
- Harness 治理：长期记忆写入、召回和停用；审批通过后恢复，拒绝后回灌；`update_plan` 计划持久化；重复工具调用被守卫拦截，最终以 `tool_loop` 失败。
- 可插拔 Harness：`coding_strict` Profile 无需在请求中写审批配置即可触发 `waiting_approval`，批准后从检查点恢复并通过验证；`coding_audit` Profile 加载示例插件，轨迹中产生 `harness.plugin`（run.start、tool.after、verification.finished、run.finish）；`read_only_analysis` Profile 把越权的 `edit_file` 以 `harness.policy_blocked` 拦截并回灌给模型，任务仍然收敛。
- Provider 适配：使用假 OpenAI 服务端完成端到端验证，包括 Bearer 鉴权、tools 下发、`reasoning_content` 多轮回传和 usage 落账。
- 真实模型（qwen4-35b-a3b）：工具循环修复了 `py-fix-001` 并通过隐藏单测；全量回放成功；`coding_strict` 审批门控自动批准后成功；职责分离返回 403；子 Agent 在隔离的只读循环里运行；3 个并发 run 独立完成；运行中的 run 可以取消；审批超时自动拒绝。

---

## 十六、代码阅读顺序与常见疑问

阅读源码可以从配置和入口开始，逐步深入到引擎内部；最后附上常见问题的解答。

### 16.1 推荐阅读顺序

1. `backend/agentrun/config.py` 和 `runtime_config.py`，先知道有哪些配置项和默认值。
2. `backend/agentrun/models.py`，了解 14 张表的数据结构。
3. `backend/agentrun/api/main.py` 的 `create_run`、`get_run_trace`、`approve_run`，这是对外的入口。
4. `backend/agentrun/worker/runner.py` 的 `process_run`，了解任务如何被领取和收尾。
5. `backend/agentrun/engine/loop.py` 的 `execute` 和 `_run_step`，先阅读主干，再阅读 `_call_model` 和 `_handle_tool_calls`。
6. `backend/agentrun/harness/runtime.py`，了解治理如何装配，再阅读 `policies.py` 和 `gates.py`。
7. `backend/agentrun/engine/tools.py`，了解工具如何校验、执行和录制快照。
8. `backend/agentrun/mcp_server/sandbox.py`，了解沙箱容器如何创建、验证如何运行。
9. `backend/agentrun/context/manager.py`，了解上下文如何裁剪。
10. `backend/agentrun/providers/openai_compat.py`，了解请求和响应如何转换。
11. `scripts/e2e_smoke.py`，它把上述环节串联起来，可以当作可执行的文档。

### 16.2 常见问题

**任务提交后没有立即返回结果**
提交是异步的。`POST /runs` 只负责落库和派发，实际执行在 Worker。可以轮询 `GET /runs/{id}`，或订阅 SSE 接口 `/runs/{id}/stream`。

**`waiting_approval` 状态长时间停留**
系统在等待人工决定。打开控制台的「审批中心」，或调用 `POST /runs/{id}/approve`。如果设置了 `approval.timeout_seconds`，到期后会自动拒绝并取消。

**同一任务重复提交是否会执行两次**
带同一个 `Idempotency-Key` 不会，会返回原来的 run，状态码 200，响应头包含 `Idempotent-Replayed: true`；更换 key 则视为新任务。

**`budget_exceeded` 后 resume，预算是否重置**
已消耗的 token 和成本不会重置。默认会放宽导致失败的上限：步数加 6，token 预算与时长各翻倍。可以在 resume 请求体中传 `config` 精确控制。

**模型声称已修复，状态仍为 `failed`**
还需要通过隐藏单测。最终答复不等于任务成功，`verification.result` 中可查看 `pytest` 的输出。

**回放是否产生费用**
`full` 模式不产生费用，LLM 响应、工具结果和验证结果全部使用录制内容；`tool_snapshot` 会调用模型，只复用工具结果。

**修改测试文件后验证仍然失败**
验证前会从可信基线恢复 `tests/`、`conftest.py`、`pytest.ini` 等受保护文件，并在 `verification.result.tampered_protected` 中记录被改动的文件。

**system prompt 中没有记忆和已改文件**
这是有意设计：它们放在上下文尾部的动态 `user` 消息中，system 前缀保持稳定以命中 prompt cache，见 7.3。

**不启动 Docker 能否运行单测**
可以，`pytest -q` 不依赖 Docker、数据库或模型。完整运行真实任务则需要 PostgreSQL、Redis、Kafka、mcp-server 和沙箱镜像。

**如何适配其他业务（例如数据分析 Agent）**
需要修改三处：工具集（在 `mcp_server/server.py` 修改或使用外部 MCP）、验证规则（修改 `sandbox.py` 的 `verify_task` 或关闭 `verification`）、Profile（在 `harness.yaml` 中新增）。引擎、调度、审批和记忆均可复用。

---

## 十七、技术选型：候选方案、取舍与面试表达

前面的章节说明系统如何运作，这一章换一个角度：每一处关键实现当时还有哪些做法、为什么最后选了这个、付出的代价是什么。技术面试里，面试官常常从"为什么不用 X"切入，确认候选人是否真的做过权衡，所以每个小节后面都附了一段可以直接口述的回答。它们按"约束 → 备选 → 决定 → 代价 → 验证"组织，不必逐字背，记住骨架即可。

先给一段项目级的开场，后面各小节的回答都可以接到这条主线上。

> **面试时这样讲（两分钟项目介绍）：**
> "AgentRun 是一个长周期 Agent 的异步执行引擎和 Harness 治理平台。一次任务提交后是一个 run，worker 异步执行，中间可以停下来等人工审批，也能取消、续跑或者按录制回放。核心循环本身不长，主要工作量在外围：上下文超限怎么压、工具怎么在沙箱里安全跑、任务挂了怎么从检查点恢复、模型反复调同一个工具怎么拦、Token 和通过率怎么统计、怎么做对照实验。最后我做了 50 道题的评测集，按 30 easy、15 medium、5 hard 分层，用真实模型跑过 naive 和 optimized 的对比。结果有点反直觉，optimized 通过率反而低了一点、Token 更高，我后来看 trace 找到了原因，这块如果感兴趣可以展开讲。"

### 17.1 整体架构：自研引擎，而不是 LangGraph 或 Temporal

约束很具体：任务可能跑十几分钟；工具要在容器里执行；中途可以取消、暂停等审批；进程重启后任务不能丢；还要能构造"只改一个变量"的对照实验。这些约束决定了架构不能只是一个 while 循环。

| 方案 | 能解决什么 | 局限 |
|---|---|---|
| FastAPI 后台任务 + while 循环 | 起步最快，代码量最少 | 生命周期和进程绑定，重启即丢；没有背压、并发控制和恢复语义；等审批只能一直占着资源 |
| LangGraph / 工作流编排 | 图式流程，节点和状态有框架管理 | 适合相对固定的图；Agent 的下一步由模型决定，并非静态 DAG；租约、幂等、检查点、沙箱、审批暂停这些治理仍需自建 |
| Temporal 这类持久化工作流 | 长事务、重试、恢复成熟 | 要单独维护集群、学习一套心智模型，对单机内部平台偏重；需要的只是"单任务可恢复" |
| 自研引擎 + Kafka 派发 + 状态机 + 检查点（当前选择） | 恢复和失败语义可控；策略可插拔；方便做对照实验 | 幂等、DLQ、trace 消费、租约这些基础设施需要自己写，测试量更大 |

当前实现是"小内核 + 可插拔外壳"：`engine/loop.py` 只做编排，取上下文、调模型、执行工具轮次、更新状态、存检查点、处理审批与验证；`harness/` 负责 Profile 加载、策略链、计划工具、Hook 和插件；Provider、ContextManager、ToolProxy、MemoryStore、Sandbox、持久化都是独立模块。做 naive 对照实验时，只需把 `context.strategy` 切成 `naive` 并关闭记忆和计划，引擎代码不用改。

代价是通用组件要自己踩坑：任务至少一次投递带来的重复消费，靠 Redis 租约加状态检查兜底；队列消息要自己补死信队列和重试计数。换来的是每一步的失败原因、状态迁移和恢复点都透明，出问题时能定位到具体环节。

> **面试时这样讲：**
> "一开始我也想过直接用 LangGraph，或者在 FastAPI 里起个后台任务。后来想清楚一件事：我要的不是把流程画成图，而是让一个能跑十几分钟的任务在服务端可靠地活着——能暂停、能取消、能恢复、还能重放。所以最后核心循环很短，只负责调模型、执行工具、存检查点，外面套一层 Harness 管上下文、审批、沙箱、记忆和观测。Kafka 负责派发，Postgres 存状态，Redis 做租约和限流。好处是每一层的失败语义都能控制，代价是幂等、死信队列这些基础设施得自己补，测试量也上来了。"

### 17.2 基础设施：Kafka + Redis + PostgreSQL 为什么都要有

选型时先问一个问题：**哪些数据丢了不能接受？** 任务状态、检查点、工具快照、审批结论、Token 账本、实验结果，这些丢了就查不清、恢复不了，所以都在 PostgreSQL，作为唯一真相源。Kafka 只做两件事：把 run 派给 worker，把 trace 事件异步写库；消费异常有重试和 DLQ。Redis 放的是可以丢、或者能从数据库重建的东西：幂等键、worker 租约锁、滑窗限流、取消标记、SSE 用的 Pub/Sub、事件序号。

| 方案 | 优点 | 为什么没选 / 局限 |
|---|---|---|
| 只用 PostgreSQL（任务表 + 轮询） | 单一存储，事务一致，部署简单 | 多 worker 抢任务要自己做锁和通知；轮询有延迟和空转；消费位点、DLQ、重放语义都要自己造 |
| 只用 Redis 队列 | 延迟低，实现快 | 持久化和审计偏弱；任务历史、轨迹查询不方便；内存成本随数据增长 |
| Celery / RQ | 生态成熟 | worker 的抽象偏"执行一个任务函数"，和"每一步心跳、可以挂起等审批、随时取消"的模型对不上；结果后端又是一套状态，容易和数据库不一致 |
| PostgreSQL + Redis + Kafka（当前选择） | 真相源、瞬时协调、派发与事件流各司其职 | 组件多，部署和排障成本升高；要处理至少一次投递、重复消费和 DLQ |

一条边界规则贯穿整个系统：PostgreSQL 是最后的裁判；Kafka 消息可能重复，消费到重复消息时先看数据库中的状态和租约，终态或别人正在跑就直接跳过；Redis 的锁和缓存丢了可以重建，最多多做一次检查。这条规则比具体用哪个组件更重要。

> **面试时这样讲：**
> "选型时我先问的是，什么东西丢了不能接受。任务状态、检查点、轨迹、审批结论、Token 账本丢了就查不清，所以都放 Postgres，作为唯一真相源；Kafka 只做派发和 trace 事件异步落库，消费失败有 DLQ；Redis 放幂等键、租约锁、滑窗限流、取消标记、SSE 的 Pub/Sub 这些瞬时状态。也考虑过 Celery，但它的 worker 抽象和'每一步心跳、能挂起等审批'的模型不太贴，结果后端又会多一套状态。多组件的代价是部署和排障麻烦一些，我的兜底原则是：Redis 丢了能重建，Kafka 重复了靠租约和状态检查跳过，数据库才是最终裁判。"

### 17.3 检查点：增量消息 + 结构化运行态

长任务会遇到进程挂掉、需要续跑、等待审批的场景，检查点为这些准备。检查点怎么存，差别很大。

| 方案 | 优点 | 问题 |
|---|---|---|
| 每步全量快照（state JSON，含完整 messages） | 实现最直接，恢复读最新一条即可 | 消息列表线性增长，工具输出大，单条检查点会越来越大，写放大严重 |
| 纯事件溯源（只存事件，恢复时从头重放） | 审计完整，可重建任意时刻 | 每次恢复都要重放全部事件；LLM 响应和工具结果体量大，读路径慢且复杂 |
| 增量消息 + 结构化状态（当前选择） | messages 只存新增部分；运行态字段小而全；读取时基表拼回 | 依赖"消息只追加"的不变式，需要单测覆盖；前缀对不上时要退回全量 |

实现上分两部分。**消息增量**：保存时把当前 messages 与上一检查点的 messages 做前缀比较，只有前者是后者的超集时才只存新增的 delta，并记录 `base_step` 和 `count`，否则退回存全量；读取时按检查点链逐级拼回。**结构化运行态**（`RunState`）：步数、计划、已修改文件、文件变更摘要、最近命令、上次验证结果与失败次数、工具调用日志、待审批信息独立存一份小 JSON，恢复后渲染进尾部动态消息（见 7.3），模型不需要从历史里"回忆"自己改过什么。

几个刻意的设计：

- **工具快照、trace、Token 账本各存各的**。`tool_snapshots` 是回放依据，参数和结果必须强配对，由 worker 同步事务写；`trace_events` 是观测流水，走 Kafka 异步批量落库；`token_ledger` 按每次 LLM 调用一行，方便聚合成本。
- **审批是状态机暂停，而不是 worker 干等**。命中审批时把 assistant 消息和 `pending_approval`（整轮 tool_calls、受控 id、风险等级、预览）写进检查点，run 置为 `waiting_approval`，本次执行结束并释放租约。审批接口写 `run_approvals`，所有受控调用都有决定后把 run 置回 `queued` 重新派发；引擎加载检查点后发现 `pending_approval`，直接执行批准的工具、给被拒绝的调用回灌 `approval_rejected`，再 `step + 1` 继续，不会重新调一次 LLM。
- **续跑会放宽限制**：`resume_count` 增加，默认把导致失败的上限放宽（`max_steps + 6`、Token 预算与时长乘以 2），调用方也可以显式覆盖。
- **等待审批时取消再续跑**：早期实现会把检查点里的 `pending_approval` 原样留着，续跑时引擎又发现未决审批，结果卡回 `waiting_approval`。后来改成续跑前把未决受控调用自动记成 `rejected`，让模型拿到明确结果后换思路。

有一条必须小心的不变式：OpenAI 协议要求 assistant 的 `tool_calls` 和后面的 `tool` 消息成对出现，上下文压缩、检查点解码、回放都要保证不产生"孤儿 tool 消息"，并有单测覆盖。

> **面试时这样讲：**
> "检查点我考虑过每步全量存，也考虑过事件溯源。全量存的问题是消息列表线性涨、工具输出又大，写放大很厉害；事件溯源恢复时要把所有 LLM 调用和工具结果重放一遍，太重。最后折中是消息增量存、运行态结构化单独存：messages 只追加 diff，恢复时基表拼回来；运行态是一份很小的 JSON，记着改过哪些文件、上次测试错在哪、计划走到哪一步，恢复后注入到尾部动态消息里。比较绕的是审批：我做成状态机暂停，不占 worker；审批结果落库后重新入队，恢复时直接执行那一轮工具，不会重新调模型。这部分我踩过坑，比如取消后再续跑会重新卡回等待审批，后来是在续跑前把未决调用自动记成 rejected 修掉的。"

### 17.4 工具层：MCP + ToolProxy，以及为什么不用 RAG 选工具

工具层最终是三层，而不是在引擎里直接调函数：模型只有工具 schema，引擎侧有一层 ToolProxy 做校验与治理，再往下才是 MCP Server 和 Docker 沙箱。

| 方案 | 优点 | 问题 |
|---|---|---|
| 引擎里直接调本地函数 | 最快，代码最少 | 执行、校验、权限、快照、审批全部混进 loop；加外部工具要改引擎 |
| 独立 HTTP 服务 + 自定义 RPC | 服务解耦 | 协议、schema 发现、错误格式都要自己定义和维护 |
| MCP + 自建 ToolProxy（当前选择） | 用现成标准协议，工具服务独立进程，可接外部 MCP | MCP 本身不带审批、配额、快照等治理语义，需要代理层补齐；SDK 版本兼容要小心（1.x 与 2.x API 不同，最后固定在 1.30） |

ToolProxy 补的是 MCP 没有的那层治理：逐个工具校验必填项、类型、长度和取值范围，不合法直接返回 `validation_error` 而不进沙箱；`read_file`、`edit_file`、`search_code` 的路径必须落在 `/workspace` 内，拒绝 `..` 穿越和 symlink 逃逸；`run_command` 匹配危险命令模式（`sudo`、`curl`、`docker`、`rm -rf /`、`pip install` 等），在 coding Profile 里命中后升级为人工审批，ToolProxy 里还保留一层 deny-list 作为纵深防御；工具异常、超时归一化为 `is_error` / `infra_error`，输出截断（默认 20k 字符），快照同步录制。

**为什么不用 RAG 动态选工具。** 这个项目暴露给模型的工具就四五个（`search_code`、`read_file`、`edit_file`、`run_command`，加上内置的 `update_plan`、可选的 `memory`、`spawn_agent`、`skill`），schema 固定，全部放进 prompt 的 tool 列表最稳，对 prompt cache 也友好。RAG 选工具适合"工具几十上百个、按需发现"的平台；在这个规模下，检索错一次就是调错工具，调试和评测都更麻烦。扩展路径是留着的：`tool_registry.py` 支持外部 MCP 联邦（`mcp__server__tool`），Profile 用 `mcp_tools` 白名单控制暴露范围，以后工具多了可以在 ToolProxy 前加检索层。

同轮多个工具按风险处理：同一条 assistant 消息里的多个只读工具用 `asyncio.gather` 并发，结果按原顺序记录；写工具和 `run_command` 串行；循环守卫对"工具名 + 归一化参数"签名，最近 12 条里出现 3 次就拦截，累计拦截 3 次判 `tool_loop`；连续 5 次 `infra_error` 触发熔断并判 `circuit_breaker`；需要探索时主 Agent 可以调 `spawn_agent`，子 Agent 用独立短预算（默认 4 步）跑完只回传结论。

> **面试时这样讲（工具编排为什么不用 RAG）：**
> "工具编排我没有用 RAG 去动态挑工具。原因很简单：这个 Agent 能用的工具就四五个，schema 固定，直接全量放进 prompt 比检索更稳，还能利用 prompt cache；RAG 选工具适合工具几十上百个的平台，但检索错一次就是调错工具，调试也更难。我的分层是：模型只看到工具 schema，引擎这边有一层 ToolProxy 做参数校验、路径边界、危险命令策略、审批判断、输出截断和快照录制，再往下才是 MCP Server 和 Docker 沙箱。只读工具同一轮可以并行，写操作串行；另外有循环守卫和基础设施熔断兜底，一个签名最近 12 次里出现 3 次就拦，连续 5 次基础设施错误就熔断。"

### 17.5 沙箱：为什么是 Docker，以及安全边界

模型会生成命令，命令不可信。沙箱要保证一条 `rm -rf` 不影响宿主机或其他任务、数据带不出去，同时限制 CPU、内存、进程数、执行时长和输出长度。

| 方案 | 隔离强度 | 代价 / 为什么没选 |
|---|---|---|
| 进程内 exec / 同进程 subprocess | 基本没有 | 文件系统、网络、环境变量全共享，只适合明确可信的脚本 |
| 宿主机子进程 + rlimit / chroot | 中等偏弱 | 网络与挂载隔离依赖宿主配置，容易有遗漏；跨平台差 |
| Docker 容器（当前选择） | 中等（namespace + cgroup + capabilities） | 与宿主共享内核；Docker socket 本身是高权限入口，是已知信任边界 |
| Firecracker / gVisor / Kata 等 microVM | 强 | 隔离最好，但本地单机部署的运维成本、镜像管理和启动开销都更高 |
| 远程沙箱（E2B 等） | 强（对宿主而言） | 数据要出内网，依赖第三方可用性，成本和合规另说 |

Docker 在隔离强度、运维成本和可控性之间最平衡。具体约束：`network_disabled` 禁网；根文件系统只读；`cap_drop: ALL`、`no-new-privileges`；Cgroup 限制内存、CPU、PID；命令外套 `timeout -s KILL`，输出用 `tail -c` 截断，退出码 137 且耗时接近阈值判 `timed_out`；任务结束清理容器。mcp-server 用挂载的 Docker socket 创建兄弟容器，它传给 Docker API 的挂载路径由宿主机解析，所以数据目录在宿主机和所有容器里约定为同一个绝对路径（如 `/opt/agentrun/data`）。

验证阶段是另一层防护，防的是"模型改测试"：把工作区复制到一次性验证目录并剥掉 symlink；从可信基线恢复 `conftest.py`、`pytest.ini`、`tox.ini`、`setup.cfg`、`pyproject.toml`、`sitecustomize.py` 等受保护文件，注入隐藏测试；受保护文件被改或删会记录到 `tampered_protected`；在全新禁网容器里跑 `pytest -q`，退出码 0 才算通过，失败则把报错尾部回灌给模型继续修。

安全边界不回避：Docker 和宿主共享内核，挂载 Docker socket 意味着 mcp-server 是高权限组件；当前定位是单机内部平台，多租户环境需要换 rootless Docker、Kubernetes 每任务 Pod 加网络策略，或者远端沙箱。这些限制写在第十九章。

> **面试时这样讲：**
> "沙箱我选 Docker，不是因为它最安全，而是它在隔离强度、运维成本和可控性之间最平衡。进程内 exec 直接排除，模型一条 rm -rf 就够呛；Firecracker 这类 microVM 隔离最好，但本地部署和镜像管理太重；远程沙箱省事，但数据要出内网。Docker 这边我可以关网络、只读根文件系统、drop 掉全部 capability、限制 CPU/内存/PID、超时强杀；验证时换一个干净容器，恢复 conftest 这些受保护文件和隐藏测试，还会检测有没有被改过。它的边界我也很清楚：共享内核，而且用了 Docker socket，生产多租户应该上 rootless 或每租户独立节点，这一点我在文档里写明了。"

### 17.6 上下文：自研分层压缩，token 为什么用估算

上下文有几个硬约束：不同模型的窗口不同（32K、64K、128K 都有），必须按请求做硬预算；工具输出经常很大，但有用的报错集中在头尾；压缩不能破坏 tool_calls 与 tool 消息的配对；压完后模型不能忘了"改过什么、上次为什么失败、计划到哪一步"。

| 方案 | 优点 | 问题 |
|---|---|---|
| 超限就从最早的消息开始丢 | 实现最简单 | 会拆散工具调用和结果，直接让请求 400；还会丢掉最开头的任务描述 |
| tiktoken 精确计数 + 截断 | 计数准确 | 接了好几种模型，tokenizer 各不相同，tiktoken 只覆盖 OpenAI 系；多了依赖，估算误差其实可以用预留输出 tokens 吸收 |
| LangChain 之类现成的 memory/compaction | 不用自己写 | 黑盒，很难保证配对不变式和各家协议细节；摘要往往还要外加一次 LLM 调用 |
| 自研五阶段 + 结构化运行态（当前选择） | 每一步可单测；配对不变式可控；状态不依赖摘要 | 代码量不小，参数需要调；估算不是精确值 |

预算是 `min(context.max_context_tokens（默认 24000）, profile.context_window - reserve_output_tokens（默认 2048）)`，下限 512。token 估算器无第三方依赖，按 ASCII 约 4 字符/token、中文约 1 字符/token，再计每条消息的帧开销；`context.built` 事件记录压缩前后的 token 和预算值。五阶段压缩（分组、分档裁剪、清理旧结果与旧 reasoning、整组回收成摘要、硬截断与 `ContextOverflowError` 时的强制深压缩重试）的细节见 7.2。

两个容易忽略的点：所有压缩都作用在克隆消息上，不改 canonical 的 `state.messages`；运行态、记忆、摘要等易变块放在尾部的一条动态 user 消息里，system 前缀保持字节稳定以命中 prompt cache（见 7.3）。另外有一个默认关闭的模型摘要压缩（`enable_model_compaction=false`），它会多发一次 LLM 请求，当前任务大多在 12 步以内，规则摘要已够用，留给长任务再开。

> **面试时这样讲：**
> "上下文一开始我想过直接截断，或者用 tiktoken 精确数 token。截断的问题是会破坏 assistant 的 tool_calls 跟 tool 消息的配对，协议直接报错，还会把任务描述丢掉；tiktoken 的问题是接了好几种模型，tokenizer 统一不了。最后自己写了五阶段：保护 system 和第一条 user，按轮次分组；工具输出超长保留头尾压缩；旧结果清掉；还不够就整组回收，压成 600 token 以内的摘要；最后才硬截断。如果 provider 真报上下文超限，就强制再深压缩一次重试。真正保证模型不'失忆'的其实不是摘要，而是检查点里的结构化状态——改过哪些文件、上次测试错在哪、计划到哪一步，这些每次都会重新注入。压缩有个铁律：tool_calls 和 tool 结果必须成对，不能出现孤儿消息。"

### 17.7 长期记忆：为什么先不上向量数据库

这是选型里被问得最多的一块，也最容易想当然地说"用向量数据库"。把场景拆开算过之后，结论是**当前阶段先不上向量库**，但迁移路径留好了。

#### 先看场景

- **规模小**：长期记忆按 `project_id + scope`（类别 / 任务 / 全局）隔离，早期只有几十到几百条，候选池上限先卡在 200 条。
- **词面信号强**：内容主要是任务 ID、函数名、错误类型、失败原因、diff 片段，例如 `parse_duration`、`step_limit`、`test_failed`，BM25 的命中准确率很高。
- **要可解释、可治理**：每条记忆有置信度、命中次数、来源 run 和生命周期审计（created / merged / reactivated / deactivated / expired），要能人工停用，还要塞进 350 token 的注入预算。
- **不想让主链路依赖外部服务**：如果注入前要实时调 embedding，embedding 服务抖动就会拖慢甚至阻塞所有任务。

#### 方案对比

| 方案 | 适合的场景 | 为什么不是现在的选择 |
|---|---|---|
| 全量塞进 prompt | 几十条以内 | 预算先爆；无关经验变成干扰，还可能"记忆污染" |
| 关键词/结构化混合打分（BM25 + 置信度 + 作用域 + 命中次数） | 几百到几千条、关键词明确的领域 | 语义泛化弱，"意思相近但用词完全不同"的召回不行 |
| pgvector（Postgres 扩展） | 已在 Postgres、十万到百万级向量，需要和事务/过滤一起用 | 需要 embedding 模型和额外调用；HNSW 索引有内存开销；当前规模暂时用不上 |
| Milvus | 千万到亿级向量、专用向量检索 | 组件重（依赖 etcd、对象存储等），单机项目属于过度设计 |
| Qdrant | 中大规模、过滤强、单独部署向量服务 | 多一个服务要运维；同样依赖 embedding；不如 pgvector 省事 |
| Chroma | 本地原型、快速验证 | 生产持久化、并发和运维能力偏弱 |
| Elasticsearch / OpenSearch | 已有 ES 集群，需要全文 + 向量混合 | 重；和 Postgres 职责重复，单机项目不值当 |

#### 现在的做法

写入只在任务终态后发生，门槛卡得很死：成功经验必须 `status == "succeeded"` 且 `verification_passed == True`（置信度 0.8）；失败教训只写任务级失败（`test_failed`、`step_limit`、`context_overflow`、`tool_loop`、`circuit_breaker`，置信度 0.55）；沙箱错误、鉴权错误这类基础设施错误不写，避免把环境噪声当成经验。去重按 `sha256(scope|kind|规范化内容)` 做唯一键；同 scope、同 kind 且 Jaccard 相似度达到 `merge_threshold`（默认 0.8）的合并而不是新增；`ttl_days > 0` 时写过期时间；每次生命周期动作写 `memory_audit`。

召回时取当前 scope 和 global 中 active 且置信度 ≥ 0.5 的候选（最多 200 条），用纯 Python 的 Okapi BM25 对 content 和 keywords 打分，再加上 `confidence * 0.6`、`min(hit_count, 5) * 0.05`、同 scope 加 0.4、同任务加 0.25，取前 3 条，按 350 token 预算拼成 `[Long-term memory ...]` 块注入。注入只发生在 optimized，naive 不注入；注入块里写明"记忆可能过时，只在相关时参考，必须用工具验证"，最终裁决永远是隐藏单测。模型也可以通过 `memory` 工具主动操作 `/memories`，同样受 scope 与预算约束并留审计。

#### 什么时候换成向量检索

会看三个信号：记忆条目超过几千到几万；出现"换一个说法就搜不到"的案例；需要跨项目复用通用经验。真到那一步的优先级是：先用 **pgvector + BM25 混合检索**，用 RRF 融合两路分数，继续复用 Postgres 的事务和 `project_id` / `scope` 过滤，不新增组件；规模到千万级或需要专门 ANN 调参、多租户隔离时，再考虑 Qdrant 或 Milvus；Elasticsearch 只有本来就有 ES 集群才值得。embedding 离线批量算好写库，不让主链路实时依赖 embedding 服务。

这也是"为什么选其中一种"的真实思路：不是 Milvus 不好，而是当前数据量、团队规模和运维预算下，pgvector 的性价比最高，同时知道它什么时候会不够用、下一步换什么。

> **面试时这样讲（向量数据库和记忆设计）：**
> "记忆这块我一开始也看了一圈向量数据库，pgvector、Milvus、Qdrant 都考虑过。后来把场景摊开算：记忆是按项目和类别隔离的，早期只有几十到几百条，内容主要是函数名、错误类型、任务 ID 这类关键词；检索要可解释、能人工停用，还要塞进 350 token 的预算。这个阶段上 embedding，每次写入和检索都要多调一个模型，延迟和成本上去了，换来的语义召回收益不明显。所以我先做了很薄的混合打分——BM25、置信度、命中次数、作用域加权，加写入白名单、去重、合并、TTL 和审计；只有验证通过的任务才写成功经验，失败只写任务级失败，基础设施错误不写。
>
> 如果以后记忆涨到几万条，或者发现换个说法就搜不到，我会迁到 pgvector 做 BM25 加向量的混合检索，而不是上 Milvus——因为主库已经是 Postgres，多一个扩展就能过滤和事务，不用再维护一个集群。真到千万级或者多租户再考虑独立向量库。这也是我选型的一般习惯：先看数据规模和查询模式，再看运维成本，不为了'用上新技术'而上。"

### 17.8 模型接入：薄适配层，不直接套 LiteLLM

项目要接的不止一家模型：本地跑的是 qwen4-35b-a3b，经宿主机的 LiteLLM 网关暴露成 OpenAI 风格接口；配置里另外支持 DeepSeek、GLM、Qwen、vLLM、Ollama 等 OpenAI 兼容端点、自定义端点（`base_url`、`chat_path`、`headers`、`extra_body`）和 Anthropic 协议。不同家的差异比想象中多：DeepSeek 推理模式多一个 `reasoning_content` 字段，GLM 的流式 tool_calls 是分片拼起来的，有的 `usage` 在流式响应最后才出现。

| 方案 | 优点 | 问题 |
|---|---|---|
| 直接用 openai SDK，改 `base_url` 切端点 | 最简单，零抽象 | 各家字段和流式差异散落在业务代码里；没有限流、熔断、健康状态 |
| 引入 LiteLLM 库或自起 LiteLLM 网关 | provider 覆盖广，协议适配省事 | 线上本来就有宿主机的 LiteLLM 网关，项目内再套一层排障要查两层黑盒；按项目维度的限流、成本记账、错误分类仍要自己写 |
| 自建薄适配层 + ProviderChain（当前选择） | 请求、响应、错误模型统一，引擎只按错误类型决策；流式、限流、熔断、记账都能按项目维度做 | 新接一家要自己写适配器和测试；协议更新要跟进 |

几个实现点：错误统一归一化为 `RateLimitError`（带 `retry_after`）、`ServerError`、`AuthError`、`ContextOverflowError`，引擎只认这几种——可重试的指数退避（最多重试 2 次，共 3 次尝试），上下文超限先深压缩重试一次，鉴权错误直接失败；限流用 Redis + Lua 滑动窗口同时管 RPM 和 TPM，检查与预占原子完成，多 worker 共享额度，调用前按估算 prompt tokens 预占、响应后按真实 usage 调整，额度不够最多等 30 秒；`ProviderChain` 支持主备切换，健康状态按 provider 维护熔断器，`/providers/health` 可看状态并带 `probe=true` 主动探测；每次调用写一行 `token_ledger`，按单价算 `cost_usd`。测试侧有 `scripts/fake_openai_server.py` 模拟正常、计划、循环与限流重试场景，不依赖真实 Key。

> **面试时这样讲：**
> "模型接入我没直接用 LiteLLM，也没在各处散着写 SDK 调用。主要是我们线上本来就有一个 LiteLLM 网关，项目里再套一层会让排障多一层黑盒；而且我要的错误分类、重试、熔断、按项目的限流、成本记账，这些就算用了 LiteLLM 也得自己写。所以就写了一个很薄的 Provider 层：OpenAI 兼容协议一个实现，Anthropic 一个实现，统一成 ChatRequest / ChatResponse 和几种错误类型；限流是 Redis Lua 滑窗，同时卡 RPM 和 TPM；熔断和健康探测按 provider 维度做。好处是 DeepSeek 的 reasoning_content、GLM 的流式 tool_calls 这些差异都收在适配器里，引擎层只按错误类型做决策——可重试的退避重试，上下文超限就先压缩，鉴权错误直接失败。"

### 17.9 Harness 治理：Profile、Policy 链与 Hook

治理逻辑最初写死在 `loop.py` 里：if profile == "coding_strict" 就审批，开了记忆就注入。后来要支持只读分析、审计插件、任务级覆盖，也希望第三方能加规则，这种写法很快不可维护。

| 方案 | 优点 | 问题 |
|---|---|---|
| loop 里 if/else 写死策略 | 起步最快，没有抽象成本 | 策略散落，没法单独测；加规则要改引擎源码；不同 Profile 的差异靠人记 |
| 引入 OPA / CEL 规则引擎 | 表达力强，配置化程度高 | 多一门规则语言和一个服务依赖，对四个 Profile 的规模过重 |
| Profile + Policy 链 + Hook（当前选择） | 能力上限声明式（YAML），策略是可单测的 Python 类，插件挂生命周期事件 | 多了一层抽象，需要文档和示例；复杂策略仍需写 Python |

`config/harness.yaml` 内置四个 Profile：`coding`（默认，四工具 + 计划 + 验证 + 记忆 + 子 Agent + Skills）、`coding_strict`（`edit_file`、`run_command` 需审批，受保护路径不可改）、`coding_audit`（加载审计插件，发 `harness.plugin` 事件）、`read_only_analysis`（只读工具，关闭验证和记忆）。请求可以显式覆盖某些 section，但**不能超过 Profile 的上限**（调用方可以收紧，不能放宽）；`harness.yaml` 修改时间变化触发热加载。

执行前每个工具调用过一次策略链（`WhitelistPolicy`、`PermissionPolicy`、`ApprovalPolicy`、`LoopGuardPolicy`、`ParallelismPolicy`）：不在白名单的拦截并回灌 `tool_not_allowed`；受保护路径 deny，危险命令升级审批；需审批的整轮暂停；重复调用被守卫拦；只读工具允许并行。Hook 是另一条扩展线：`HookBus` 有 11 个生命周期事件，插件用 `module:register` 注册，单个 hook 5 秒超时、错误隔离，支持优先级和短路，插件名单有白名单。

计划工具 `update_plan` 由引擎内置拦截，不走 MCP、不进沙箱——计划是控制面状态，而不是工作区副作用，需要和检查点、`plan.updated` 事件、`run.result.plan` 一起更新，走沙箱还多一次容器往返。审批做成状态机暂停（见 17.3）；职责分离开启时，审批人不能等于提交人，匿名不放行，之前判断里排除了 `anonymous` 导致不带 Actor 头可以绕过，后来改成 fail-closed。角色模型是网关透传的请求头（`X-AgentRun-Roles` 等）加四个角色（requester、approver、admin、viewer，带层级），开启 `AGENTRUN_AUTH_REQUIRE_ROLES` 后缺角色拒绝写操作；没有自建账号体系，因为鉴权本来就在 SSO/OAuth 网关，企业接入时可换成 OIDC/JWT 验签并复用角色模型。

> **面试时这样讲：**
> "Harness 这层我踩过一个坑：最开始策略都写在 loop 里，if profile 等于 coding_strict 就审批。后来要加审计插件、只读分析、任务级覆盖，代码很快就乱了，也没法单独测。后来改成 Profile 加 Policy 链加 Hook：Profile 用 YAML 声明能力上限，比如工具白名单、审批、记忆、计划开不开，请求可以收紧但不能超过上限；策略是一组实现同一个协议的类，白名单、权限、审批、循环守卫、并行度；Hook 是生命周期事件，插件可以注册，每个调用有 5 秒超时，异常不会把主流程打挂。审批我专门做成了状态机暂停，而不是在 worker 里等——任务可能等几个小时，不能占着 worker；审批结果落库后重新入队，恢复时直接执行或拒绝那一轮工具，不会重新调一次 LLM。职责分离这块也踩过坑，匿名审批人以前能绕过，现在改成 fail-closed 了。"

### 17.10 观测：SSE 直播与 Kafka 账本为什么分开

系统里和"事件"有关的存储有四类，用途不同，混在一起会很别扭。

| 数据 | 写入方式 | 用途 |
|---|---|---|
| `trace_events` | Worker 发 Kafka，trace consumer 异步批量幂等入库 | 全链路观测、时间线、问题排查 |
| `tool_snapshots` | Worker 同步事务写 | 回放的依据：参数与结果必须强配对 |
| `token_ledger` | 每次 LLM 调用写一行 | 成本核算，按调用聚合 |
| `runs` 汇总列 | 状态迁移时更新 | 列表、筛选、排序、总览统计 |

前端实时性使用 SSE，源头是 Redis Pub/Sub 而不是数据库：Worker 发事件到频道，API 的 SSE 接口订阅并推给浏览器。Pub/Sub 不持久，丢消息可以接受——连接建立时先从数据库查一份快照发下去，之后增量事件按 `event_id` 去重，断线重连再拿一次快照补齐；前端做指数退避重连（1s → 2s → 4s…上限 30s），SSE 不可用时降级到 `usePolling`，页面隐藏时暂停轮询。不直接轮询数据库，是因为任务多时查询压力和延迟都高；不用 WebSocket，是因为这里只有服务端到客户端的单向推送，SSE 过 nginx 更简单，还自带重连语义。`/trace` 默认上限 2000 条，`has_more` 会真的多查一条来确认（早期用 `len(events) >= limit` 判断，正好等于 limit 时会误报）。trace payload 里敏感字段会脱敏后发布。`/metrics` 输出 Prometheus 文本指标，OpenTelemetry 可选开启，仓库里没有带一整套 Prometheus + Grafana，单机项目先把接口留好。

> **面试时这样讲：**
> "事件这块我分了两条路：一条是实时展示，用 SSE，源是 Redis 的 Pub/Sub，连接建立先发一份数据库快照，之后按 event_id 去重增量，断线指数退避重连，再不行用轮询兜底；另一条是持久化，Worker 往 Kafka 发，独立消费组批量幂等写进 trace_events，失败进 DLQ。为什么不直接轮询数据库？延迟高、数据库压力也大；为什么不用 WebSocket？这里只需要服务端单向推，SSE 过 nginx 更省事。另外工具快照和 Token 账本我没混进 trace 里——快照是回放的依据，必须强配对同步写；账本按 LLM 调用一行，方便算成本。用途不同的数据分开放，排查的时候才不会互相干扰。"

### 17.11 评测：自建 benchmark、难度分层与一次负结果

SWE-bench 的形式很合适——仓库快照、issue、隐藏测试、pass@1——但直接用原版有几个现实问题：真实仓库镜像体积大，跑一次要装依赖、起容器，时间和费用都高；公开数据集的修复方案在网上能搜到，有污染风险；日常回归还需要一个离线、确定、几分钟能跑完的集合。因此按同样的组织方式自建了 50 道小题：`repo/` 是 Agent 能看到的仓库快照（带 bug），`tests/` 是隐藏测试（验证时注入全新容器），`meta.json` 放 issue、分类、难度、`fail_to_pass` 和确定性的 `mock_plan`。构建脚本做双向校验：初始仓库必须让隐藏测试失败，按 `mock_plan` 重放修复后必须全部通过；`build_tasks.py` 生成 30 道 easy（6 类单文件缺陷 × 5 变体），`build_advanced_tasks.py` 生成 15 道 medium（2–3 个模块的交互约束）和 5 道 hard（LRU+TTL、拓扑排序、谓词表达式、补丁引擎、路由匹配）。

**为什么最后是 30 / 15 / 5。** 最早 50 题全是 easy 的单文件小题，第一次用真实模型跑对照时两组都是 50/50，通过率毫无区分度，测到的只是噪声。后来把题重做成三档，总数保持 50，ID 仍是 `py-fix-001..050`。难度靠的不是代码行数，而是"需要同时满足的约束数量"和"边界情况是否猜得到"：medium 通常两个模块互相牵连，改对一个、漏了另一个就过不了；hard 没有现成模板，模型得自己组织状态和顺序。回放有两种模式：`full` 用录制好的 LLM 响应、工具快照和验证结果，完全离线复现；`tool_snapshot` 用实时 LLM，但工具与验证结果用录制快照，适合比较同一工具结果下换模型或改 prompt 的差异。

**最近一次真实模型对照（2026-12-22，qwen4-35b-a3b，`max_steps=12`，两组各 50 题，关闭 Judge）：**

| 指标 | naive（naive 上下文、关记忆/计划） | optimized（默认 coding Profile） |
|---|---|---|
| 通过率 | 44/50（88.0%） | 42/50（84.0%） |
| 平均 Token（全部 50 题，平台汇总口径） | 16,239 | 22,369（+37.7%） |
| 平均耗时（全部 50 题） | 43.2s | 56.2s（+30.0%） |
| 平均 Token（仅通过任务） | 12,536 | 15,583（+24.3%） |
| 平均耗时（仅通过任务） | 31.2s | 33.4s（+7.1%） |
| easy / medium / hard | 30/30 · 13/15 · 1/5 | 30/30 · 11/15 · 1/5 |
| 失败构成 | test_failed 3、step_limit 2、llm_error 1 | step_limit 5、test_failed 2、llm_error 1 |

两个口径的差别在于分母：平台 summary 的平均值按全部完成任务算，失败任务通常跑满步数、Token 更高；只统计通过任务则是另一组数。两种口径下 optimized 都更贵。

原因可以从 trace 和统计里看到：optimized 写入了 49 条长期记忆，31 个 run 召回了记忆；`plan.updated` 和 `context.compacted` 都是 0——模型没有调用 `update_plan`，12 步以内也没有触发上下文压缩。optimized 多出的失败几乎都是 `step_limit`（5 对 2）：多了记忆和更详细的提示词后，模型先 `find` 仓库、再读一遍文件、还想写临时脚本验证，12 步用完时还在写脚本。两条 `llm_error` 都是模型输出的 tool call 参数 JSON 解析失败、重试 3 次仍失败，不是网关问题。

这个结果说明三件事：基准题太简单，测到的是噪声；Harness 的能力不是免费的，记忆注入和更长的提示词会改变模型行为、推高 Token、占用步数预算；上下文压缩这类"保命能力"在小任务上没机会被检验，需要构造真正会超限的长上下文。下一步要验证的假设也很具体：把两组 `max_steps` 提到 20 或 24 再跑一轮；做"只关记忆"的消融，分清是记忆还是提示词的影响；用更大仓库或把上下文窗口压到 8K，真正触发截断后再比较上下文策略。

> **面试时这样讲：**
> "评测这块我最大的收获其实是一个负结果。最早 50 道题全是 easy 的合成题，真实模型两组都 100% 通过，对照完全没有区分度。我后来把题重做成 30 easy、15 medium、5 hard。重跑之后 naive 过了 44/50，optimized 反而 42/50，token 还多了三成多（全量口径 +37.7%）。我去看 trace，发现 optimized 启用了记忆和更丰富的提示词，模型会多做探索和验证，在同样 12 步上限下更容易 step_limit；而上下文压缩一次都没触发。这个结果挺打脸的，但它让我确认了两件事：功能更多不等于效果更好，指标必须实测；基准题太简单，你测到的只是噪声。所以面试里我会主动讲这个负结果，因为它比背一个好看的指标更能说明我怎么看问题，也能顺带讲清楚下一步怎么设计实验去验证——比如提高步数上限、做记忆消融、或者构造真正会撑爆上下文的任务。"

### 17.12 前端与数据层：够用即可

前端没有用 Next.js，也没有引入组件库和图表库。这是个内部观测控制台，页面不到十个，没有 SEO 和 SSR 需求，Vite + React + TypeScript + React Router 足够；图表只有状态分布和近七日趋势两个，用 SVG 画环图、CSS 画柱状图，比引图表库省体积。交互上，实时轨迹用 SSE 快照加增量、`event_id` 去重，终态任务不再建立 SSE 连接，断线指数退避重连并用轮询兜底；身份和项目放在侧边栏可折叠面板，请求自动带角色、Actor、项目头；取消任务、停用记忆用自绘确认框；导航图标换成内联 SVG，表格行支持键盘聚焦；顶层 ErrorBoundary 防止单页异常导致整页白屏。部署上踩过一个坑：nginx 会把 upstream 域名解析结果缓存成启动时的容器 IP，api 容器重建换 IP 后 8080 反代开始 502，改成 `resolver 127.0.0.11` 加变量 `proxy_pass` 动态解析才彻底好。

数据层用 SQLAlchemy 2 异步 + asyncpg，原因是 FastAPI 和 Worker 都是异步栈，同步驱动会阻塞事件循环。没有选文档数据库，因为这个系统关系强：`experiments → experiment_items → runs`、`runs → checkpoints / trace_events / token_ledger / run_approvals`，还要按状态、项目、时间聚合；状态迁移需要事务。只有半结构化字段用 JSONB：`config`、`result`、检查点 `state`、事件 `payload`、记忆 keywords；真正参与查询、排序、聚合的字段（`status`、`project_id`、`provider`、`task_id`、`created_at`、`total_tokens` 等）都是独立列并建索引，否则列表页过滤和分页会很难受。迁移最初是启动时 `create_all`，线上改字段要进容器手工改、不可回滚，后来补了 Alembic（保留 `create_all` 兜底，并加 PostgreSQL 咨询锁避免多个服务同时建表撞唯一键）。搜索现在是 `ILIKE` 加 limit/offset 分页，数据量上百万后要换 `pg_trgm` 或全文索引，属于已知边界。

> **面试时这样讲：**
> "前端我故意做得很轻：Vite 加 React 加 TypeScript，没引组件库，页面就八九个，主要是观测和操作，自己写 CSS 变量和少量组件更快，包也小。实时性上用了 SSE，连上先发快照，后面按 event_id 做增量去重；断线就指数退避重连，再不行用轮询兜底，并且页面隐藏时暂停轮询。没上 WebSocket 是因为这里只有服务端到客户端的单向推送，SSE 在 nginx 后面更省事。数据层是 Postgres 加事务，需要查的字段都是独立列加索引，只有 config、result、事件 payload 这种形状不固定的才用 JSONB。搜索现在用 ILIKE，数据量再大要上 pg_trgm 或者全文索引，这个我认。"

### 17.13 面试速答卡

下面是常见追问的压缩版，细节可以回到对应小节展开。

**Q1：为什么不用 LangGraph / Temporal，自研引擎值吗？**
LangGraph 适合固定图的流程编排，这里下一步由模型决定；租约、幂等、检查点、沙箱、审批暂停等治理框架不提供。Temporal 对单机内部平台偏重。自研换来失败和恢复语义可控，代价是 DLQ、租约、幂等等基础设施自己补。见 17.1。

**Q2：Kafka + Redis + PostgreSQL，能不能少一个？**
Postgres 是唯一真相源（状态、检查点、账本、审批）；Kafka 负责派发和 trace 事件流（重复投递靠租约和状态检查跳过，有 DLQ）；Redis 放瞬时协调（幂等键、租约、Lua 限流、Pub/Sub）。少 Postgres 失去审计与恢复，少 Kafka 要自造重试与消费位点，少 Redis 则锁和限流没有低延迟实现。见 17.2。

**Q3：检查点为什么增量存？恢复时怎么保证工具调用配对？**
消息列表线性增长，全量存写放大；只存新增 delta，前缀对不上退回全量。按轮次分组、整组回收，压缩、解码、回放都检查配对不变式，有单测。审批暂停保存 pending_approval 和整轮 tool_calls。见 17.3、4.6 与 12.4。

**Q4：上下文超限怎么处理？为什么不用 tiktoken？**
五阶段：分组保护 system 与首条 user → 工具输出分档裁剪（保留头尾）→ 清理旧结果与旧 reasoning → 整组回收成摘要 → 硬截断；Provider 真报超限时强制深压缩重试一次。tiktoken 覆盖不了多模型 tokenizer，估算误差用预留输出 token 吸收；关键状态在结构化运行态里，不依赖摘要。见 17.6、7.2。

**Q5：为什么不用向量数据库？要用的话选哪个？**
当前记忆几百条、关键词信号强、要可解释可审计、注入预算 350 token，先做 BM25 + 置信度 + 作用域混合打分，避免每次写入/检索依赖 embedding 服务。规模到几万条或语义召回明显不足时，优先 pgvector + BM25 混合（主库已是 Postgres，不新增组件），千万级 / 多租户才考虑 Qdrant / Milvus。见 17.7。

**Q6：长期记忆怎么防污染？**
成功必须"成功 + 验证通过"才写（0.8），失败只写任务级失败（0.55），基础设施错误不写；哈希去重、相似合并、TTL、生命周期审计、可人工停用；注入限条数和 token，并提示可能过时、需工具验证；最终以隐藏单测为准。见 17.7、7.4。

**Q7：工具为什么不用 RAG 选？ToolProxy 是做什么的？**
工具四五个、schema 固定，全量放 prompt 更稳也更省；RAG 选工具适合几十上百个工具的平台。MCP 负责协议和服务解耦；ToolProxy 补治理：参数校验、路径边界、危险命令策略、审批、超时、结果截断、快照录制、错误归一化。只读并行、写串行，另有循环守卫和熔断。见 17.4。

**Q8：为什么用 Docker 沙箱？安全边界是什么？**
在隔离、成本、可控性之间最平衡：禁网、只读根、drop 全部 capability、资源限额、超时强杀、自动清理；验证用全新容器恢复受保护文件和隐藏测试并检测篡改。边界是共享内核与 Docker socket，单机内部平台可接受，多租户要 rootless / K8s / 远程沙箱。见 17.5、9.4。

**Q9：为什么自己写 Provider 层，不直接用 LiteLLM？**
线上本来就是 LiteLLM 网关，项目里再套一层排障复杂；而且错误分类、重试、熔断、租户级限流、成本记账仍要自己做。薄适配层统一协议和错误类型，Lua 滑窗限流、熔断、健康探测按自己的维度做。代价是新 provider 自己适配。见 17.8、第十二章。

**Q10：审批暂停怎么恢复？审批人等于提交人怎么办？**
暂停时把 pending_approval 写检查点、run 置 waiting_approval 并释放 worker；审批结果落库后重新入队，恢复时直接执行批准的工具、回灌拒绝结果，不重调 LLM。职责分离开启后匿名或相同 actor 都 403（fail-closed）；超时可自动取消。见 17.9、8.4。

**Q11：真实模型对照结果怎么样？**
50 题：naive 44/50（88%），optimized 42/50（84%）；平均 Token（全部 50 题）16,239 对 22,369（+37.7%；仅通过任务 +24.3%）；easy 都 30/30，medium 13/15 对 11/15，hard 都 1/5。optimized 多 `step_limit`（5 对 2），因为记忆和更丰富的提示词让模型多做探索验证，而压缩一次没触发。说明评测集和预算设计的重要性，也说明功能多不等于效果好。见 17.11。

**Q12：怎么防止模型死循环、乱调工具？**
循环守卫（同签名最近 12 条 ≥3 次拦截，累计 3 次判 `tool_loop`）、步数 / Token / 时长预算、危险命令升级审批、白名单、工具超时、基础设施错误熔断、LLM 重试退避、工具输出截断、验证用隐藏单测兜底。见 17.4、17.9、第九章。

**Q13：这个项目你觉得最难的地方？**
一是压缩和恢复里的配对不变式与状态不丢；二是取消、审批、续跑、幂等交叉时的状态机语义；三是并发 MCP 会话、Docker 沙箱生命周期与观测链路不阻塞主链路。见第十八章。

**Q14：如果继续演进会做什么？**
先做实验而不是加功能——提高 `max_steps` 重跑、记忆消融、构造真正触发上下文压缩的任务；然后才是记忆向量化（pgvector 混合检索）、沙箱隔离升级（rootless / K8s）、记忆质量自动降权、多租户与 OIDC。见第十九章。

---

## 十八、学习心得

这一章不是功能介绍，而是做完项目之后对工程的理解变化，不少是被数据打脸和踩坑换来的。放在这里，也是希望读者在复现类似系统时少走同样的弯路。

### 18.1 先证明评测有效，再谈优化

第一次拿真实模型跑对照，两组都 50/50 通过。那一刻第一反应是"效果不错"，但仔细想其实是评测集废了——全是 easy 小题，测不出差异。后来花时间重做难度分层，才有了第一份有意义的对照数据（哪怕结果和预期相反）。这让我养成了一个习惯：看到一个"提升 20%"的结论，先看测试集有没有区分度、样本量够不够、对照变量是否唯一。没有区分度的基准比没有基准更危险，因为它会给你虚假的自信。

### 18.2 功能更多不等于效果更好

optimized 比 naive 多了记忆、计划、更完整的提示词和上下文治理，听上去应该更强，结果通过率 84% 对 88%，Token 多了 24% 到 38%（按是否只统计通过任务）。原因不神秘：记忆注入增加了 prompt，丰富的提示词让模型更愿意探索和验证，在 12 步预算下反而先耗完步数；上下文压缩根本没用上。这让我重新理解了 Harness：它做的每个决定都在花预算，能力要跟任务匹配。不是功能越多越好，而是要知道每个能力在什么场景下值回票价。默认 Profile 按任务长度、难度自适应开关，是合理的演进方向。

### 18.3 真正难的是状态机的边角语义

主流程（调模型 → 跑工具 → 存检查点）其实一天就能写出来。后面大部分缺陷都出在多状态交互的地方，列几个真实修过的：

- **幂等占位泄漏**：创建 run 时先占幂等 key，再去解析任务；任务不存在抛 404 时没释放 key，同一个 Idempotency-Key 重试会连续 409，直到 24 小时过期。后来所有失败路径统一释放 `lock_key` 和 `body_key`。
- **职责分离被匿名绕过**：开启"审批人必须不同于提交人"后，条件是 `actor != "anonymous" and actor == run.created_by`；审批人不带 Actor 头时是 `anonymous`，直接绕过了。改成 fail-closed，匿名或相同都拒绝。
- **等待审批时取消再续跑**：检查点里的 `pending_approval` 没清，续跑时又发现未决审批，结果卡回 `waiting_approval`。后来续跑前把未决受控调用自动记成 rejected，让模型拿到明确结果换思路。
- **空 task_ids**：创建实验传 `task_ids: []`，被 `if payload.task_ids:` 当成"没传"，于是跑了全部任务；改成显式空列表返回 400。
- **回放的项目归属**：回放的新 run 用了当前请求头的 project，而不是源 run 的 project，跨项目回放会落错地方；改成继承源 run。
- **has_more 误报**：`len(events) >= limit` 在刚好等于 limit 时也会说"还有更多"；改成多查一条确认。

这些单点看都不难，组合起来就是"状态机的正交性"问题：取消 × 审批 × 续跑 × 幂等 × 回放，每种组合都要有明确语义，还要有测试钉住。现在会先画状态迁移表和不变式，再写代码；先写功能再补边角，返工成本高得多。

### 18.4 安全要默认拒绝，规则本身也要能被测试

危险命令升级审批那块有个典型的缺陷：早期用 `\bnc\b` 这类单词边界匹配命令名，结果 `python -c "...word_count('a\tb\nc d')..."` 里的 `\nc` 被当成了 `nc`（netcat），正常只读的验证命令被升级成需要人工审批，任务直接停在 `waiting_approval`。补了回归用例后，把短命令名改成只在"命令词位置"匹配（行首、空白、shell 分隔符或引号后），同时仍然能抓住 `sh -c 'docker ps'` 这种嵌套。规则是安全代码的一部分，必须有正反例测试；默认应该是 fail-closed——不确定就拒绝或升级，不能"放过再说"。

另外验证阶段"从可信基线恢复受保护文件 + 注入隐藏测试 + 报告 `tampered_protected`"，本质上也是默认不信任工作区：模型改了测试文件，验证器不认。这个思路比在提示词里写"请不要修改测试"有用得多。

### 18.5 把模型当成会失败的外部依赖

模型不是函数，它会：输出不合法的 tool call JSON（真实对照实验里两组各出现过一次，重试 3 次仍失败，最终 `llm_error`）；超过限流；在上下文超限时报错；偶尔返回空内容。这些都不是"异常情况"，是常态。所以重试要分类（哪些可重试、退避多久）、超限要走压缩重试、限流要预占并等待、熔断要及时止损，ProviderChain 要知道切换。把这些都收在错误类型和 Provider 层，引擎的逻辑才能保持简单。

### 18.6 能观测到，才谈得上定位

没有那套 `trace_events`、运行态、`token_ledger` 和前端时间线，上面大部分结论都得不出——比如 optimized 为什么输，是看 trace 里的工具调用序列和 `step_limit` 分布才确认的。观测数据的关键是"为不同用途分开存"：trace 看过程，快照为回放，账本算成本，汇总列给列表。混成一张表时，查询会互相拖累，语义也会模糊。

还有一类教训来自部署环境，不算应用代码的缺陷，但同样耗时间：宿主机 Docker 缺少 `/usr/sbin/iptables` 软链导致镜像构建失败；重建容器后 NAT 链残留旧 IP 的 DNAT 规则导致外部端口空响应；nginx 缓存 upstream IP 导致 502。这些让人在每次改完部署后都会多检查一层"网络和数据路径"，而不是只看代码。

### 18.7 测试分层，mock 不是走过场

当前的测试构成是：后端 156 个单测（假 Provider、假 Redis、伪 session，覆盖引擎循环、审批暂停、循环守卫、熔断、上下文压缩、API 契约行为）、50 道 benchmark 构建校验（starter fail / fixed pass）、部署后 mock e2e 40 项检查（真实容器、真实 Kafka、真实沙箱、审批、配额、项目过滤、搜索分页）。mock 不是"跑通就行"，它是把外部依赖换成确定脚本，用来验证平台逻辑；真实模型的随机性留给 benchmark 和真实模型 e2e。两层各管各的，排障时能分清是平台问题还是模型问题。

### 18.8 工程上要克制

中途确实想过上一堆东西：向量数据库、Elasticsearch、Kubernetes、完整 OTel/Prometheus 栈、规则引擎。每次最后都问一句"现在的规模真的需要吗"：记忆几百条，BM25 足够；单机部署，Docker Compose 够用；监控不是重点，接口和指标留好就行。克制不是偷懒，是把复杂度花在真正影响正确性的地方——状态机、沙箱验证、上下文不变量、评测有效性。当然也要知道升级的门槛在哪里，写在文档里，但没到门槛之前不提前为未来买单。

### 18.9 如果重做，会提前做的几件事

1. **先把评测集和基线实验跑起来，再堆功能**。如果一开始就有会区分模型的题，可能少走很多弯路，也不会出现"功能做了一堆但不知道有没有用"。
2. **第一版就上结构化 trace 和 token 账本**。后面加虽然也能补，但早期调试会舒服很多。
3. **先写状态迁移表和不变式的测试，再写功能**，特别是暂停、恢复、幂等、取消这些交叉语义。
4. **把"负结果"当资产**。如果一次优化没效果，如实记录、分析原因，比硬凑指标有价值，面试里也更经得起追问。

> **面试时这样讲（这个项目最大的收获）：**
> "如果面试官问这个项目最大的收获，我一般不会说'学会了某个框架'。更真实的是三点：一是做任何优化之前，先确认评测集能区分好坏，否则很容易自我感动；二是 Agent 的难点不在主循环，在取消、审批、续跑、幂等这些状态交叉的边角语义，我以前低估了这部分；三是安全规则和验证机制要从第一天当作产品代码来设计、来写测试，像危险命令正则那种误伤，我是真被它卡过任务才改的。还有一个负结果我通常会主动提：optimized 那组多加了一堆治理，结果通过率和 token 都不如基线，这让我现在看'功能更全'的东西会先问一句——它在什么场景下值回成本？"

---


## 十九、已知限制与路线图

系统当前的能力边界与设计取舍如下，便于评估其是否适合具体业务。

- 基准任务为合成任务。当前 50 题是小型、确定性的合成 Python 仓库，参考 SWE-bench 的形式，按 30 easy / 15 medium / 5 hard 分层，难度不等同于真实大型仓库。已提供 `POST /tasks` 自定义任务入口，支持 empty、files、local_dir、git 四种工作区以及可选的 `test_command`，可以接入真实的小仓库。
- 实时性。Kafka trace 写入有亚秒级的批量延迟，前端通过 SSE 获得即时事件，断线重连会自动补发快照。
- 回放语义。`full` 回放依赖源 run 的 trace 已经完整落库；`tool_snapshot` 模式的验证结果来自录制内容。
- 取消粒度。取消在步骤边界生效，正在进行的 LLM 请求需要等它返回。
- 认证。目前为单用户 API Token（可选），加上网关透传的角色头（requester、approver、admin、viewer），以及项目级并发、频率、月成本配额。未提供完整账号体系和计费账单，生产环境建议在前端网关加 TLS 和 SSO。
- 竞态边界。工具调用轮次内崩溃会从上一个检查点重放该轮，属于至少一次语义。`edit_file` 的 replace 对已生效的修改会因 `old_str` 不匹配而报错，不会静默重复修改。极端场景可改用幂等的 patch 工具。
- 单机部署。当前是单机 Docker Compose，沙箱是兄弟容器，不是 Kubernetes Job。跨机扩展需要把沙箱换成 K8s Job 或远程执行器。
- 记忆检索。使用 BM25 加置信度和命中次数加权，未接入向量检索，语义召回能力有限。可用 `memory.retrieval=lexical` 做对照。
- 沙箱信任边界。Docker 沙箱与宿主共享内核，mcp-server 挂载 Docker socket 创建兄弟容器，这是单机内部平台的信任模型；多租户环境需要 rootless Docker、Kubernetes 每任务 Pod 或远端沙箱。
- 对照实验结论的适用范围。2026-12-22 的 naive vs optimized 对照只跑了一轮（各 50 题，`max_steps=12`），optimized 启用了记忆与更丰富的提示词，但计划模式（`plan.updated` 0 次）与上下文压缩（`context.compacted` 0 次）未被触发，结论只适用于当前配置。
- 模型输出容错。模型返回非法 tool call 参数 JSON 时会重试 3 次，仍失败判 `llm_error`，目前没有参数修复重试。
- 路线图：提高步数上限重跑与记忆消融实验、构造触发上下文压缩的长上下文任务；真实仓库任务导入（大仓库 tar 或分支）、Kubernetes Job 沙箱、多租户与配额账户体系、多级审批与审批策略 DSL、记忆向量检索（pgvector 混合检索）与结构化沉淀、沙箱 socket 隔离与受控出网。

---

## 二十、术语表

| 术语 | 说明 |
|---|---|
| Agent | 模型、循环和工具组成的运行时，能自主决定下一步动作 |
| Harness | 包在 Agent 外层的治理与配套设施，负责约束、执行、验证与沉淀 |
| Run | 一次任务执行，有独立的 id、状态、配置和结果 |
| Task | 任务定义，包括 Issue、仓库和隐藏测试 |
| Benchmark | 内置的 50 道基准任务 |
| Custom Task | 用户通过 `POST /tasks` 注册的任务 |
| Profile | `harness.yaml` 里的一组治理声明，是策略天花板 |
| Policy | 白名单、权限、循环守卫、并发等策略组件 |
| Gate | 让 run 暂停等待决定的环节，例如审批门控和验证门控 |
| Hook | 生命周期回调，例如 `run.start`、`tool.pre`、`tool.post`、`stop_check` |
| Plugin | 注册到 Hook 的外部模块，形式是 `module:register` |
| Checkpoint | 每一步结束时的运行态快照，可用于续跑 |
| Resume | 从检查点继续执行 |
| Replay | 用录制的数据重跑，不产生模型费用 |
| Tool Snapshot | 一次工具调用的录制输入输出 |
| Trace Event | 轨迹事件，例如 `llm.response`、`tool.call` |
| RunState | 运行态，包括消息、已改文件、命令、计划、token、成本和工具日志 |
| failure_reason | 失败分类，共 17 个取值，另有 3 类早期失败 |
| Memory | 跨任务沉淀的经验，包括 `memories` 表和 `/memories` 虚拟文件系统 |
| BM25 | 一种经典的关键词相关性打分算法 |
| TTL | 记忆的过期时间，字段是 `expires_at` |
| Plan Mode | 由 `update_plan` 维护的计划 |
| Sub-agent | 由 `spawn_agent` 委派的只读子循环 |
| Skills | 按需加载的领域说明包 |
| MCP | Model Context Protocol，工具服务协议 |
| Provider | 模型接入配置，例如 mock、deepseek、glm、custom、claude |
| Fallback | Provider 降级链 |
| Circuit Breaker | 熔断器，连续失败后暂时跳过 |
| Judge | 独立的 LLM 评分，三维 0 到 5 分 |
| Experiment | 对照实验，一批任务加一套配置 |
| Quota | 项目级配额，包括并发数、每小时次数和月成本 |
| Principal / Role | 调用方身份与角色，角色有 requester、approver、admin、viewer |
| Actor | 操作者标识，取自 `X-AgentRun-Actor`，用于职责分离与审计 |
| OTel | OpenTelemetry 追踪 |
| Prometheus | `/metrics` 输出的监控文本格式 |

---

## 附录 A：架构图索引

所有图都由脚本生成，纯 SVG，内置文字溢出检查。修改实现后重新运行脚本即可保持文档与代码一致。

```bash
python scripts/render_diagrams.py         # 14 张系统分主题图 → docs/assets/
python scripts/render_guide_diagrams.py   # 10 张指南图 → docs/assets/guide-*.svg
python scripts/build_docs.py              # 重新生成 docs/index.html 与 docs/guide/index.html
```

### A.1 系统分主题图（14 张）

| 文件 | 主题 | 对应章节 |
|---|---|---|
| [`architecture.svg`](../assets/architecture.svg) | 架构总览 | [3.3](#33-系统总览图导读) |
| [`harness.svg`](../assets/harness.svg) | Harness 治理层与 Profile | [8.1](#81-治理外置的设计取舍) |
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
| [`telemetry.svg`](../assets/telemetry.svg) | 可观测性与脱敏 | [11.1](#111-事件的分发与落库) |

### A.2 指南图（10 张）

| 文件 | 主题 | 对应章节 |
|---|---|---|
| [`guide-concepts.svg`](../assets/guide-concepts.svg) | 四个核心词 | [第一章](#一问题与概念长周期-agent-的四个基本问题) |
| [`guide-journey.svg`](../assets/guide-journey.svg) | 一次任务 8 步旅程 | [6.1](#61-一次任务的八步旅程) |
| [`guide-deploy.svg`](../assets/guide-deploy.svg) | 部署地图 | [4.2](#42-九个容器的职责) |
| [`guide-data.svg`](../assets/guide-data.svg) | 数据模型 14 张表 | [附录 B](#附录-b数据模型与关键表) |
| [`guide-config.svg`](../assets/guide-config.svg) | 配置四层优先级 | [13.1](#131-四层优先级) |
| [`guide-governance.svg`](../assets/guide-governance.svg) | 治理四问 | [9.1](#91-治理的四个问题) |
| [`guide-resume.svg`](../assets/guide-resume.svg) | 续跑、回放、审批恢复 | [附录 C](#附录-c断点操作对照续跑-回放-审批恢复) |
| [`guide-events.svg`](../assets/guide-events.svg) | 事件与可观测 | [11.1](#111-事件的分发与落库) |
| [`guide-failures.svg`](../assets/guide-failures.svg) | 失败原因对照表 | [14.1](#141-失败原因对照表failure_reason) |
| [`guide-testing.svg`](../assets/guide-testing.svg) | 五层测试体系 | [15.1](#151-五层测试的职责) |

---

## 附录 B：数据模型与关键表

![guide-data](../assets/guide-data.svg)

> 图 20：数据模型。四组表分别是任务与执行（runs、checkpoints、tool_snapshots、trace_events、token_ledger）、任务定义与评测（benchmark_tasks、custom_tasks、experiments、experiment_items、run_judgements）、治理与记忆（memories、memory_audit、run_approvals）、配额（project_quotas）。

几组关键字段列在下方，读代码时可以对照。

`runs` 记录一次执行的全部信息，包括 `id`、`task_id`、`status`、`provider`、`model`、`config`（JSONB，合并后的完整配置）、`meta`（任务描述）、`prompt`、`result`（JSONB，包含 `final_answer`、`diff`、`tokens`、`cost_usd`、`plan`、`git`、`verification`）、`current_step`、`total_tokens`、`verification_passed`、`failure_reason`、`error`、`project_id`、`created_by`、`resume_count`、`cancel_requested_at`、`started_at`、`finished_at` 和 `heartbeat_at`。

`checkpoints` 包含 `run_id`、`step_index`、`state`（JSONB，增量 `messages_delta` 或全量 `messages` 加运行态）和 `created_at`，唯一约束是 `(run_id, step_index)`。

`trace_events` 包含 `run_id`、`seq`、`event_type`、`payload`（JSONB）和 `created_at`。`seq` 由 Redis 的 `INCRBY` 分配，在同一个 run 内唯一递增。

`memories` 包含 `project_id`、`scope`、`kind`（success_pattern 或 failure_lesson）、`content`、`keywords`、`confidence`、`source_run_id`、`source_task_id`、`content_hash`（唯一）、`active`、`hit_count`、`expires_at` 和 `updated_at`。

`run_approvals` 包含 `run_id`、`tool_call_id`、`tool_name`、`arguments`、`risk`、`preview`、`decision`、`comment`、`actor` 和 `actor_role`。

`project_quotas` 包含 `project_id`（唯一）、`max_concurrent_runs`、`max_runs_per_hour` 和 `monthly_cost_usd`。

---

## 附录 C：断点操作对照（续跑 / 回放 / 审批恢复）

![guide-resume](../assets/guide-resume.svg)

> 图 21：三种从中断处继续的方式。01 检查点中存储的内容，02 续跑 resume，03 回放 replay，04 审批恢复 approve，底部为选择依据。

| | 续跑 `resume` | 回放 `replay` | 审批恢复 `approve` |
|---|---|---|---|
| 继续来源 | 最新检查点 | 源 run 的录制数据 | 暂停时的 `pending_approval` |
| 模型如何调用 | 实时继续 | full 模式不调用，tool_snapshot 模式实时调用 | 不重复调用，上一轮的 tool_calls 已经给出 |
| 工具如何执行 | 正常实时执行 | 使用录制的快照 | 只执行被批准的那个调用 |
| 是否产生费用 | 会产生，继续累加 token 和成本 | full 模式不产生 | 不额外产生，除非后续还有轮次 |
| 常用场景 | `step_limit`、超时或取消后继续执行 | 改引擎、上下文或提示词后做回归 | 人工批准或拒绝 |
| 接口 | `POST /runs/{id}/resume` | `POST /runs/{id}/replay` | `POST /runs/{id}/approve` |

---

## 附录 D：保留期与配额

保留期由 `AGENTRUN_RETENTION_TRACE_DAYS`、`_RUN_DAYS` 和 `_MEMORY_DAYS` 控制，0 表示不清理。Worker 每 20 个对账周期（约 10 分钟）执行一次 `retention.py: cleanup_expired`：按 `created_at` 删除超过 N 天的 `trace_events`，按 `finished_at` 删除超期的 `runs` 及其关联数据，按 `created_at` 把超过 N 天的活跃 `memories` 软停用；此外 `expires_at` 已过的记忆由 `expire_memories` 单独停用。每批最多处理 500 行，不会一次删除大量数据。

配额在 `quotas.py` 里实现，检查时机是创建 run（单条）和创建实验（按批内数量预检）。三个维度分别是 `max_concurrent_runs`（活跃 run 数，包含 queued、running、waiting_approval）、`max_runs_per_hour`（最近 1 小时创建的 run 数）和 `monthly_cost_usd`（本月 `result.cost_usd` 之和）。`project_quotas` 表可以按 `project_id` 覆盖服务端默认值，通过 `GET` 和 `PUT /projects/{id}/quota` 操作。超出限制时返回 HTTP 429，detail 里会说明是哪个维度、当前用量和上限。

---

## 附录 E：文档维护说明

本站由 `scripts/build_docs.py` 从 `docs/guide/GUIDE.md` 生成，使用的 Markdown 扩展是 `tables`、`fenced_code`、`toc` 和 `sane_lists`。修改内容时请改 `GUIDE.md`，不要直接编辑 `docs/guide/index.html`。

图由 `scripts/render_diagrams.py`（14 张系统图）和 `scripts/render_guide_diagrams.py`（10 张指南图）生成。改实现后运行这两个脚本，它们会做文字溢出检查，有溢出时以非零状态退出。

首页 `docs/index.html` 由 `build_docs.py` 的 `CARDS` 和 `build_landing()` 生成。新增章节或修改标题时，需要同步更新首页卡片里的锚点链接。

GitHub Pages 的配置是仓库 Settings → Pages → Source 选择 `main` 和 `/docs`。`docs/.nojekyll` 用于关闭 Jekyll，否则以下划线开头的文件会被忽略。

重新发布时执行 `git add docs && git commit && git push origin main`，等待 Pages 构建完成，大约需要 1 分钟，之后在 `https://blankbrains.github.io/AgentRun/` 查看。
