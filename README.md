# AgentRun

**长周期 Agent 异步执行引擎与 Harness 治理平台**

面向长周期、多轮工具调用的 Agent 任务：服务端异步执行与持久化、上下文预算硬约束、Docker 沙箱隔离与自动验证、长期记忆 / 任务计划 / 人工审批等 **Harness 治理能力**，以及可回放、可对照实验的 **评估闭环**。

> **📖 完整文档（从零开始、小白可读）**
>
> - 在线版：<https://blankbrains.github.io/AgentRun/guide/> ｜ 文档站首页：<https://blankbrains.github.io/AgentRun/>
> - 源码版：[`docs/guide/GUIDE.md`](docs/guide/GUIDE.md)
>
> 文档覆盖：概念与前置知识、整体架构、九容器部署、一次任务的完整生命周期、上下文与记忆、Harness 治理、安全四道防线、任务接入与评测、事件与回放、Provider 适配、配置与 API、故障排查、测试体系、代码阅读顺序、术语表，共 18 章 + 5 附录、24 张架构图。

![Python](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-async-009688?logo=fastapi&logoColor=white)
![Kafka](https://img.shields.io/badge/Kafka-KRaft-231F20?logo=apachekafka&logoColor=white)
![Redis](https://img.shields.io/badge/Redis-Lua%20rate%20limit-DC382D?logo=redis&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-Sandbox-2496ED?logo=docker&logoColor=white)
![MCP](https://img.shields.io/badge/MCP-Tools-6E56CF)
![React](https://img.shields.io/badge/React%2018-Vite%20%2B%20TS-61DAFB?logo=react&logoColor=black)
![License](https://img.shields.io/badge/License-MIT-green)

---

## 快速开始

```bash
# 1. 数据目录（容器内外同路径：mcp-server 通过 docker.sock 建兄弟沙箱容器）
sudo mkdir -p /opt/agentrun/data && sudo chown -R $USER:$USER /opt/agentrun

# 2. 环境变量（不填 Key 默认 mock，可离线跑通全链路）
cp .env.example .env

# 3. 构建并启动
docker compose --profile build-only build sandbox
docker compose build
docker compose up -d

# 4. 健康检查 + 提交第一个任务
curl http://127.0.0.1:8000/api/v1/health
curl -X POST http://127.0.0.1:8000/api/v1/runs \
  -H "Content-Type: application/json" -H "Idempotency-Key: demo-001" \
  -d '{"task_id":"py-fix-001","provider":"mock"}'
```

- 控制台：`http://<服务器>:8080` ｜ Swagger：`http://<服务器>:8000/docs`

接入真实模型只需在 `.env` 填 `CUSTOM_LLM_BASE_URL` / `CUSTOM_LLM_API_KEY` / `CUSTOM_LLM_MODEL`（并把 `AGENTRUN_DEFAULT_PROVIDER` 设为 `custom`），或使用内置的 `deepseek` / `glm` / `claude` Profile；详见[指南 4.5 接真实模型](docs/guide/GUIDE.md#45-接真实模型只需要三行环境变量)。

---

## 核心特性一览

- **接入与执行解耦**：FastAPI 只做校验 / 幂等 / 落库 / 派发；Kafka `agentrun.runs` → Worker 消费池；Redis 租约锁 + 心跳 + 对账；失败消息进 DLQ。
- **可恢复执行**：每步检查点（增量编码 `messages_delta`）；续跑 / 取消 / 回放；14 类失败原因；取消在步骤边界生效。
- **上下文工程**：五阶段预算压缩（分档裁剪 → 完整轮次回收 → 强制深压缩重试 → 运行态恢复）；稳定前缀命中 prompt cache；旧工具结果占位符与旧 reasoning 清理；可选模型摘要压缩。
- **Harness 治理（可插拔）**：`config/harness.yaml` 声明 Profile（服务端策略天花板，请求只能收紧）；审批门控带风险分级 / 预览 / 超时 / 职责分离；权限规则 allow/ask/deny + 受保护路径；循环守卫（只计连续重复）；Hook 决策 + 插件；外部 MCP 联邦；子 Agent `spawn_agent`；Skills 渐进披露；`update_plan` 计划；`AGENTRUN_PROGRESS.md` 进度契约；git 提交。
- **长期记忆**：BM25 检索、TTL、近似合并、审计；`memory` 工具操作 `/memories` 虚拟文件系统。
- **安全**：Docker 沙箱（禁网 / 只读根 / 1 核 512MB / 64 PID / cap_drop / no-new-privileges）；验证前从可信基线恢复受保护文件并检测篡改；轨迹与 `llm.delta` 脱敏；角色体系；项目级配额；git 克隆策略默认禁 `file://`。
- **可观测**：SSE 实时时间线 + Kafka 批量落库 + Prometheus `/metrics` + 可选 OpenTelemetry；流式 `llm.delta` 合并节流（只走 SSE）。
- **评测闭环**：50 道基准任务、L1 隐藏单测 + L2 LLM Judge、对照实验与 A/B、确定性回放。
- **Provider**：OpenAI 兼容（DeepSeek / GLM / Qwen / vLLM / Ollama）+ Anthropic 原生 Messages；fallback 链；健康探测与熔断；成本核算与预算熔断。

> 每一项的完整机制、配置项、事件、代码位置与注意事项都在[项目指南](docs/guide/GUIDE.md)里，本 README 只保留入口与速查。

---

## 架构速览

![AgentRun 架构总览](docs/assets/architecture.svg)

> 架构总览见 [`docs/assets/architecture.svg`](docs/assets/architecture.svg)（由 `scripts/render_diagrams.py` 生成，共 24 张图，见[指南附录 A](docs/guide/GUIDE.md#附录-a架构图索引)）。设计思路：**极简内核只做编排，治理与业务能力全部以 Profile / 策略 / Hook / 插件形式外置**，换业务不改核心。

---

## 文档与目录

| 资源 | 位置 |
|---|---|
| 在线指南（推荐） | <https://blankbrains.github.io/AgentRun/guide/> |
| 指南源码 | [`docs/guide/GUIDE.md`](docs/guide/GUIDE.md)（改这里，再 `python scripts/build_docs.py` 生成 HTML） |
| 架构图集 | [`docs/assets/`](docs/assets/)（14 张系统分主题图 + 10 张指南图） |
| 基准任务格式 | [`benchmarks/README.md`](benchmarks/README.md) |
| Harness Profile 配置 | [`config/harness.yaml`](config/harness.yaml)（含注释） |
| Provider 配置 | [`config/providers.yaml`](config/providers.yaml) |
| 环境变量样例 | [`.env.example`](.env.example) |
| 端到端脚本 | `scripts/e2e_smoke.py`（mock 36 项）、`scripts/e2e_real_model.py`（真实模型 10 项）、`scripts/e2e_stability.py`（稳定性 6 项） |

代码目录（详见[指南 3.4](docs/guide/GUIDE.md#34-代码目录地图)）：

```
backend/agentrun/    api · worker · engine · harness · context · providers · mcp_server · eval · trace_consumer · memory · quotas · tasks · progress · git_ops · telemetry · auth
frontend/            React 18 + Vite + TS 观测控制台
config/              providers.yaml · harness.yaml
benchmarks/          50 道基准任务（meta.json + repo/ + tests/）
docker/              backend.Dockerfile · sandbox.Dockerfile
scripts/             e2e / 绘图 / 文档构建脚本
docs/                在线文档站（index.html · guide/ · assets/）
```

---

## License

[MIT](LICENSE)
