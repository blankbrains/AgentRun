# AgentRun

长周期 Agent 异步执行引擎与 Harness 治理平台。面向需要多轮工具调用的长周期任务，提供异步执行与持久化、上下文预算约束、Docker 沙箱隔离与自动验证，以及长期记忆、任务计划、人工审批等治理能力，配套可回放、可做对照实验的评估闭环。

完整文档见在线站点：<https://blankbrains.github.io/AgentRun/guide/>，源码在 [`docs/guide/GUIDE.md`](docs/guide/GUIDE.md)。指南面向第一次接触 Agent 的读者，从基本概念讲到部署、排障和扩展，共 18 章加 5 个附录，配 24 张架构图；各模块的技术选型、取舍理由与面试话术分布在对文章节中。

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

# 2. 环境变量（不填 Key 时默认 mock，可离线验证全链路）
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

接入真实模型时，在 `.env` 里填 `CUSTOM_LLM_BASE_URL`、`CUSTOM_LLM_API_KEY` 和 `CUSTOM_LLM_MODEL`，并把 `AGENTRUN_DEFAULT_PROVIDER` 设为 `custom`；也可以使用内置的 `deepseek`、`glm`、`claude` Profile。具体步骤见[指南 4.5](docs/guide/GUIDE.md#45-接真实模型只需要三行环境变量)。

---

## 核心特性

- 接入与执行解耦：FastAPI 只负责校验、幂等、落库和派发，任务经 Kafka `agentrun.runs` 进入 Worker 消费池。Redis 租约锁防止重复执行，心跳和对账处理失联任务，无法处理的消息进入 DLQ。
- 可恢复执行：每步保存检查点，消息列表使用增量编码。支持续跑、取消和回放，失败原因共 17 个取值，取消在步骤边界生效。
- 上下文工程：五阶段预算压缩，包括分档裁剪、完整轮次回收、强制深压缩重试和运行态恢复。system 前缀保持稳定以命中 prompt cache，旧工具结果替换为占位符，旧 reasoning 定期清理，可选模型摘要压缩。
- Harness 治理（可插拔）：在 `config/harness.yaml` 里声明 Profile，Profile 是服务端策略上限，请求只能收紧。审批门控带风险分级、预览、超时和职责分离，权限规则支持 allow、ask、deny 与受保护路径。此外还包括循环守卫（只统计连续重复）、Hook 决策与插件、外部 MCP 联邦、子 Agent `spawn_agent`、Skills 渐进披露、`update_plan` 计划、`AGENTRUN_PROGRESS.md` 进度契约和 git 提交。
- 长期记忆：BM25 检索、TTL、近似合并和审计，模型可以通过 `memory` 工具操作 `/memories` 虚拟文件系统。
- 安全：Docker 沙箱禁网、根文件系统只读，限制 1 核、512MB 内存、64 个 PID，cap_drop 丢弃全部 capability，并开启 no-new-privileges。验证前会从可信基线恢复受保护文件并检测篡改。轨迹和 `llm.delta` 发送前脱敏，另有角色体系、项目级配额，git 克隆默认禁止 `file://`。
- 可观测：SSE 实时时间线，Kafka 批量落库，Prometheus `/metrics`，可选 OpenTelemetry。流式 `llm.delta` 合并节流后只走 SSE。
- 评测闭环：50 道基准任务（30 easy / 15 medium / 5 hard），L1 隐藏单测加 L2 LLM Judge，支持对照实验、A/B 对比和确定性回放。
- Provider：支持 OpenAI 兼容接口（DeepSeek、GLM、Qwen、vLLM、Ollama 等）和 Anthropic 原生 Messages，带 fallback 降级链、健康探测与熔断、成本核算与预算熔断。

> 每一项的完整机制、配置项、事件和代码位置都在[项目指南](docs/guide/GUIDE.md)里，这里只保留入口和速查。

---

## 架构速览

![AgentRun 架构总览](docs/assets/architecture.svg)

> 图由 `scripts/render_diagrams.py` 生成，全部 24 张见[指南附录 A](docs/guide/GUIDE.md#附录-a架构图索引)。设计上把内核限制在编排，治理和业务能力都以 Profile、策略、Hook、插件的形式外置，换业务不需要改核心代码。

---

## 文档与目录

| 资源 | 位置 |
|---|---|
| 在线指南 | <https://blankbrains.github.io/AgentRun/guide/> |
| 指南源码 | [`docs/guide/GUIDE.md`](docs/guide/GUIDE.md)（改这里，再 `python scripts/build_docs.py` 生成 HTML） |
| 架构图集 | [`docs/assets/`](docs/assets/)（14 张系统分主题图 + 10 张指南图） |
| 基准任务格式 | [`benchmarks/README.md`](benchmarks/README.md) |
| Harness Profile 配置 | [`config/harness.yaml`](config/harness.yaml)（含注释） |
| Provider 配置 | [`config/providers.yaml`](config/providers.yaml) |
| 环境变量样例 | [`.env.example`](.env.example) |
| 端到端脚本 | `scripts/e2e_smoke.py`（mock 40 项）、`scripts/e2e_real_model.py`（真实模型 10 项）、`scripts/e2e_stability.py`（稳定性 6 项） |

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
