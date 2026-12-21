"""Render the beginner-oriented guide diagrams (docs/assets/guide-*.svg).

Companion to ``render_diagrams.py``: the same visual kit (``diagram_kit``),
same palette and same overflow lint, but the content is written for readers who
are new to Agent / Harness concepts and to this codebase. Run from the repo root:

    python scripts/render_guide_diagrams.py
"""

from __future__ import annotations

import sys
from pathlib import Path

from diagram_kit import Canvas, PALETTE, est_width
from render_diagrams import _label

OUT_DIR = Path(__file__).resolve().parent.parent / "docs" / "assets"


# --------------------------------------------------------------------------
# 01 concepts: four words
# --------------------------------------------------------------------------


def build_guide_concepts() -> Canvas:
    c = Canvas(1520, 960)
    c.backdrop()
    c.header(
        "四个基本概念：LLM、Agent、Harness 与长周期任务",
        "本指南从基本概念讲起，不要求预先了解 Agent 框架，具备 Python 与 HTTP 基础即可",
        accent="indigo",
        legend=[("概念", "indigo"), ("问题", "rose"), ("解法", "teal"), ("可见现象", "amber")],
        tag="guide · 01",
    )

    c.section(44, 140, 1432, 150, "01", "一次 LLM 调用 与 一个 Agent 任务", "indigo",
              sub="两者都以模型为推理核心，区别在于是否由运行时负责任务编排与异常兜底")
    c.chip(64, 196, 690, 76, "一次 LLM 调用（Chat Completion）", [
        "客户端发送消息 → 模型返回文本 → 请求结束；无状态、无工具、无重试",
        "适合：翻译、总结、分类；不适合：改代码、查资料、跑测试",
    ], color="slate", icon="cloud", label_size=13.0, line_size=10.2)
    c.chip(774, 196, 682, 76, "一个 Agent 任务（Agent Run）", [
        "模型决定下一步动作：查文件 → 改代码 → 跑测试 → 看报错 → 再改",
        "由运行时循环完成模型调用、工具执行与完成判定，即 Agent Runtime",
    ], color="indigo", icon="route", label_size=13.0, line_size=10.2)

    c.section(44, 314, 700, 250, "02", "四个核心概念的定义", "indigo",
              sub="后续章节反复使用这些定义")
    words = [
        ("LLM（大模型）", "根据上文续写的模型；不能直接读写文件或执行命令，只能输出工具调用意图", "chip"),
        ("Agent（智能体）", "LLM + 循环 + 工具：模型给出调用意图，运行时执行并把结果返回模型", "refresh"),
        ("Harness（治理壳）", "包在 Agent 循环外的治理与配套：审批、预算、沙箱、记忆、上下文压缩、检查点", "shield_check"),
        ("长周期任务（Long-horizon）", "需要多步、可能持续数十分钟、可能中途失败或需要人工审批的任务", "clock"),
    ]
    wy = 372
    for title, desc, icon in words:
        c.chip(64, wy, 660, 40, title, [desc], color="indigo", icon=icon, label_size=11.4, line_size=9.2, bar=False)
        wy += 44

    c.section(776, 314, 700, 250, "03", "直接调用模型的五类问题", "rose",
              sub="每一类问题都对应 Harness 的一项能力")
    pits = [
        ("① 死循环", "模型反复调用同一工具，token 与费用持续上升 → 循环守卫 + 预算上限"),
        ("② 越权操作", "模型执行 rm -rf 或修改测试文件 → 权限规则 + 受保护路径 + 审批"),
        ("③ 上下文溢出", "多轮工具输出占满窗口 → 五阶段压缩 + 稳定前缀"),
        ("④ 中途中断", "进程重启、超时或断网导致进度丢失 → 检查点 + 续跑"),
        ("⑤ 无法复盘", "出错后说不清执行过程 → 全量轨迹 + 工具快照 + 回放"),
    ]
    py = 372
    for title, desc in pits:
        c.chip(796, py, 660, 38, title, [desc], color="rose", icon="warn", label_size=11.2, line_size=9.2, bar=False)
        py += 42

    c.section(44, 584, 1432, 240, "04", "AgentRun 的六层结构", "teal",
              sub="模型负责推理，Harness 负责约束、执行、验证与沉淀")
    layers = [
        ("业务系统 / 用户", "提交任务、查看进度、发起审批", "user", "blue"),
        ("接入层 FastAPI", "收请求、幂等、落库、派发", "plug", "indigo"),
        ("调度层 Worker + Kafka", "排队、加锁、并发控速、对账", "route", "amber"),
        ("执行内核 AgentEngine", "构建上下文 → 调模型 → 跑工具 → 验证 → 存检查点", "gear", "teal"),
        ("Harness 治理层", "Profile / 审批 / 权限 / 记忆 / 守卫 / 子 Agent / Skills", "shield_check", "violet"),
        ("工具与沙箱", "search_code / read_file / edit_file / run_command（Docker 隔离）", "box", "sky"),
    ]
    for i, (title, desc, icon, color) in enumerate(layers):
        x = 64 + (i % 3) * 474
        y = 642 + (i // 3) * 84
        c.chip(x, y, 456, 72, title, [desc], color=color, icon=icon, label_size=12.6, line_size=10.0, bar=False)
    c.note(64, 842, 1392, 44, "分工：模型负责推理，Agent 负责执行循环，Harness 负责约束、预算与验证",
           color="teal", icon="spark", size=10.6)
    c.footer("AgentRun · Guide 01 · Concepts")
    return c


# --------------------------------------------------------------------------
# 02 journey: one run end to end
# --------------------------------------------------------------------------


def build_guide_journey() -> Canvas:
    c = Canvas(1520, 1120)
    c.backdrop()
    c.header(
        "一次任务的完整旅程：8 个步骤",
        "以 py-fix-001（修复一处边界判断缺陷）为例，逐步说明每一步的动作与界面现象",
        accent="teal",
        legend=[("接入", "indigo"), ("调度", "amber"), ("执行", "teal"), ("治理", "violet"), ("观测", "rose")],
        tag="guide · 02",
    )

    steps = [
        ("01", "提交任务", "在控制台点击「新建任务」，或 curl POST /runs", "返回 run_id，状态 queued", "indigo", "play"),
        ("02", "落库 + 幂等", "写 runs 表；带 Idempotency-Key 时 Redis 占键，重复提交直接回原 run", "页面出现新任务，状态 queued", "indigo", "key"),
        ("03", "派发到 Kafka", "API 把 run_id 发到 agentrun.runs，立刻返回 201（不等执行）", "任务卡片还在 queued", "amber", "route"),
        ("04", "Worker 认领", "Worker 消费消息 → Redis 租约锁防重复执行 → 状态变 running", "状态变 running，时间线开始动", "amber", "lock"),
        ("05", "引擎循环", "上下文 → 限流 → 调模型 → 调工具 → 验证，一轮一轮直到完成", "时间线滚动：llm.response / tool.call", "teal", "refresh"),
        ("06", "工具在沙箱执行", "ToolProxy 校验参数 → MCP 调 Docker 沙箱 → 结果快照落库", "tool.result 显示文件内容或命令输出", "sky", "box"),
        ("07", "每步存检查点", "消息 + 已改文件 + 命令 + 计划 + 验证结果 → checkpoints 表", "「检查点」列表出现第 N 步", "violet", "db"),
        ("08", "终态 + 收尾", "成功/失败/取消 → 写 result、diff；可选记忆沉淀、Judge、git 提交", "状态变色，详情页出现 diff / 验证证据", "rose", "flag"),
    ]
    for i, (num, title, desc, see, color, icon) in enumerate(steps):
        y = 142 + i * 70
        c.rect(64, y, 1392, 62, "#FFFFFF", PALETTE[color]["border"], rx=12, sw=1.1, shadow="shadow-sm")
        c.raw(f'<circle cx="{92}" cy="{y + 31}" r="15" fill="{PALETTE[color]["main"]}"/>')
        c.text(92, y + 35, num, size=10.6, weight=750, fill="#FFFFFF", anchor="middle")
        c.text(120, y + 24, title, size=13.0, weight=750, fill=PALETTE[color]["dark"], maxw=150)
        c.text(120, y + 43, desc, size=9.8, weight=450, fill="#475569", maxw=440)
        c.rect(620, y + 10, 700, 42, PALETTE[color]["soft"], PALETTE[color]["border"], rx=8, sw=0.9)
        c.text(634, y + 27, "界面现象", size=8.8, weight=700, fill=PALETTE[color]["dark"])
        c.text(634, y + 43, see, size=9.8, weight=550, fill="#334155", maxw=672)
        c.icon(1376, y + 31, icon, PALETTE[color]["main"], size=20)
        if i < len(steps) - 1:
            c.arrow([(92, y + 46), (92, y + 70)], color, sw=1.1, marker=False, opacity=0.6)

    c.section(44, 712, 1432, 250, "", "第 05 步拆开看：引擎循环里每一轮发生什么", "teal",
              sub="这是整个系统的心脏；一轮 = 一次模型调用 + 可能的若干次工具调用")
    loop = [
        ("① 构建上下文", "按预算裁剪历史，注入运行态、记忆、计划", "scissors"),
        ("② 限流", "Redis Lua 滑窗检查 RPM / TPM，超了等待或失败", "gauge"),
        ("③ 调模型", "发 messages + tools；支持流式、重试、降级", "cloud"),
        ("④ 处理回复", "有 tool_calls 就执行工具；没有就是最终答复", "route"),
        ("⑤ 策略链", "白名单 → 权限 → 循环守卫 → 审批门控", "shield_check"),
        ("⑥ 执行工具", "ToolProxy 校验 → MCP → 沙箱 → 快照", "plug"),
        ("⑦ 验证", "最终答复后跑隐藏单测；失败日志回灌继续改", "check"),
        ("⑧ 存检查点", "写入 checkpoints，刷新 SSE 与轨迹", "db"),
    ]
    for i, (title, desc, icon) in enumerate(loop):
        x = 64 + (i % 4) * 350
        y = 770 + (i // 4) * 84
        c.chip(x, y, 338, 72, title, [desc], color="teal", icon=icon, label_size=12.2, line_size=9.6, bar=False)
        if i % 4 < 3:
            c.arrow([(x + 338, y + 36), (x + 350, y + 36)], "teal", sw=1.3)

    c.section(44, 980, 1432, 120, "", "三种「提前结束」也要认识", "amber",
              sub="不是所有任务都走到 succeeded")
    endings = [
        ("waiting_approval", "命中需要审批的工具，暂停等人点批准；批准后从检查点接着跑", "amber"),
        ("cancelled", "用户取消，或审批超时自动拒绝；保留检查点可续跑", "slate"),
        ("failed", "17 个 failure_reason 取值（step_limit / test_failed / budget_exceeded …）", "rose"),
    ]
    for i, (name, desc, color) in enumerate(endings):
        x = 64 + i * 474
        c.chip(x, 1034, 456, 46, name, [desc], color=color, icon="flag", label_size=11.8, line_size=9.4, bar=False)

    c.footer("AgentRun · Guide 02 · Journey")
    return c


# --------------------------------------------------------------------------
# 03 deploy: which components run where
# --------------------------------------------------------------------------


def build_guide_deploy() -> Canvas:
    c = Canvas(1520, 940)
    c.backdrop()
    c.header(
        "部署地图：9 个容器的职责、端口与数据目录",
        "一台 Linux 服务器加 Docker Compose 即可运行；先理解这张图，再执行 docker compose up",
        accent="sky",
        legend=[("入口", "blue"), ("计算", "teal"), ("中间件", "amber"), ("数据", "slate")],
        tag="guide · 03",
    )

    c.section(44, 140, 1432, 130, "01", "外部入口", "blue",
              sub="浏览器访问 8080；接口与文档访问 8000；内网可直接调 API")
    entries = [
        ("浏览器 → :8080", "web 容器（Nginx）托管前端，/api/ 反代到 api:8000，SSE 关闭缓冲", "eye"),
        ("Swagger → :8000/docs", "FastAPI 自带交互式接口文档，可直接试调", "book"),
        ("curl / 业务系统 → :8000", "POST /api/v1/runs 提交任务；带 X-AgentRun-Roles 头", "plug"),
    ]
    for i, (title, desc, icon) in enumerate(entries):
        c.chip(64 + i * 474, 196, 456, 60, title, [desc], color="blue", icon=icon, label_size=12.0, line_size=9.6, bar=False)

    c.arrow([(760, 270), (760, 288)], "sky", sw=1.8)
    c.section(44, 290, 1432, 210, "02", "应用容器（同一份后端镜像）", "teal",
              sub="api / worker / trace-consumer / mcp-server 共用 backend.Dockerfile 构建的镜像，靠启动命令区分角色")
    apps = [
        ("api", "FastAPI：路由 / SSE / 审批 / 实验 / 指标", "plug", ":8000"),
        ("worker", "消费任务、加锁、跑引擎、对账、记忆沉淀", "gear", "无端口"),
        ("trace-consumer", "独立消费组，批量把 trace 写入 PostgreSQL", "layers", "无端口"),
        ("mcp-server", "FastMCP 工具服务，经 docker.sock 建沙箱", "box", ":8765"),
    ]
    for i, (name, desc, icon, port) in enumerate(apps):
        c.chip(64 + i * 354, 346, 342, 76, name, [desc], color="teal", icon=icon,
               label_size=12.6, line_size=9.8, badge=port, badge_color="teal")

    c.arrow([(760, 500), (760, 518)], "amber", sw=1.8)
    c.section(44, 520, 1432, 150, "03", "中间件与存储", "amber",
              sub="PostgreSQL 存状态，Redis 做锁/限流/幂等/事件推送，Kafka 做任务与轨迹总线")
    mids = [
        ("PostgreSQL 16", "runs / checkpoints / trace_events / memories … 共 14 张表", "db", "slate"),
        ("Redis 7", "租约锁、幂等键、取消标记、限流滑窗、Pub/Sub、事件 seq", "bolt", "rose"),
        ("Kafka 3.9 (KRaft)", "agentrun.runs 派发；agentrun.trace 轨迹；各自 DLQ", "route", "amber"),
    ]
    for i, (name, desc, icon, color) in enumerate(mids):
        c.chip(64 + i * 474, 576, 456, 74, name, [desc], color=color, icon=icon, label_size=12.8, line_size=9.8)

    c.arrow([(760, 670), (760, 688)], "sky", sw=1.8)
    c.section(44, 690, 1432, 150, "04", "沙箱容器（每个 run 一个，用完即删）", "sky",
              sub="mcp-server 通过 Docker Socket 创建：network=none / 只读根 / 1 核 / 512MB / 64 PID / cap_drop=ALL")
    c.chip(64, 746, 456, 74, "工作区挂载", [
        "宿主机 /opt/agentrun/data/runs/<run_id>/workspace → 容器内同一路径",
        "容器内外路径必须一致，否则兄弟容器挂载不到",
    ], color="sky", icon="box", label_size=12.2, line_size=9.4)
    c.chip(532, 746, 456, 74, "执行与限制", [
        "run_command 使用 timeout -s KILL 强制终止；/tmp 为 64MB tmpfs",
        "禁网：curl/pip install 等网络命令直接失败",
    ], color="sky", icon="shield", label_size=12.2, line_size=9.4)
    c.chip(1000, 746, 456, 74, "验证沙箱", [
        "复制工作区 → 从可信基线恢复受保护文件 → 注入隐藏测试 → pytest",
        "与执行沙箱隔离，模型改不到测试",
    ], color="sky", icon="check", label_size=12.2, line_size=9.4)

    c.note(64, 862, 1392, 40, "启动顺序：先构建沙箱镜像（docker compose --profile build-only build sandbox），再 build 后端/前端，最后 up -d；首次启动自动 seed 50 道 benchmark",
           color="slate", icon="terminal", size=10.0)
    c.footer("AgentRun · Guide 03 · Deployment")
    return c


# --------------------------------------------------------------------------
# 04 data: 14 tables
# --------------------------------------------------------------------------


def build_guide_data() -> Canvas:
    c = Canvas(1520, 940)
    c.backdrop()
    c.header(
        "数据模型：14 张表各存什么、谁写谁读",
        "14 张表按用途分为四组：任务与执行、任务定义与评测、治理与记忆、配额",
        accent="slate",
        legend=[("任务执行", "indigo"), ("任务与评测", "amber"), ("治理", "violet"), ("配额", "rose")],
        tag="guide · 04",
    )

    groups = [
        (44, 140, 700, 300, "01", "任务与执行（一次 run 的全生命周期）", "indigo", [
            ("runs", "一次任务：状态、配置、结果、diff、token、成本、project_id"),
            ("checkpoints", "每步快照：增量 messages + 运行态（改过的文件/命令/计划）"),
            ("tool_snapshots", "每次工具调用的输入输出，回放时直接复用"),
            ("trace_events", "时间线事件（llm.response / tool.call / approval…）"),
            ("token_ledger", "每次 LLM 调用的 token 与耗时明细，用于成本核算"),
        ]),
        (776, 140, 700, 300, "02", "任务定义与评测", "amber", [
            ("benchmark_tasks", "启动时从 benchmarks/tasks/*/meta.json seed 的 50 道题"),
            ("custom_tasks", "POST /tasks 注册的自定义任务（含工作区规格）"),
            ("experiments", "一次对照实验：统一配置 + 一批任务"),
            ("experiment_items", "实验里的每一题：对应 run_id、状态"),
            ("run_judgements", "LLM Judge 评分：总分 + 三维 + 评语 + token"),
        ]),
        (44, 460, 700, 250, "03", "治理与记忆", "violet", [
            ("memories", "长期记忆：scope / kind / content / keywords / confidence / expires_at"),
            ("memory_audit", "记忆生命周期审计：created / merged / deactivated / expired"),
            ("run_approvals", "审批记录：tool_call_id / decision / actor / risk / 时间"),
        ]),
        (776, 460, 700, 250, "04", "配额", "rose", [
            ("project_quotas", "按项目的配额覆盖：并发数 / 每小时任务数 / 月成本"),
        ]),
    ]
    for x, y, w, h, num, title, color, rows in groups:
        c.section(x, y, w, h, num, title, color)
        ry = y + 62
        for name, desc in rows:
            c.rect(x + 20, ry, w - 40, 36, "#FFFFFF", PALETTE[color]["border"], rx=9, sw=1)
            c.text(x + 32, ry + 15, name, size=11.4, weight=700, fill=PALETTE[color]["dark"], mono=True)
            c.text(x + 32, ry + 30, desc, size=9.4, weight=450, fill="#64748B", maxw=w - 64)
            ry += 40

    c.section(44, 736, 1432, 160, "05", "写入链路：经 Kafka 异步落库而非直接写库的原因", "teal",
              sub="主链路不被观测拖慢；trace-consumer 失败可重放，畸形消息进 DLQ")
    c.chip(64, 792, 330, 70, "Worker / API", [
        "emit → Redis Pub/Sub（SSE）",
        "并 → Kafka agentrun.trace",
    ], color="teal", icon="bolt", label_size=12.0, line_size=9.4)
    c.arrow([(394, 827), (424, 827)], "teal", sw=1.5)
    c.chip(426, 792, 330, 70, "trace-consumer", [
        "按批（100 条 / 0.5s）幂等写入",
        "trace_events 与 token_ledger",
    ], color="teal", icon="layers", label_size=12.0, line_size=9.4)
    c.arrow([(756, 827), (786, 827)], "teal", sw=1.5)
    c.chip(788, 792, 330, 70, "PostgreSQL", [
        "写失败整批重试 → 再失败投 agentrun.trace.dlq",
    ], color="slate", icon="db", label_size=12.0, line_size=9.4)
    c.note(1134, 792, 322, 70, "SSE 是「即时但可丢」；DB 是「稍慢但最终一致」，两者互补",
           color="indigo", icon="eye", size=9.8)

    c.footer("AgentRun · Guide 04 · Data Model")
    return c


# --------------------------------------------------------------------------
# 05 config: who overrides whom
# --------------------------------------------------------------------------


def build_guide_config() -> Canvas:
    c = Canvas(1520, 920)
    c.backdrop()
    c.header(
        "配置体系：四层优先级与覆盖顺序",
        "配置为何未生效：从下往上逐层排查；越往上优先级越高，Profile 为策略上限",
        accent="violet",
        legend=[("默认值", "slate"), ("服务端", "indigo"), ("请求级", "teal"), ("天花板", "rose")],
        tag="guide · 05",
    )

    layers = [
        ("第 1 层 · 代码默认值", "backend/agentrun/runtime_config.py 的 DEFAULT_RUN_CONFIG", [
            "context / limits / verification / memory / planning / tools / approval / git_commit / progress",
            "每个字段都有 clamp 范围，请求传再大也会被夹回合法区间",
        ], "slate", 140),
        ("第 2 层 · 服务端配置", ".env + config/providers.yaml + config/harness.yaml", [
            ".env：AGENTRUN_* 开关、模型 Key、配额默认、角色强制、保留期、OTel",
            "providers.yaml：Provider 列表（mock / deepseek / glm / custom / claude）与单价",
            "harness.yaml：Profile 声明（工具/审批/权限/记忆/插件），按 mtime 热加载",
        ], "indigo", 292),
        ("第 3 层 · 请求级覆盖", "POST /runs 或 /experiments 里的 config 字段", [
            "深度合并到默认值之上；例如 {\"limits\": {\"max_steps\": 24}}",
            "写入 config.harness.explicit 记录「哪些治理项是请求显式设置的」",
        ], "teal", 486),
        ("第 4 层 · Profile 天花板", "config.harness.profile 选一个 Profile（coding / coding_strict / …）", [
            "Profile 开启的审批/验证/受保护路径，请求只能加不能减；循环守卫与并发只能收紧",
            "read_only_analysis 的 memory 开关不能被请求打开；未知插件直接 HarnessConfigError",
        ], "rose", 636),
    ]
    for title, sub, lines, color, y in layers:
        c.section(44, y, 1000, 136 if len(lines) < 3 else 150, "", title, color, sub=sub)
        ly = y + 62
        for ln in lines:
            c.text(64, ly, "· " + ln, size=10.6, weight=450, fill="#334155", maxw=940)
            ly += 21
        if y != 636:
            c.arrow([(544, y + 136), (544, y + 150)], color, sw=1.6, marker=False)

    c.section(1064, 140, 412, 636, "", "优先级顺序", "violet",
              sub="从高到低")
    rules = [
        ("请求显式设置", "config.harness.explicit 里记了 → 请求赢"),
        ("Profile 声明", "profile 里写的 → 作为上限约束请求"),
        ("服务端 .env / yaml", "环境变量与配置文件"),
        ("代码默认值", "兜底，永远存在"),
    ]
    ry = 200
    for title, desc in rules:
        c.chip(1084, ry, 372, 62, title, [desc], color="violet", icon="layers", label_size=11.8, line_size=9.4, bar=False)
        ry += 70
    c.chip(1084, 492, 372, 86, "AGENTRUN_GIT_COMMIT", [
        "只改服务端默认值；请求里显式写",
        "git_commit.enabled 时仍然请求优先",
    ], color="amber", icon="warn", label_size=11.4, line_size=9.2, bar=False)
    c.chip(1084, 590, 372, 86, "Profile 绑定 Provider / 模型", [
        "请求不写 provider 时用 Profile 绑定的；",
        "请求写了则以请求为准",
    ], color="teal", icon="cloud", label_size=11.4, line_size=9.2, bar=False)
    c.chip(1084, 688, 372, 70, "harness.yaml 热加载", [
        "按文件 mtime 自动重载，无需重启",
    ], color="emerald", icon="refresh", label_size=11.4, line_size=9.2, bar=False)

    c.section(44, 792, 1432, 96, "", "一个例子：请求想「关掉审批」会发生什么", "rose",
              sub="Profile=coding_strict（审批开） + 请求 config.approval.enabled=false")
    c.chip(64, 846, 660, 36, "请求：{\"harness\": {\"profile\": \"coding_strict\"}, \"approval\": {\"enabled\": false}}", [
    ], color="rose", icon="warn", label_size=10.4, line_size=9.0, bar=False)
    c.text(760, 868, "→ 实际仍然审批：Profile 的 approval.enabled=true 不可被放宽，explicit 只记录不回退", size=10.8, weight=600, fill=PALETTE["rose"]["dark"])

    c.footer("AgentRun · Guide 05 · Configuration")
    return c


# --------------------------------------------------------------------------
# 06 governance: four questions
# --------------------------------------------------------------------------


def build_guide_governance() -> Canvas:
    c = Canvas(1520, 920)
    c.backdrop()
    c.header(
        "治理的四个问题：身份、工具、修改范围与成本",
        "集中说明权限、审批、配额与脱敏：每个问题都给出配置位置与越界后果",
        accent="rose",
        legend=[("身份", "indigo"), ("工具", "violet"), ("文件", "teal"), ("成本", "amber")],
        tag="guide · 06",
    )

    cards = [
        ("Q1 身份", "角色体系 auth.py", [
            ("角色", "requester / approver / admin / viewer；admin 隐含前两者"),
            ("从哪来", "网关注入 X-AgentRun-Roles / X-AgentRun-Role / X-Forwarded-Groups"),
            ("强制", "AGENTRUN_AUTH_REQUIRE_ROLES=true 时写操作必须满足角色"),
            ("越界", "403；viewer 只能看，requester 不能审批"),
        ], "indigo", 44, 140),
        ("Q2 可用工具", "Profile + 白名单", [
            ("工具面", "Profile.tools 决定模型能看到的 4 个编码工具 + 内置 update_plan/memory/skill/spawn_agent"),
            ("白名单", "WhitelistPolicy 在执行前再拦一次，越权回灌 tool_not_allowed"),
            ("外部 MCP", "只能来自服务端 external_mcp_servers，命名 mcp__server__tool"),
            ("越界", "harness.policy_blocked 事件；模型收到错误后可换方案"),
        ], "violet", 44, 440),
        ("Q3 修改范围", "PermissionPolicy + protected_paths", [
            ("规则", "allow / ask / deny，按工具、路径 glob、命令正则匹配"),
            ("受保护", "tests/**、conftest.py、pytest.ini、.git/**、.env* 写工具直接拦"),
            ("危险命令", "rm -rf、curl/wget 等升级为人工审批或直接拒绝"),
            ("越界", "error_type=protected_path / permission_denied；验证前还会从基线恢复"),
        ], "teal", 776, 140),
        ("Q4 成本上限", "预算 + 配额 + 熔断", [
            ("单次预算", "max_steps / max_run_seconds / max_tokens_per_run / max_cost_usd"),
            ("项目配额", "并发数 / 每小时 run 数 / 月成本，超限创建时 429"),
            ("熔断", "连续失败触发 circuit_breaker；Provider 熔断跳过并冷却"),
            ("越界", "budget_exceeded / step_limit / 429 quota_exceeded"),
        ], "amber", 776, 440),
    ]
    for title, sub, rows, color, x, y in cards:
        c.rect(x + 20, y + 16, 30, 24, PALETTE[color]["main"], "none", rx=8, sw=0)
        c.text(x + 35, y + 32.5, title[0:2], size=9.4, weight=750, fill="#FFFFFF", anchor="middle")
        c.text(x + 60, y + 33, title[3:], size=14.4, weight=750, fill=PALETTE[color]["dark"], maxw=600)
        c.text(x + 60, y + 49, sub, size=10.4, weight=450, fill="#64748B", maxw=600)
        ry = y + 66
        for name, desc in rows:
            c.rect(x + 20, ry, 660, 50, "#FFFFFF", PALETTE[color]["border"], rx=10, sw=1)
            c.text(x + 32, ry + 19, name, size=11.2, weight=700, fill=PALETTE[color]["dark"])
            c.text(x + 32, ry + 37, desc, size=9.6, weight=450, fill="#475569", maxw=636)
            ry += 54

    c.section(44, 744, 1432, 146, "", "横切关注点：审批、脱敏、审计", "slate",
              sub="它们不属于某个问题，但每个问题都会用到")
    cross = [
        ("人工审批", ["命中 approval.tools 整轮暂停", "带 risk 与 preview；超时自动拒绝"], "user"),
        ("职责分离", ["SEPARATE_ACTOR=true 时", "审批人 actor 不能等于提交人"], "lock"),
        ("轨迹脱敏", ["sk- / ghp_ / Bearer / 私钥块", "替换为 [REDACTED]，llm.delta 同样"], "key"),
        ("审计", ["created_by、审批 actor 与 risk", "memory_audit 全部留痕"], "book"),
    ]
    for i, (title, desc, icon) in enumerate(cross):
        c.chip(64 + i * 354, 796, 342, 80, title, desc, color="slate", icon=icon, label_size=11.8, line_size=9.4, bar=False)

    c.footer("AgentRun · Guide 06 · Governance")
    return c


# --------------------------------------------------------------------------
# 07 resume: resume vs replay vs approve
# --------------------------------------------------------------------------


def build_guide_resume() -> Canvas:
    c = Canvas(1520, 900)
    c.backdrop()
    c.header(
        "中断后的恢复方式：续跑、回放与审批恢复",
        "三个动作都从已有状态继续，但使用的数据来源不同",
        accent="amber",
        legend=[("续跑", "teal"), ("回放", "indigo"), ("审批", "amber"), ("检查点", "slate")],
        tag="guide · 07",
    )

    c.section(44, 140, 1432, 170, "01", "检查点中存储的内容", "slate",
              sub="checkpoints 表每一步一行；消息列表是增量的，运行态是全量的")
    ck = [
        ("messages", "规范对话历史（增量编码：只存 messages_delta，读时沿链回放）", "doc"),
        ("modified_files / commands", "改过的文件、执行过的命令——摘要丢了这些也不能丢", "file"),
        ("last_verification", "上次验证结果与失败日志尾部，续跑时注入提示", "check"),
        ("plan", "update_plan 的计划与版本号，压缩后仍保留", "flag"),
        ("tokens / cost_usd", "已消耗的 token 与成本，续跑不会重置预算", "gauge"),
        ("pending_approval", "等待审批时的门控调用与 gated_ids", "pause"),
    ]
    for i, (title, desc, icon) in enumerate(ck):
        x = 64 + (i % 3) * 474
        y = 196 + (i // 3) * 58
        c.chip(x, y, 456, 50, title, [desc], color="slate", icon=icon, label_size=11.6, line_size=9.2, bar=False)

    c.section(44, 326, 456, 430, "02", "续跑 resume", "teal",
              sub="从最新检查点接着跑，模型继续思考")
    c.chip(64, 384, 416, 60, "POST /runs/{id}/resume", [
        "默认自动放宽导致失败的上限：步数 +6 / Token ×2 / 时长 ×2",
    ], color="teal", icon="refresh", label_size=11.8, line_size=9.4)
    c.chip(64, 456, 416, 60, "适用：step_limit / timeout / 取消", [
        "已有 messages 保留，不重放已执行工具，继续调模型",
    ], color="teal", icon="play", label_size=11.8, line_size=9.4)
    c.chip(64, 528, 416, 60, "会花钱：继续消耗 token", [
        "resume_count +1；同一 run 继续累加 token 与成本",
    ], color="amber", icon="gauge", label_size=11.8, line_size=9.4)
    c.note(64, 600, 416, 60, "可传 {config} 覆盖；例如把 max_steps 提到 24 再续",
           color="teal", icon="gear", size=9.8)
    c.note(64, 672, 416, 60, "cancelled 也能续跑：取消只在步骤边界生效，检查点还在",
           color="slate", icon="stop", size=9.8)

    c.section(532, 326, 456, 430, "03", "回放 replay", "indigo",
              sub="用录制的原料重跑，验证代码改动不回归")
    c.chip(552, 384, 416, 60, "full 模式", [
        "LLM 响应 + 工具快照 + 验证结果全部用录制的 → 零成本、确定性",
    ], color="indigo", icon="layers", label_size=11.8, line_size=9.4)
    c.chip(552, 456, 416, 60, "tool_snapshot 模式", [
        "实时调 LLM，工具结果用录制的 → 测模型变化，不重复跑沙箱",
    ], color="indigo", icon="box", label_size=11.8, line_size=9.4)
    c.chip(552, 528, 416, 60, "适用：改了引擎/上下文/提示词后回归", [
        "对比回放结果与原 run 的步骤、工具调用是否一致",
    ], color="indigo", icon="check", label_size=11.8, line_size=9.4)
    c.note(552, 600, 416, 60, "前提：源 run 的 trace 已完全落库，否则返回 409",
           color="amber", icon="warn", size=9.8)
    c.note(552, 672, 416, 60, "回放不产生新成本（full 模式），适合 CI 里当回归测试",
           color="indigo", icon="key", size=9.8)

    c.section(1020, 326, 456, 430, "04", "审批恢复 approve", "amber",
              sub="人点了批准/拒绝后，从暂停点继续")
    c.chip(1040, 384, 416, 60, "POST /runs/{id}/approve", [
        "approved → 执行被门控的工具 → 继续循环；rejected → 回灌 approval_rejected",
    ], color="amber", icon="user", label_size=11.8, line_size=9.4)
    c.chip(1040, 456, 416, 60, "不重复调 LLM", [
        "模型这一轮已经给出了 tool_calls，恢复时直接执行它们",
    ], color="amber", icon="bolt", label_size=11.8, line_size=9.4)
    c.chip(1040, 528, 416, 60, "超时自动拒绝", [
        "approval.timeout_seconds 到期 → approval.expired + run cancelled",
    ], color="amber", icon="clock", label_size=11.8, line_size=9.4)
    c.note(1040, 600, 416, 60, "拒绝不是失败：模型收到 approval_rejected 错误后可换方案继续",
           color="emerald", icon="refresh", size=9.8)
    c.note(1040, 672, 416, 60, "职责分离开启时：审批人 actor 必须不同于提交人",
           color="rose", icon="lock", size=9.8)

    c.section(44, 776, 1432, 92, "", "选择依据", "teal", sub="按目标选择恢复方式")
    c.chip(64, 830, 456, 30, "任务没跑完 → resume", color="teal", icon="refresh", label_size=10.8, bar=False)
    c.chip(532, 830, 456, 30, "想验证改动没回归 → replay", color="indigo", icon="layers", label_size=10.8, bar=False)
    c.chip(1000, 830, 456, 30, "停在审批 → approve", color="amber", icon="user", label_size=10.8, bar=False)

    c.footer("AgentRun · Guide 07 · Resume & Replay")
    return c


# --------------------------------------------------------------------------
# 08 events: one run's timeline and where events go
# --------------------------------------------------------------------------


def build_guide_events() -> Canvas:
    c = Canvas(1520, 900)
    c.backdrop()
    c.header(
        "事件与可观测：一条时间线，三路去向",
        "说明前端时间线的来源，以及 Kafka 不可用时的数据去向",
        accent="rose",
        legend=[("SSE 即时", "indigo"), ("Kafka 落库", "amber"), ("指标", "teal"), ("治理事件", "violet")],
        tag="guide · 08",
    )

    c.section(44, 140, 860, 460, "01", "一次 run 的事件时间线（真实形状）", "indigo",
              sub="seq 单调递增；llm.delta 只在 SSE 里，不落库")
    timeline = [
        ("run.started", "任务开始：task_id / profile / provider / model", "indigo"),
        ("context.built", "上下文构建完成：消息数 / token / 是否压缩", "indigo"),
        ("memory.retrieved", "召回了几条记忆（bm25 模式与分数）", "violet"),
        ("llm.response", "模型回复：content / tool_calls / usage / 成本", "indigo"),
        ("tool.call", "要调哪个工具、参数、风险等级", "amber"),
        ("tool.result", "工具输出、是否报错、耗时", "amber"),
        ("checkpoint.saved", "检查点落库：step / 消息数 / 已改文件", "slate"),
        ("verification.result", "隐藏单测结果：passed / 退出码 / 输出尾部", "teal"),
        ("run.finished", "终态：succeeded / failed / cancelled + 汇总", "emerald"),
    ]
    ty = 196
    for i, (name, desc, color) in enumerate(timeline):
        c.raw(f'<circle cx="78" cy="{ty + 20}" r="5.5" fill="{PALETTE[color]["main"]}"/>')
        if i < len(timeline) - 1:
            c.raw(f'<line x1="78" y1="{ty + 26}" x2="78" y2="{ty + 44}" stroke="#CBD5E1" stroke-width="1.4"/>')
        c.text(98, ty + 16, name, size=11.4, weight=700, fill=PALETTE[color]["dark"], mono=True)
        c.text(98, ty + 31, desc, size=9.6, weight=450, fill="#64748B", maxw=780)
        ty += 44

    c.section(924, 140, 552, 460, "02", "事件的三路去向", "amber",
              sub="emit() 一次调用，分别决定谁收到")
    c.chip(944, 196, 512, 74, "① Redis Pub/Sub → SSE", [
        "前端 /runs/{id}/stream 立即收到；断线重连先收 snapshot",
        "llm.delta 只走这一路（publish_trace=False）",
    ], color="indigo", icon="bolt", label_size=12.0, line_size=9.4)
    c.arrow([(1200, 270), (1200, 286)], "amber", sw=1.4)
    c.chip(944, 288, 512, 74, "② Kafka agentrun.trace → trace_events", [
        "批量缓冲（16 条 / 0.5s，步边界与终态强制 flush）",
        "trace-consumer 批量幂等落库；失败重试，再失败进 DLQ",
    ], color="amber", icon="layers", label_size=12.0, line_size=9.4)
    c.arrow([(1200, 362), (1200, 378)], "teal", sw=1.4)
    c.chip(944, 380, 512, 74, "③ 同一份数据聚合出指标", [
        "GET /metrics 输出 Prometheus 文本：运行数、token、成本、待审批",
        "OpenTelemetry（可选）：run / llm.call / tool.call 三个 span",
    ], color="teal", icon="gauge", label_size=12.0, line_size=9.4)
    c.note(944, 466, 512, 60, "脱敏：写入前 redact_payload 处理字符串与敏感键；llm.delta 也先脱敏再发",
           color="rose", icon="key", size=9.8)
    c.note(944, 536, 512, 52, "事件清单见 GET /api/v1/meta 的 event_types",
           color="slate", icon="book", size=9.8)

    c.section(44, 616, 1432, 210, "03", "前端时间线的阅读方式", "emerald",
              sub="控制台「任务详情」页：左边时间线，右边检查点/Token/验证/审批")
    reads = [
        ("筛选芯片", ["模型 / 工具 / 治理 / 系统", "四类过滤，带数量角标"], "eye"),
        ("llm.delta 折叠", ["同 step+kind 连续增量合并", "显示「已合并 N 段」"], "layers"),
        ("审批横幅", ["waiting_approval 时顶部出现", "批准/拒绝按钮与风险预览"], "user"),
        ("计划卡片", ["update_plan 渲染成待办清单", "勾选状态来自运行态"], "flag"),
        ("成本卡片", ["token / cost_usd / 步数 / 耗时", "一眼看这次花了多少"], "gauge"),
    ]
    for i, (title, desc, icon) in enumerate(reads):
        c.chip(64 + i * 282, 666, 268, 88, title, desc, color="emerald", icon=icon, label_size=11.4, line_size=9.2, bar=False)
    c.note(64, 760, 1392, 42, "轨迹接口：GET /runs/{id}/trace?after_id=N&limit=2000（增量拉取，返回 last_id / has_more）",
           color="slate", icon="search", size=10.0)

    c.footer("AgentRun · Guide 08 · Events & Observability")
    return c


# --------------------------------------------------------------------------
# 09 failures: 14 reasons and where to look
# --------------------------------------------------------------------------


def build_guide_failures() -> Canvas:
    c = Canvas(1520, 1020)
    c.backdrop()
    c.header(
        "failure_reason 对照表",
        "先查看 run.failure_reason，再按图定位排查入口与处理方式；多数失败源于配置或环境问题",
        accent="rose",
        legend=[("模型/Provider", "indigo"), ("预算/循环", "amber"), ("环境/沙箱", "teal"), ("安全/审批", "violet"), ("系统", "slate")],
        tag="guide · 09",
    )

    rows = [
        ("step_limit", "步数用完", "amber", "current_step 到 max_steps；轨迹最后几步在重复验证", "resume（自动 +6 步）或调大 max_steps"),
        ("budget_exceeded", "token 或成本超预算", "amber", "run.result.tokens / cost_usd 触顶", "resume 会翻倍预算，或调大 limits"),
        ("timeout", "总时长超 max_run_seconds", "amber", "started_at 到终态超过 900s", "resume 会翻倍时长；长任务调大该值"),
        ("test_failed", "隐藏单测没过且模型放弃", "rose", "verification.result 的 output 尾部", "看失败日志；续跑让它继续改"),
        ("tool_loop", "连续同工具同参数被守卫拦截 3 次", "amber", "guard.tool_loop 事件里的 signature", "换模型/提示词；确认工具返回是否让它困惑"),
        ("circuit_breaker", "工具连续基础设施失败", "teal", "circuit_breaker.tripped 事件", "检查 MCP / 沙箱容器是否健康"),
        ("context_overflow", "上下文超限且深压缩重试仍失败", "indigo", "context.overflow_retry 事件", "调小 keep_recent_rounds 或换更大窗口模型"),
        ("rate_limited", "Provider 限流等待超时", "indigo", "llm.retry 事件与 Provider rate_limit", "调大 rate_limit 或换 Provider / 加 fallback"),
        ("llm_error", "模型调用重试耗尽", "indigo", "llm.retry / worker 日志", "看 Provider 状态与 /providers/health"),
        ("auth_error", "API Key 无效或缺失", "indigo", "/providers 的 api_key_configured", "填 .env 的 Key 后重启容器"),
        ("invalid_request", "请求参数被 Provider 拒绝", "indigo", "worker 日志里的响应体", "检查模型名、max_tokens、tools 格式"),
        ("provider_config", "Provider 配置错误", "indigo", "启动日志 / ProviderConfigError", "检查 providers.yaml 与 type"),
        ("sandbox_error", "沙箱或 MCP 不可用", "teal", "worker 日志 / docker ps", "检查 mcp-server、docker.sock、沙箱镜像"),
        ("approval_gate_error", "审批门控自身异常", "violet", "approval.* 事件与检查点 pending_approval", "看 run_approvals 与 worker 日志"),
        ("cancelled", "被用户取消", "slate", "cancel_requested_at / run.cancelled", "可从检查点 resume"),
        ("approval_timeout", "审批超时自动拒绝", "slate", "approval.expired / run_approvals", "调大 approval.timeout_seconds 后重提"),
        ("internal_error", "未预期异常", "slate", "worker 日志 traceback", "带 traceback 提 issue"),
    ]
    y = 138
    for name, meaning, color, look, fix in rows:
        c.rect(44, y, 1432, 42, "#FFFFFF", PALETTE[color]["border"], rx=10, sw=1)
        c.raw(f'<rect x="44" y="{y + 6}" width="4" height="34" rx="2" fill="{PALETTE[color]["main"]}"/>')
        c.text(64, y + 26, name, size=10.6, weight=700, fill=PALETTE[color]["dark"], mono=True)
        c.text(246, y + 19, meaning, size=10.0, weight=600, fill="#1E293B", maxw=280)
        c.text(560, y + 19, "看：" + look, size=9.4, weight=450, fill="#475569", maxw=500)
        c.text(1080, y + 19, "办：" + fix, size=9.4, weight=450, fill="#475569", maxw=380)
        y += 46

    c.note(64, y + 6, 1392, 34, "排障顺序：GET /runs/{id} 看 failure_reason → GET /runs/{id}/trace 看最后 20 条事件 → docker logs app-worker-1",
           color="slate", icon="search", size=10.0)
    c.footer("AgentRun · Guide 09 · Failure Reasons")
    return c


# --------------------------------------------------------------------------
# 10 testing: the five layers
# --------------------------------------------------------------------------


def build_guide_testing() -> Canvas:
    c = Canvas(1520, 880)
    c.backdrop()
    c.header(
        "测试体系：五层验证的职责与运行方式",
        "修改前先确认改动对应哪一层测试；CI 中建议至少运行前两层与 mock e2e",
        accent="emerald",
        legend=[("单元", "teal"), ("基准", "amber"), ("端到端", "indigo"), ("真实模型", "violet"), ("稳定性", "rose")],
        tag="guide · 10",
    )

    layers = [
        ("L1 · 单元测试（127 项）", "pytest -q", "teal", [
            "不连数据库、不连模型；用假 Provider、假 Redis、内存对象",
            "覆盖：上下文压缩、Harness 上限、权限规则、Provider 翻译、检查点编解码、事件批量、熔断、Skills、子 Agent…",
            "秒级反馈；改任何模块先跑它",
        ], "最常用 · 必跑"),
        ("L2 · 基准校验（50 题）", "python benchmarks/build_tasks.py --validate", "amber", [
            "校验 50 道题的 starter 必失败、fixed 必通过，failures=0",
            "改 benchmarks/ 或沙箱验证逻辑后跑",
        ], "改基准/验证时跑"),
        ("L3 · Mock 端到端（36 项）", "python scripts/e2e_smoke.py --base-url ... --roles admin,approver,requester", "indigo", [
            "对部署好的服务跑：幂等、回放、续跑、取消、SSE、实验+Judge、审批、插件、只读、配额、子 Agent、git、progress、角色、指标…",
            "不花钱；验证整条链路接线是否正确",
        ], "部署后必跑"),
        ("L4 · 真实模型端到端（10 项）", "python scripts/e2e_real_model.py --base-url ... --provider custom", "violet", [
            "真实模型修 py-fix-001 并通过隐藏单测；diff、轨迹、seq、检查点、回放、严格审批、职责分离",
            "验证模型能够正确调用工具，审批恢复流程可正常执行",
        ], "接模型后跑"),
        ("L5 · 稳定性巡检（6 项）", "python scripts/e2e_stability.py --base-url ... --provider custom", "rose", [
            "Provider 主动探测、记忆 BM25 轨迹、真实模型子 Agent、3 并发 run、运行中取消、审批超时",
            "验证并发、取消、超时等边界",
        ], "上线前跑"),
    ]
    y = 148
    for title, cmd, color, lines, tag in layers:
        h = 128
        c.section(44, y, 1432, h, "", title, color, note=tag)
        c.text(64, y + 78, "$ " + cmd, size=10.0, weight=600, fill="#334155", mono=True, maxw=900)
        ly = y + 98
        for ln in lines:
            c.text(64, ly, "· " + ln, size=9.6, weight=450, fill="#475569", maxw=1360)
            ly += 16
        y += h + 12

    c.note(64, 846, 1392, 30, "本机跑单测（Windows 示例）：cd backend && pytest -q；前端类型检查：cd frontend && npx tsc --noEmit",
           color="slate", icon="terminal", size=9.8)
    c.footer("AgentRun · Guide 10 · Testing")
    return c


BUILDERS = {
    "guide-concepts": build_guide_concepts,
    "guide-journey": build_guide_journey,
    "guide-deploy": build_guide_deploy,
    "guide-data": build_guide_data,
    "guide-config": build_guide_config,
    "guide-governance": build_guide_governance,
    "guide-resume": build_guide_resume,
    "guide-events": build_guide_events,
    "guide-failures": build_guide_failures,
    "guide-testing": build_guide_testing,
}


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    total_warnings = 0
    for name, builder in BUILDERS.items():
        canvas = builder()
        svg = canvas.render()
        path = OUT_DIR / f"{name}.svg"
        path.write_text(svg, encoding="utf-8")
        print(f"[ok] docs/assets/{path.name}  {canvas.w}x{canvas.h}  {len(svg) // 1024} KB")
        for warning in canvas.warnings:
            total_warnings += 1
            print(f"     ! {warning}")
    print(f"\n{len(BUILDERS)} guide diagrams written, {total_warnings} layout warning(s)")
    return 1 if total_warnings else 0


if __name__ == "__main__":
    sys.exit(main())
