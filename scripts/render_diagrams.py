"""Render the documentation diagram set (docs/assets/*.svg).

Run ``python scripts/render_diagrams.py`` from the repo root. Every diagram is
generated from code so the docs never drift from the implementation, and the
overflow lint at the end reports (and fails on) labels that do not fit their
card.
"""

from __future__ import annotations

import sys
from pathlib import Path

from diagram_kit import Canvas, PALETTE, est_width

OUT_DIR = Path(__file__).resolve().parent.parent / "docs" / "assets"

META: dict[str, dict[str, str]] = {
    "architecture": {
        "title": "AgentRun 架构总览",
        "subtitle": "精简内核 + 可插拔 Harness：模型负责思考，Harness 负责约束、执行、验证与沉淀",
    },
    "harness": {
        "title": "Harness 治理层：声明式 Profile 与策略上限",
        "subtitle": "Profile 是服务端策略上限（ceiling），请求只能收紧不能放宽；插件与外部 MCP 只来自服务端配置",
    },
    "memory": {
        "title": "记忆系统设计：长期记忆 + /memories 文件记忆",
        "subtitle": "任务沉淀进 PostgreSQL 记忆表，Agent 用 memory 工具读写虚拟文件系统，两者在上下文尾部汇合",
    },
    "tools": {
        "title": "工具策略设计：注册表、白名单与分层决策链",
        "subtitle": "每一次 tool_call 都要穿过参数校验 → 权限规则 → 白名单 → 插件策略 → 循环守卫 → 审批门控",
    },
    "approval": {
        "title": "审批与状态机：Human-in-the-loop 治理闭环",
        "subtitle": "高风险工具在沙箱外暂停为 waiting_approval，带风险分级与预览交由人工裁决，超时自动拒绝",
    },
    "context": {
        "title": "上下文工程：五阶段预算压缩与稳定前缀",
        "subtitle": "完整轮次回收不拆散 tool_call 配对；易变状态移到尾部动态消息，system 前缀保持稳定以命中 prompt cache",
    },
    "sandbox": {
        "title": "安全与沙箱：三层防线 + 验证完整性",
        "subtitle": "工作区边界、命令权限、容器隔离层层收口；验证前从可信基线恢复受保护文件并检测篡改",
    },
    "provider": {
        "title": "Provider 适配、容错链与成本核算",
        "subtitle": "统一内部消息协议屏蔽厂商差异；限流/超时/5xx 自动降级；按实际应答方单价计费并触发预算熔断",
    },
    "eval": {
        "title": "评测闭环：基准任务、双层评估与对照实验",
        "subtitle": "L1 隐藏单测确定性判定通过率，L2 独立 LLM Judge 评正确性/回归/解释质量，A/B 输出 B−A 变化量",
    },
    "tasks": {
        "title": "任务接入：自定义任务与工作区物化",
        "subtitle": "benchmark 与自定义任务共用一条执行链路；工作区来源四选一，运行时同时落一份可信基线供验证使用",
    },    "subagent": {
        "title": "子 Agent：spawn_agent 独立上下文与只读工具白名单",
        "subtitle": "子循环拥有独立消息上下文与预算，只回传摘要；CHILD_ALLOWED_TOOLS 硬白名单让嵌套与写操作结构上不可能",
    },
    "streaming": {
        "title": "流式输出：SSE 增量 → 合并节流 → 前端折叠展示",
        "subtitle": "Provider 逐 token 回传，引擎按 400 字符 / 250ms 合并为 llm.delta（只走 SSE 不落 trace 表），前端按 step+kind 折叠成一条",
    },
    "git": {
        "title": "git 集成：baseline 提交与成功后自动提交",
        "subtitle": "开启 git_commit 后运行开始建仓库基线，成功后禁用 hooks、固定身份提交改动并记录 commit 与逐文件 patch",
    },
    "telemetry": {
        "title": "可观测性：OpenTelemetry Span、Prometheus 指标与轨迹脱敏",
        "subtitle": "OTLP/HTTP 可选导出 run / llm.call / tool.call span，关闭时 no-op；/metrics 输出运行、Token、成本、工具与失败维度",
    },
}


def _label(c: Canvas, x: float, y: float, text: str, color: str = "slate", size: float = 9.6) -> None:
    """Small directional label sitting on top of an arrow."""
    w = est_width(text, size) + 14
    c.rect(x - w / 2, y - size - 3, w, size + 8, "#FFFFFF", PALETTE[color]["border"], rx=6, sw=0.9)
    c.text(x, y, text, size=size, weight=600, fill=PALETTE[color]["dark"], anchor="middle")


# --------------------------------------------------------------------------
# 01 architecture overview
# --------------------------------------------------------------------------


def build_architecture() -> Canvas:
    c = Canvas(1520, 1376)
    c.backdrop()
    c.header(
        META["architecture"]["title"],
        META["architecture"]["subtitle"],
        accent="indigo",
        legend=[("同步请求", "indigo"), ("异步事件", "amber"), ("治理策略", "violet"), ("状态存储", "slate"), ("工具执行", "sky")],
        tag="v0.2 · 内部平台版",
    )

    # 01 clients
    c.section(44, 132, 1432, 92, "01", "客户端 CLIENTS", "blue")
    clients = [
        ("React 观测控制台", "eye", "SSE · 审批 · 成本"),
        ("HTTP API / OpenAPI", "link", "幂等 · 续跑 · 回放"),
        ("业务系统 / CI 流水线", "plug", "POST /runs"),
        ("CLI / 评测脚本", "terminal", "e2e_smoke.py"),
    ]
    for i, (title, icon, badge) in enumerate(clients):
        c.chip(64 + i * 354, 172, 342, 42, title, color="blue", icon=icon, label_size=12.6,
               lines=(), badge=badge, badge_color="blue")

    # 02 access
    c.arrow([(760, 224), (760, 246)], "indigo", sw=1.8)
    c.section(44, 248, 1432, 124, "02", "接入层 · FastAPI", "indigo",
              note="可选 X-API-Key / Bearer 鉴权 · CORS 读配置")
    c.chip(64, 294, 690, 64, "REST 接入 · /api/v1", [
        "任务创建/查询/取消/续跑/审批/回放 · 自定义任务 · 实验 · 记忆 · 指标",
    ], color="indigo", icon="gear", label_size=13.4, line_size=11.2)
    c.chip(774, 294, 682, 64, "SSE 实时推送 · /runs/{id}/stream", [
        "Redis Pub/Sub 订阅 → snapshot + run_event + end，断线自动快照补偿",
    ], color="indigo", icon="bolt", label_size=13.4, line_size=11.2)

    # 03 kafka
    c.arrow([(760, 372), (760, 394)], "amber", sw=1.8)
    c.section(44, 396, 1432, 104, "03", "异步任务总线 · Kafka (KRaft)", "amber",
              note="生产/消费解耦，Worker 池按并发上限控速")
    kw = (1432 - 40 - 3 * 12) / 4
    for i, (title, sub, icon) in enumerate([
        ("agentrun.runs", "任务派发 / 重派", "route"),
        ("agentrun.trace", "轨迹事件 + Token 账本", "layers"),
        ("Trace Consumer", "独立消费组 · 批量幂等落库", "db"),
        ("runs.dlq / trace.dlq", "毒消息隔离，不阻塞主链路", "shield_x"),
    ]):
        c.chip(64 + i * (kw + 12), 442, kw, 46, title, [sub], color="amber", icon=icon,
               label_size=12.2, line_size=10.4)

    # 04 execution
    c.arrow([(760, 500), (760, 522)], "teal", sw=1.8)
    c.section(44, 524, 1432, 434, "04", "执行层 · Worker 消费池（并发控速）", "teal",
              sub="Redis 租约锁防重 · 心跳与对账 reconcile · 步内后台心跳 · 检查点持久化",
              note="每次 run 一个隔离沙箱")

    # worker column
    c.rect(64, 590, 240, 350, "#FFFFFF", PALETTE["teal"]["border"], rx=14, sw=1.2)
    c.text(82, 615, "Worker 生命周期", size=13.4, weight=750, fill=PALETTE["teal"]["dark"])
    worker_items = [
        ("租约锁 · 幂等", "Redis SET NX 防重复执行", "lock"),
        ("心跳 + 对账", "失联 running 重派发", "clock"),
        ("续跑 · 回放编排", "从最新检查点恢复", "refresh"),
        ("审批超时回收", "到期自动拒绝并取消", "stop"),
        ("终态后处理", "记忆沉淀 · Judge 触发", "spark"),
    ]
    wy = 628
    for title, sub, icon in worker_items:
        c.chip(80, wy, 208, 56, title, [sub], color="teal", icon=icon, label_size=12.2, line_size=10.0, bar=False)
        wy += 62

    # engine column
    c.rect(336, 590, 430, 350, "#FFFFFF", "#5EEAD4", rx=14, sw=1.6)
    c.text(356, 615, "精简内核 · AgentEngine", size=13.4, weight=750, fill=PALETTE["teal"]["dark"])
    c.text(356, 631, "只做编排；治理决策全部外置到 Harness", size=10.2, weight=450, fill="#64748B")
    steps = [
        ("01", "上下文构建", "预算压缩 + 状态注入 + 稳定前缀"),
        ("02", "Redis + Lua 限流", "RPM / TPM 滑窗预占配额"),
        ("03", "调用 LLM", "OpenAI 兼容 · 退避重试 · fallback"),
        ("04", "工具执行", "策略链 → ToolProxy → 快照录制"),
        ("05", "自动验证", "隐藏测试 · 失败日志回灌"),
        ("06", "检查点", "规范消息 + 运行态持久化"),
    ]
    sy = 644
    for idx, (num, title, sub) in enumerate(steps):
        c.rect(354, sy, 394, 42, "#F0FDFA", "#CCFBF1", rx=9, sw=1)
        c.raw(f'<circle cx="372" cy="{sy + 21}" r="10" fill="{PALETTE["teal"]["dark"]}"/>')
        c.text(372, sy + 24.8, num, size=8.6, weight=750, fill="#FFFFFF", anchor="middle")
        c.text(390, sy + 18, title, size=11.6, weight=680, fill="#134E4A")
        c.text(390, sy + 32, sub, size=9.4, weight=450, fill="#5B7C7A", maxw=340)
        if idx < len(steps) - 1:
            c.arrow([(551, sy + 42), (551, sy + 47)], "teal", sw=1.4)
        sy += 47

    c.arrow([(308, 762), (332, 762)], "teal", both=True, sw=1.8)
    c.arrow([(770, 762), (806, 762)], "violet", both=True, sw=1.8)

    # harness column
    c.rect(810, 590, 646, 350, PALETTE["violet"]["soft"], "#C4B5FD", rx=14, sw=1.6)
    c.text(830, 615, "Harness Runtime · 可插拔治理层", size=13.4, weight=750, fill=PALETTE["violet"]["dark"])
    c.text(830, 631, "Profile 声明式组合 → Policies + Hooks + Plugins + Registry", size=10.2, weight=450, fill="#64748B")
    harness_cards = [
        ("Approval Gate", "风险分级 + 预览 + 超时自动拒绝", "user"),
        ("Permission Policy", "allow / ask / deny + 受保护路径", "shield_check"),
        ("Loop Guard", "同工具同参数重复调用拦截", "refresh"),
        ("Tool Registry", "内置 + 外部 MCP（mcp__server__*）", "box"),
        ("Memory Policy", "长期记忆 + /memories 工具", "book"),
        ("Hook Bus", "tool.pre / post / stop_check 决策", "bolt"),
        ("Context Manager", "五阶段压缩 + 模型摘要折叠", "scissors"),
        ("Risk & Redaction", "审批预览 + 轨迹脱敏", "key"),
    ]
    for i, (title, desc, icon) in enumerate(harness_cards):
        col, row = i % 2, i // 2
        cx = 830 + col * 314
        cy = 644 + row * 65
        c.chip(cx, cy, 300, 57, title, [desc], color="violet", icon=icon, label_size=12.2, line_size=9.9, bar=False)
    c.rect(830, 908, 614, 26, "#EDE9FE", "#DDD6FE", rx=8, sw=1)
    c.text(1137, 918.0, "Hooks: run.start · llm.* · tool.pre/post · approval · stop_check · memory.updated · run.finish",
           size=9.6, weight=550, fill="#5B21B6", anchor="middle", maxw=596)
    c.text(1137, 932.0, "Sub-Agent spawn_agent · 流式 llm.delta · git 提交 · 进度契约 · 角色 · OTel",
           size=9.4, weight=550, fill="#0F766E", anchor="middle", maxw=596)

    # links to bottom columns
    c.arrow([(300, 958), (276, 986)], "slate", dash="4 5", sw=1.4)
    c.arrow([(760, 958), (760, 986)], "sky", dash="4 5", sw=1.4)
    c.arrow([(1220, 958), (1244, 986)], "rose", dash="4 5", sw=1.4)

    col_y, col_h, col_w = 990, 336, 464
    for x, num, title, color in [
        (44, "05", "状态与存储 · PostgreSQL / Redis", "slate"),
        (528, "06", "模型 · 工具 · 沙箱", "sky"),
        (1012, "07", "轨迹与评测闭环", "rose"),
    ]:
        c.section(x, col_y, col_w, col_h, num, title, color)

    # storage
    c.chip(64, 1038, 424, 92, "PostgreSQL 16", [
        "runs · checkpoints · tool_snapshots · trace_events · token_ledger",
        "memories · approvals · custom_tasks · experiments · judgements",
    ], color="slate", icon="db", label_size=13.4, line_size=10.2)
    c.chip(64, 1140, 424, 86, "Redis", [
        "幂等键 · 租约锁 · 取消标记 · 事件序号 · Pub/Sub 频道",
        "RPM / TPM Lua 滑动窗口 · 单次预占配额",
    ], color="rose", icon="bolt", label_size=13.4, line_size=10.2)
    c.chip(64, 1236, 424, 58, "Trace Consumer → PG", [
        "Kafka trace 批量幂等写入（失败批次进 DLQ）",
    ], color="amber", icon="layers", label_size=12.6, line_size=10.0)

    # model / tools / sandbox
    c.chip(548, 1038, 424, 66, "LLM Provider 适配", [
        "OpenAI 兼容：DeepSeek / GLM / Qwen / vLLM / Mock",
        "fallback 链 · Profile 绑定模型 · 成本核算",
    ], color="blue", icon="cloud", label_size=13.0, line_size=9.9)
    c.arrow([(760, 1104), (760, 1118)], "sky", sw=1.5)
    c.chip(548, 1120, 424, 76, "MCP Server（FastMCP）", [
        "search_code · read_file · edit_file · run_command",
        "verify_task · cleanup_sandbox · 外部 MCP 联邦",
        "内置 update_plan / memory 由引擎侧拦截",
    ], color="sky", icon="plug", label_size=13.0, line_size=9.8)
    c.arrow([(760, 1196), (760, 1210)], "sky", sw=1.5)
    c.chip(548, 1212, 424, 84, "Docker 沙箱（每次运行独立）", [
        "禁网 · 只读根文件系统 · 1 CPU / 512MB / 64 PID",
        "超时终止 · 容器上限 · 可选非 root · 受保护文件篡改检测",
    ], color="teal", icon="box", label_size=13.0, line_size=9.8)

    # eval
    c.chip(1032, 1038, 424, 62, "Benchmark · 50 题 / 10 类缺陷", [
        "仓库快照 + Issue + 隐藏单测 + 确定性 Mock 计划",
    ], color="rose", icon="flag", label_size=13.0, line_size=9.9)
    c.arrow([(1244, 1100), (1244, 1114)], "rose", sw=1.5)
    c.chip(1032, 1116, 424, 76, "双层评估", [
        "L1 隐藏单测确定性判定通过率",
        "L2 独立 LLM Judge：正确性 / 回归 / 解释质量",
    ], color="rose", icon="shield_check", label_size=13.0, line_size=9.9)
    c.arrow([(1244, 1192), (1244, 1206)], "rose", sw=1.5)
    c.chip(1032, 1208, 424, 84, "对照实验 + A/B 对比", [
        "批量提交 · 通过率 / Token / 耗时 / 失败归因",
        "确定性回放回归验证 · B−A 变化量",
    ], color="fuchsia", icon="target", label_size=13.0, line_size=9.8)

    c.footer("AgentRun · Thin Core + Pluggable Harness · 架构总览 · Alembic 迁移 · OpenTelemetry 可选")
    return c


# --------------------------------------------------------------------------
# 02 harness governance layer
# --------------------------------------------------------------------------


def build_harness() -> Canvas:
    c = Canvas(1520, 900)
    c.backdrop()
    c.header(META["harness"]["title"], META["harness"]["subtitle"], accent="violet",
             legend=[("服务端配置", "violet"), ("请求可收紧", "teal"), ("不可放宽", "rose")])

    c.section(44, 140, 560, 330, "01", "策略上限（ceiling）语义", "violet",
              sub="Profile 声明下限约束，请求只能在这条线上继续收紧")
    rows = [
        ("审批门控", "Profile 开启后不可关闭；可追加审批工具", "lock"),
        ("自动验证", "Profile 要求验证时，请求不能关掉", "shield_check"),
        ("循环守卫", "阈值只能调小，不能调大", "refresh"),
        ("只读并发", "只能关掉，不能开启 Profile 未允许的并发", "pause"),
        ("记忆开关", "关闭类 Profile 不可通过请求打开", "book"),
        ("受保护路径", "请求不可缩减 protected_paths 列表", "shield_x"),
    ]
    ry = 196
    for title, desc, icon in rows:
        c.chip(64, ry, 520, 40, title, [desc], color="violet", icon=icon, label_size=11.8, line_size=9.8, bar=False)
        ry += 42
    c.note(64, 428, 520, 30, "请求里真正传入的治理项记录在 config.harness.explicit，便于审计", color="violet", icon="eye", size=10.2)

    c.section(624, 140, 420, 330, "02", "Profile 声明字段", "indigo",
              sub="config/harness.yaml · 按 mtime 热加载")
    fields = [
        ("tools / read_only_tools", "工具白名单与只读集合"),
        ("mcp_tools", "外部 MCP 工具名或 mcp__server__*"),
        ("plan_tool / verification", "计划工具与自动验证开关"),
        ("memory", "enabled / write_enabled / tool / scope_mode"),
        ("approval", "enabled / tools / timeout_seconds"),
        ("permissions", "allow / ask / deny（工具 / 路径 / 命令）"),
        ("protected_paths", "写工具硬拦截 + 验证前从基线恢复"),
        ("loop_guard / parallelism", "重复调用阈值与只读并发"),
        ("prompt_preset / plugins", "提示词预设与插件白名单"),
    ]
    fy = 196
    for title, desc in fields:
        c.rect(644, fy, 380, 28, "#FFFFFF", PALETTE["indigo"]["border"], rx=8, sw=1)
        c.text(656, fy + 11.5, title, size=10.4, weight=680, fill=PALETTE["indigo"]["dark"], maxw=356)
        c.text(656, fy + 23.5, desc, size=9.0, weight=450, fill="#64748B", maxw=356)
        fy += 30

    c.section(1064, 140, 412, 330, "03", "四个内置 Profile", "teal",
              sub="换业务只换配置，不改引擎代码")
    profiles = [
        ("coding", "默认：4 个编码工具 + 验证 + 记忆 + 计划", "emerald"),
        ("coding_strict", "写操作全审批 + 危险命令 deny 规则", "amber"),
        ("coding_audit", "默认能力 + audit_log 示例插件", "sky"),
        ("read_only_analysis", "只读检索/阅读，无验证无记忆", "slate"),
    ]
    py = 196
    for name, desc, color in profiles:
        c.chip(1084, py, 372, 60, name, [desc], color=color, label_size=12.2, line_size=10.0, bar=False)
        py += 66

    c.section(44, 490, 760, 360, "04", "装配链路：一次 run 的治理对象如何组装", "teal",
              sub="resolve_harness(config, settings) → HarnessRuntime")
    chain = [
        ("读取 harness.yaml", "解析 + 环境变量插值 + mtime 缓存", "file"),
        ("选 Profile", "请求 config.harness.profile，缺省用 default_profile", "flag"),
        ("_resolve_overrides", "ceiling 语义合并请求配置，产出 effective config", "shield_check"),
        ("校验插件 / 外部工具", "只接受 allowed_plugins 与已发现的外部 MCP 工具", "key"),
        ("构建策略对象", "Approval / Whitelist / Permission / LoopGuard / Parallelism", "gear"),
        ("加载插件 + Hook", "PluginContext.on() / add_tool_policy() / emit_event()", "plug"),
    ]
    ay = 556
    for i, (title, desc, icon) in enumerate(chain):
        c.chip(64, ay, 720, 42, title, [desc], color="teal", icon=icon, label_size=11.8, line_size=9.6, bar=False)
        if i < len(chain) - 1:
            c.arrow([(424, ay + 42), (424, ay + 50)], "teal", sw=1.4)
        ay += 50

    c.section(824, 490, 652, 360, "05", "Hook 事件与插件扩展点", "amber",
              sub="错误隔离 · 5s 超时 · 优先级短路 · 可注销")
    hooks = [
        ("run.start", "任务开始", "play", False),
        ("context.built", "上下文构建完成", "layers", False),
        ("llm.request", "调用模型前", "cloud", False),
        ("llm.response", "模型返回后", "spark", False),
        ("tool.pre", "决策：阻断/改写参数", "shield", True),
        ("tool.after", "工具结果后处理", "check", False),
        ("tool.post", "决策：改写结果", "bolt", True),
        ("approval.required", "进入审批门控", "user", False),
        ("verification.finished", "验证完成", "shield_check", False),
        ("memory.updated", "memory 工具写入", "book", False),
        ("stop_check", "决策：否决最终回复", "stop", True),
        ("run.finish", "任务终态", "flag", False),
    ]
    for i, (name, desc, icon, decisive) in enumerate(hooks):
        col, row = i % 2, i // 2
        hx = 844 + col * 316
        hy = 556 + row * 44
        c.chip(hx, hy, 300, 38, name, [], color="amber" if decisive else "violet", icon=icon,
               label_size=11.0, bar=False, badge=desc, badge_color="amber" if decisive else "slate")

    c.note(844, 824, 616, 28, "★ 琥珀色为决策类 Hook：返回值可阻断调用、改写参数或否决最终回复",
           color="amber", icon="spark", size=10.0)
    c.note(844, 858, 616, 28, "③ 新增：Sub-Agent 子循环 · 流式 llm.delta · git 提交 · 进度契约 · 角色校验 · OTel span",
           color="teal", icon="spark", size=10.0)
    c.footer("AgentRun · Harness Runtime")
    return c


# --------------------------------------------------------------------------
# 03 memory system
# --------------------------------------------------------------------------


def build_memory() -> Canvas:
    c = Canvas(1520, 900)
    c.backdrop()
    c.header(META["memory"]["title"], META["memory"]["subtitle"], accent="violet",
             legend=[("写入/沉淀", "emerald"), ("召回/注入", "blue"), ("memory 工具", "fuchsia"), ("治理边界", "rose")])

    c.section(44, 140, 464, 320, "01", "长期记忆 · 写入与沉淀", "emerald",
              sub="worker 终态后处理，只沉淀可信经验")
    write_items = [
        ("触发时机", "终态后写回：验证通过的成功经验 / 任务级失败教训", "flag"),
        ("过滤规则", "基础设施错误（sandbox / llm / timeout）不写入", "shield_x"),
        ("置信度", "成功经验 0.8 · 任务级失败教训 0.55", "gauge"),
        ("去重", "内容 hash 去重，重复不新增", "layers"),
        ("作用域", "category / task / global，可选 project 前缀", "branch"),
    ]
    wy = 196
    for title, desc, icon in write_items:
        c.chip(64, wy, 424, 50, title, [desc], color="emerald", icon=icon, label_size=11.8, line_size=9.5, bar=False)
        wy += 52

    c.arrow([(512, 300), (530, 300)], "emerald", both=True, sw=1.6)
    c.section(532, 140, 464, 320, "02", "长期记忆 · 召回与排序", "blue",
              sub="每次构建上下文时按预算注入")
    recall_items = [
        ("候选集", "active 且置信度达标，同项目 + global", "search"),
        ("打分", "关键词命中 + 置信度 + 命中次数，精确 scope 加权", "gauge"),
        ("预算", "取 Top N（默认 3），总长度 ≤ 350 token", "scissors"),
        ("注入位置", "上下文尾部动态 user 消息，不污染 system 前缀", "layers"),
        ("停用", "DELETE /memories/{id} 软停用，保留审计痕迹", "stop"),
    ]
    ry = 196
    for title, desc, icon in recall_items:
        c.chip(552, ry, 424, 50, title, [desc], color="blue", icon=icon, label_size=11.8, line_size=9.5, bar=False)
        ry += 52

    c.arrow([(1000, 300), (1018, 300)], "fuchsia", both=True, sw=1.6)
    c.section(1020, 140, 456, 320, "03", "Agent 记忆工具 · memory", "fuchsia",
              sub="Anthropic 风格 /memories 虚拟文件系统")
    cmds = [
        ("view", "查看目录或文件内容（只读）"),
        ("create", "新建记忆文件，超限拒绝"),
        ("str_replace", "唯一匹配替换，避免误改"),
        ("insert", "按行号插入（0 = 顶部）"),
        ("delete", "删除文件"),
    ]
    ty = 196
    for name, desc in cmds:
        c.rect(1040, ty, 416, 30, "#FFFFFF", PALETTE["fuchsia"]["border"], rx=8, sw=1)
        c.text(1054, ty + 20, name, size=11.0, weight=700, fill=PALETTE["fuchsia"]["dark"], mono=True)
        c.text(1164, ty + 20, desc, size=10.2, weight=450, fill="#64748B", maxw=284)
        ty += 35
    c.note(1040, 376, 416, 28, "上限：单文件 20k 字符 · 最多 100 文件", color="fuchsia", icon="gauge", size=10.0)
    c.note(1040, 410, 416, 28, "写入后发 memory.written + Hook memory.updated", color="fuchsia", icon="bolt", size=10.0)

    c.section(44, 480, 760, 340, "04", "注入结构：两类记忆在上下文尾部汇合", "indigo",
              sub="system 前缀保持稳定，动态块统一追加到尾部 user 消息")
    c.rect(64, 536, 220, 262, "#F8FAFC", "#CBD5E1", rx=12, sw=1.2)
    c.text(80, 560, "system（稳定前缀）", size=11.8, weight=750, fill="#334155")
    for i, (item, sub) in enumerate([
        ("角色设定与工具使用规范", "固定文本"),
        ("项目规则 AGENTS.md / CLAUDE.md", "拒绝 symlink / 越界"),
        ("提示词预设 coding / analysis", "按 Profile 选择"),
    ]):
        c.rect(76, 572 + i * 54, 196, 46, "#FFFFFF", "#E2E8F0", rx=8, sw=1)
        c.text(86, 592 + i * 54, item, size=9.4, weight=600, fill="#475569", maxw=180)
        c.text(86, 607 + i * 54, sub, size=8.6, weight=450, fill="#94A3B8", maxw=180)
    c.arrow([(288, 667), (306, 667)], "indigo", sw=1.6)
    c.rect(310, 536, 474, 262, PALETTE["indigo"]["soft"], PALETTE["indigo"]["border"], rx=12, sw=1.2)
    c.text(326, 560, "尾部动态 user 消息（每步刷新）", size=11.8, weight=750, fill=PALETTE["indigo"]["dark"])
    blocks = [
        ("运行态 runtime_state", "已改文件 / 命令 / 上次验证结果 / 计划 / 失败次数", "slate"),
        ("长期记忆块", "Top3 记忆，≤ 350 token，带置信度与 scope", "blue"),
        ("/memories 目录索引", "memory 工具文件清单（≤ 30 条 / 800 字符）", "fuchsia"),
        ("压缩摘要 digest", "被回收轮次的结构化摘要（有 token 预算上限）", "amber"),
    ]
    for i, (title, desc, color) in enumerate(blocks):
        c.chip(326, 572 + i * 54, 442, 46, title, [desc], color=color, label_size=11.2, line_size=9.2, bar=False)
    c.text(64, 816, "不放入 system 的原因：system 前缀一旦变化，整段 prompt cache 失效", size=10.2, weight=500, fill="#64748B")

    c.section(824, 480, 652, 340, "05", "治理边界：记忆不能被当作越权通道", "rose",
              sub="路径、作用域、内容三类风险分别收口")
    gov = [
        ("路径穿越", "拒绝 .. 与绝对路径；逐级拒绝 symlink", "shield_x"),
        ("越界校验", "resolve() 后必须仍在 /memories 根内", "lock"),
        ("项目隔离", "project 前缀隔离，跨项目不可见", "branch"),
        ("注入防护", "写入前脱敏：API Key / Token / 私钥块", "key"),
        ("可审计", "memory.written 事件 + memory.updated Hook", "eye"),
        ("可回放", "replay 下跳过写操作，只读回放", "refresh"),
    ]
    for i, (title, desc, icon) in enumerate(gov):
        col, row = i % 2, i // 2
        c.chip(844 + col * 316, 536 + row * 86, 300, 78, title, [desc], color="rose", icon=icon,
               label_size=11.8, line_size=9.6, bar=False)

    c.footer("AgentRun · Memory & /memories Tool")
    return c


# --------------------------------------------------------------------------
# 04 tool policy chain
# --------------------------------------------------------------------------


def build_tools() -> Canvas:
    c = Canvas(1520, 880)
    c.backdrop()
    c.header(META["tools"]["title"], META["tools"]["subtitle"], accent="sky",
             legend=[("工具面", "sky"), ("策略决策", "violet"), ("阻断", "rose"), ("执行", "teal")])

    c.section(44, 140, 440, 470, "01", "工具面（服务端白名单）", "sky",
              sub="模型可见的工具全部由服务端声明")
    c.chip(64, 196, 400, 60, "MCP 工具 · 沙箱内执行", [
        "search_code · read_file · edit_file · run_command",
    ], color="sky", icon="terminal", label_size=12.6, line_size=10.2)
    c.chip(64, 266, 400, 60, "内置工具 · 引擎侧拦截", [
        "update_plan（计划） · memory（/memories 虚拟 FS）",
    ], color="fuchsia", icon="book", label_size=12.6, line_size=10.2)
    c.chip(64, 336, 400, 76, "外部 MCP 工具 · mcp__server__tool", [
        "服务端 external_mcp_servers 声明，list_tools 自动发现",
        "Profile 用 mcp__github__* 通配授权",
    ], color="violet", icon="plug", label_size=12.6, line_size=10.0)
    c.note(64, 424, 400, 32, "请求配置不能新增工具、服务器或插件", color="rose", icon="shield_x", size=10.2)
    c.note(64, 464, 400, 32, "ToolProxy 校验 Schema / 路径 / 命令 / 超时", color="teal", icon="shield_check", size=10.2)
    c.note(64, 504, 400, 32, "每次调用录制工具快照，支持零成本回放", color="amber", icon="layers", size=10.2)
    c.note(64, 544, 400, 32, "只读工具可并发；外部 MCP 默认不并发", color="slate", icon="pause", size=10.2)

    c.section(504, 140, 440, 470, "02", "工具注册表与白名单", "indigo",
              sub="tool_registry.py · 唯一事实来源")
    reg = [
        ("ToolRegistry", "内置工具 + 外部 MCP 发现（TTL 120s 缓存）", "db"),
        ("Profile.tools", "声明可用工具；未声明则模型看不到也调不动", "flag"),
        ("Profile.mcp_tools", "外部工具按精确名或 mcp__server__* 授权", "key"),
        ("WhitelistPolicy", "调用前最后一道白名单，plan 工具单独放行", "shield_check"),
        ("Schema 收敛", "外部 schema 强制 object + 禁止额外字段", "scissors"),
    ]
    ry = 196
    for title, desc, icon in reg:
        c.chip(524, ry, 400, 66, title, [desc], color="indigo", icon=icon, label_size=12.2, line_size=9.8, bar=False)
        ry += 70
    c.note(524, 546, 400, 40, "注册表决定“有哪些工具”，Profile 决定“这次能用哪些”", color="indigo", icon="layers", size=10.2)

    c.arrow([(948, 375), (976, 375)], "violet", sw=1.8)
    c.section(980, 140, 496, 470, "03", "分层决策链（每次 tool_call）", "violet",
              sub="任一层可阻断，阻断结果作为工具错误回灌模型")
    chain = [
        ("模型返回 tool_call", "parse_error 直接回灌错误，不执行", "spark", "slate"),
        ("参数校验 / 归一化", "未知工具、路径穿越、危险命令正则、超时钳制", "scissors", "sky"),
        ("PermissionPolicy", "受保护路径 → block；deny → block；ask → 审批", "shield_x", "violet"),
        ("WhitelistPolicy", "不在 Profile 允许集合 → tool_not_allowed", "lock", "indigo"),
        ("插件工具策略", "ctx.add_tool_policy() 注册的额外判定", "plug", "amber"),
        ("循环守卫 LoopGuard", "同工具同参数 ≥3 次拦截，累计 3 次结束任务", "refresh", "orange"),
        ("审批门控", "命中审批工具 → 暂停 waiting_approval，附 risk + preview", "user", "rose"),
        ("执行 + 快照录制", "MCP 沙箱 / 外部注册表 / memory / 计划工具", "play", "teal"),
    ]
    sy = 196
    for i, (title, desc, icon, color) in enumerate(chain):
        c.chip(1000, sy, 456, 42, title, [desc], color=color, icon=icon, label_size=11.8, line_size=9.4, bar=False)
        if i < len(chain) - 1:
            c.arrow([(1228, sy + 42), (1228, sy + 49)], "violet", sw=1.4)
        sy += 49

    c.section(44, 630, 880, 200, "04", "外部 MCP 联邦：把公司内部系统接成工具", "violet",
              sub="config/harness.yaml → external_mcp_servers")
    flow = [
        ("服务端声明", "name / url / prefix", "file"),
        ("list_tools 发现", "TTL 120s 缓存", "search"),
        ("命名空间化", "mcp__server__tool", "link"),
        ("Profile 授权", "精确名或通配", "key"),
        ("ToolProxy 路由", "走注册表，不进沙箱", "route"),
    ]
    for i, (title, desc, icon) in enumerate(flow):
        fx = 64 + i * 172
        c.chip(fx, 686, 160, 80, title, [desc], color="violet", icon=icon, label_size=11.4, line_size=9.2)
        if i < len(flow) - 1:
            c.arrow([(fx + 160, 726), (fx + 172, 726)], "violet", sw=1.4)
    c.note(64, 780, 840, 36, "请求配置无法引入新的 MCP server：与插件同一套 allowlist 原则", color="rose", icon="shield_x", size=10.4)

    c.section(944, 630, 532, 200, "05", "执行侧约束", "teal", sub="ToolProxy + Sandbox")
    exec_items = [
        ("超时钳制", "单次工具超时受 limits 上限约束"),
        ("输出截断", "超长输出分档保留头尾，避免上下文溢出"),
        ("熔断", "连续基础设施失败触发 circuit_breaker"),
        ("快照回放", "full 回放直接复用录制结果，不再执行"),
    ]
    for i, (title, desc) in enumerate(exec_items):
        c.chip(964, 686 + i * 36, 492, 32, title, [], color="teal", label_size=11.0, bar=False,
               badge=desc, badge_color="slate")

    c.footer("AgentRun · Tool Registry & Policy Chain")
    return c


# --------------------------------------------------------------------------
# 05 approval + run state machine
# --------------------------------------------------------------------------


def build_approval() -> Canvas:
    c = Canvas(1520, 840)
    c.backdrop()
    c.header(META["approval"]["title"], META["approval"]["subtitle"], accent="amber",
             legend=[("正常流转", "teal"), ("等待人工", "amber"), ("终态", "slate"), ("拒绝/超时", "rose")])

    c.section(44, 140, 980, 400, "01", "Run 状态机", "teal",
              sub="审批是运行中的一个可恢复暂停点，不是失败")

    def node(x, y, w, h, title, desc, color):
        pal = PALETTE[color]
        c.rect(x, y, w, h, "#FFFFFF", pal["main"], rx=14, sw=1.8, shadow="shadow-sm")
        c.raw(f'<rect x="{x}" y="{y}" width="{w}" height="5" rx="2.5" fill="{pal["main"]}"/>')
        c.text(x + w / 2, y + 30, title, size=12.4, weight=750, fill=pal["dark"], anchor="middle",
               mono=True, maxw=w - 12)
        c.text(x + w / 2, y + 46, desc, size=9.6, weight=450, fill="#64748B", anchor="middle", maxw=w - 12)

    node(72, 236, 136, 64, "queued", "已入队，等待派发", "slate")
    node(268, 236, 140, 64, "running", "Worker 执行中", "teal")
    node(520, 196, 200, 120, "waiting_approval", "保存 pending_approval 检查点", "amber")
    node(830, 180, 160, 64, "succeeded", "验证通过", "emerald")
    node(830, 300, 160, 64, "failed", "失败原因 17 个取值", "rose")
    node(830, 404, 160, 64, "cancelled", "取消 / 审批超时", "slate")

    # queued -> running
    c.arrow([(208, 268), (266, 268)], "slate", sw=1.8)
    _label(c, 237, 256, "派发", "slate", size=9.0)
    # running -> waiting_approval (up-right)
    c.arrow([(408, 252), (518, 246)], "amber", sw=1.8)
    _label(c, 462, 232, "命中审批工具", "amber", size=9.0)
    # running -> succeeded when nothing is gated (route above everything)
    c.arrow([(338, 234), (338, 164), (910, 164), (910, 176)], "teal", sw=1.6)
    _label(c, 624, 152, "无审批工具 / 回放模式 → 直接成功", "teal", size=9.0)
    # waiting_approval -> succeeded (approve -> resume)
    c.arrow([(720, 212), (826, 212)], "emerald", sw=1.6)
    _label(c, 774, 236, "批准 → 重新入队", "emerald", size=9.0)
    # waiting_approval -> failed (reject)
    c.arrow([(640, 316), (640, 332), (826, 332)], "rose", sw=1.6)
    _label(c, 728, 348, "拒绝 → approval_rejected 回灌模型", "rose", size=9.0)
    # waiting_approval -> cancelled (timeout / cancel)
    c.arrow([(560, 316), (560, 436), (826, 436)], "slate", sw=1.5, dash="5 4")
    _label(c, 716, 452, "超时 / 取消请求", "slate", size=9.0)
    c.text(96, 520, "succeeded / failed / cancelled 为终态；waiting_approval 可从检查点恢复 · 任意阶段异常均落到 failed（failure_reason 17 个取值）", size=9.8, weight=500, fill="#64748B")

    c.section(1044, 140, 432, 400, "02", "风险分级与预览", "rose",
              sub="risk.py · 审批人看到的上下文")
    risk = [
        ("risk = low", "只读类：read_file / search_code / memory / update_plan", "emerald"),
        ("risk = medium", "edit_file 常规替换 · run_command 普通命令（如 pytest）", "amber"),
        ("risk = high", "依赖清单 · rm -rf · curl/wget · git push/reset · pip install", "rose"),
    ]
    ry = 196
    for level, desc, color in risk:
        c.chip(1064, ry, 392, 70, level, [desc], color=color, icon="gauge", label_size=12.4, line_size=9.8, bar=False)
        ry += 78
    c.note(1064, 432, 392, 44, "预览：edit_file 显示 - old / + new 摘要；run_command 显示命令与 cwd",
           color="rose", icon="eye", size=10.0)
    c.note(1064, 484, 392, 40, "风险只做提示，不自动放行：命中审批就必须人来点", color="slate", icon="user", size=10.0)

    c.section(44, 560, 620, 236, "03", "审批记录与事件载荷", "indigo",
              sub="run_approvals 表 + approval.* 事件")
    lines = [
        ("pending_approval", "{ step, created_at, tool_calls[], gated_ids[] }"),
        ("approval.requested", "{ tool_calls: [{ id, name, risk, preview }] }"),
        ("run_approvals", "run_id · tool_call_id · decision · comment · actor · risk"),
        ("approval.resolved", "{ decision, actor, tool_call_ids[] }"),
        ("approval.expired", "{ timeout_seconds, rejected[] }"),
    ]
    ly = 612
    for key, val in lines:
        c.rect(64, ly, 580, 30, "#FFFFFF", PALETTE["indigo"]["border"], rx=8, sw=1)
        c.text(74, ly + 19.5, key, size=10.2, weight=700, fill=PALETTE["indigo"]["dark"], mono=True)
        c.text(214, ly + 19.5, val, size=9.6, weight=450, fill="#475569", mono=True, maxw=420)
        ly += 34

    c.section(684, 560, 792, 236, "04", "超时与职责分离", "amber",
              sub="approval.timeout_seconds / AGENTRUN_APPROVAL_REQUIRE_SEPARATE_ACTOR")
    c.chip(704, 612, 372, 78, "超时自动拒绝", [
        "Profile 设上限，请求只能缩短（取 min）",
        "worker 周期扫描过期 pending → cancelled",
        "failure_reason=approval_timeout，发 approval.expired",
    ], color="amber", icon="clock", label_size=12.2, line_size=9.6, bar=False)
    c.chip(1092, 612, 364, 78, "审批人分离（可选）", [
        "提交人 created_by 与审批人 actor 比较",
        "开启后同一人不能自批",
        "未开启时记录 actor 仅作审计",
    ], color="indigo", icon="user", label_size=12.2, line_size=9.6, bar=False)
    c.note(704, 704, 752, 34, "被拒绝的调用不会执行：生成 approval_rejected 工具错误回灌模型，促使其调整方案",
           color="rose", icon="shield_x", size=10.2)
    c.note(704, 746, 752, 34, "回放模式下审批门控自动跳过，保证轨迹可确定性复现",
           color="slate", icon="refresh", size=10.2)

    c.footer("AgentRun · Approval & Run State Machine")
    return c


# --------------------------------------------------------------------------
# 06 context engineering
# --------------------------------------------------------------------------


def build_context() -> Canvas:
    c = Canvas(1520, 960)
    c.backdrop()
    c.header(META["context"]["title"], META["context"]["subtitle"], accent="teal",
             legend=[("消息结构", "slate"), ("压缩阶梯", "amber"), ("稳定前缀", "indigo"), ("运行态", "emerald")])

    c.section(44, 140, 480, 350, "01", "消息结构：以完整轮次为最小单位", "slate",
              sub="assistant(tool_calls) + tool... 是不可拆分的组")
    c.chip(64, 196, 440, 52, "prefix · 永久保留", [
        "system + 初始 user 任务描述，压缩永远不动它",
    ], color="indigo", icon="lock", label_size=11.8, line_size=9.6, bar=False)
    rounds = [
        ("round N-2", "assistant(tool_calls) + tool + assistant"),
        ("round N-1", "assistant(tool_calls) + tool + assistant"),
        ("round N", "assistant(tool_calls) + tool + assistant"),
        ("当前轮", "最新 assistant / tool 消息"),
    ]
    for i, (title, desc) in enumerate(rounds):
        c.chip(64, 258 + i * 56, 440, 48, title, [desc], color="teal", label_size=11.2, line_size=9.2, bar=False)

    c.section(548, 140, 928, 350, "02", "五阶段预算压缩阶梯", "amber",
              sub="从最温和的手段开始，只有仍超预算才升级")
    stages = [
        ("Stage 1", "分档裁剪工具输出", "tier1→tier2→hard，保留头尾", "scissors", "amber"),
        ("Stage 1b", "旧结果清成占位符", "clear_tool_uses 语义，留记录", "layers", "amber"),
        ("Stage 2", "旧轮次加强裁剪", "越老越短，最近轮次保持完整", "clock", "amber"),
        ("Stage 3", "完整轮次回收", "整组 pop 进 digest，不留孤儿", "refresh", "orange"),
        ("Stage 4/5", "硬截断 / 丢最旧工具", "最后兜底，仍保证配对不变量", "warn", "rose"),
    ]
    sx = 568
    for i, (tag, title, desc, icon, color) in enumerate(stages):
        c.chip(sx, 200, 172, 154, tag, [title, desc], color=color,
               label_size=11.4, line_size=9.4, bar=True)
        c.icon(sx + 140, 222, icon, PALETTE[color]["main"], size=15)
        if i < len(stages) - 1:
            c.arrow([(sx + 172, 277), (sx + 182, 277)], "amber", sw=1.5)
        sx += 182
    c.chip(568, 370, 452, 58, "可选：模型摘要压缩（compactor.py）", [
        "旧轮次交给模型生成结构化摘要；失败自动回退确定性压缩",
    ], color="violet", icon="spark", label_size=11.6, line_size=9.6)
    c.chip(1032, 370, 424, 58, "旧 reasoning_content 清理", [
        "只保留最近 1 轮思考内容，其余置空以省 token",
    ], color="slate", icon="scissors", label_size=11.6, line_size=9.6)
    c.note(568, 440, 888, 38, "压缩发生后若存在记忆，追加 memory flush 提醒，促模型把重要结论落盘到 /memories",
           color="fuchsia", icon="book", size=10.4)

    c.section(44, 510, 720, 404, "03", "稳定前缀 vs 动态尾部", "indigo",
              sub="prompt caching 友好：system 永远一字不变")
    c.rect(64, 566, 320, 270, "#FFFFFF", PALETTE["slate"]["border"], rx=12, sw=1.2)
    c.text(80, 590, "system（每次完全一致）", size=11.6, weight=750, fill="#334155")
    for i, (t, d) in enumerate([
        ("角色与工具规范", "固定文本"),
        ("项目规则", "AGENTS.md / CLAUDE.md / rules"),
        ("提示词预设", "coding / analysis"),
    ]):
        c.chip(80, 602 + i * 68, 288, 58, t, [d], color="slate", label_size=11.0, line_size=9.2, bar=False)
    c.note(64, 848, 320, 42, "cache 命中：前缀 token 不重复计费", color="indigo", icon="check", size=10.0)

    c.arrow([(388, 700), (432, 700)], "indigo", sw=1.6)
    c.rect(436, 566, 308, 324, PALETTE["indigo"]["soft"], PALETTE["indigo"]["border"], rx=12, sw=1.2)
    c.text(452, 590, "尾部动态 user 消息", size=11.6, weight=750, fill=PALETTE["indigo"]["dark"])
    c.text(452, 606, "插在末条带 tool_calls 的 assistant 之前", size=9.2, weight=450, fill="#64748B")
    for i, (t, d, color) in enumerate([
        ("runtime_state", "运行态快照", "emerald"),
        ("memory_block", "记忆 + /memories 索引", "fuchsia"),
        ("digest", "回收轮次摘要", "amber"),
    ]):
        c.chip(452, 618 + i * 58, 276, 50, t, [d], color=color, label_size=11.0, line_size=9.2, bar=False)
    c.note(452, 800, 276, 72, "动态块始终是尾部 user 消息，不打断 tool_call 配对", color="indigo", icon="link", size=9.4)

    c.section(784, 510, 692, 404, "04", "运行态恢复：摘要可以丢，工作状态不能丢", "emerald",
              sub="state.runtime_state() 随检查点持久化")
    fields = [
        ("modified_files", "改过的文件清单", "file"),
        ("commands", "执行过的命令与退出码", "terminal"),
        ("last_verification", "上次验证结果 + 失败日志尾部", "shield_check"),
        ("verification_failures", "连续失败次数，驱动换策略", "gauge"),
        ("plan", "当前计划与步骤状态，跨压缩保留", "flag"),
        ("tool_calls", "工具调用日志，去重 / 守卫依据", "layers"),
    ]
    for i, (name, desc, icon) in enumerate(fields):
        col, row = i % 2, i // 2
        c.chip(804 + col * 332, 566 + row * 68, 316, 58, name, [desc], color="emerald", icon=icon,
               label_size=11.4, line_size=9.4, bar=False)
    c.note(804, 782, 648, 36, "上下文超限（ContextOverflow）时强制深压缩并重试一次", color="amber", icon="refresh", size=10.2)
    c.note(804, 824, 648, 36, "strategy=naive 可一键切回朴素策略，用于对照实验与回归", color="slate", icon="layers", size=10.2)
    c.note(804, 866, 648, 36, "检查点每步持久化规范消息与运行态，续跑时原样恢复", color="teal", icon="db", size=10.2)

    c.footer("AgentRun · Context Engineering")
    return c


# --------------------------------------------------------------------------
# 07 sandbox & security
# --------------------------------------------------------------------------


def build_sandbox() -> Canvas:
    c = Canvas(1520, 880)
    c.backdrop()
    c.header(META["sandbox"]["title"], META["sandbox"]["subtitle"], accent="rose",
             legend=[("边界防护", "rose"), ("命令权限", "violet"), ("容器隔离", "teal"), ("验证完整性", "amber")])

    c.section(44, 140, 1432, 214, "01", "三层防线：从工作区到容器", "rose",
              sub="任何一层单独失守，其余层仍能兜住")
    layers = [
        ("第一层 · 工作区边界", ["symlink 一律拒绝（lstat + realpath）", "路径必须落在 /workspace 内", "受保护路径对写工具硬拦截"], "shield_x", "rose"),
        ("第二层 · 命令与权限", ["危险命令正则 → 升级人工审批", "coding_strict 额外 deny 外联命令", "超时钳制 + 输出截断"], "terminal", "violet"),
        ("第三层 · 容器隔离", ["network_mode=none · 只读根文件系统", "cap_drop=ALL · no-new-privileges", "1 CPU / 512MB / 64 PID · 超时终止"], "box", "teal"),
    ]
    for i, (title, items, icon, color) in enumerate(layers):
        x = 64 + i * 472
        c.rect(x, 196, 452, 140, "#FFFFFF", PALETTE[color]["border"], rx=12, sw=1.2)
        c.raw(f'<circle cx="{x + 32}" cy="222" r="15" fill="{PALETTE[color]["soft"]}" stroke="{PALETTE[color]["border"]}" stroke-width="1"/>')
        c.icon(x + 32, 222, icon, PALETTE[color]["main"], size=15)
        c.text(x + 56, 227, title, size=12.6, weight=750, fill=PALETTE[color]["dark"], maxw=380)
        for j, item in enumerate(items):
            c.text(x + 22, 254 + j * 24, "· " + item, size=10.2, weight=450, fill="#475569", maxw=410)

    c.section(44, 370, 700, 464, "02", "验证完整性：Agent 改不动测试", "amber",
              sub="verify_task 在全新沙箱里重建评测工作区")
    steps = [
        ("复制工作区", "copytree(symlinks=True) 后再递归剥离所有 symlink", "layers"),
        ("恢复可信基线", "受保护根文件 + tests/ 从基线目录覆盖回评测副本", "refresh"),
        ("注入隐藏测试", "隐藏用例覆盖到 tests/，Agent 不可见", "eye"),
        ("篡改检测", "与基线比对，差异记入 tampered_protected", "shield_x"),
        ("禁用户 site", "PYTHONNOUSERSITE=1，PYTHONPATH 收敛到 /workspace", "lock"),
        ("执行并回收", "全新禁网容器跑 test_command，失败日志回灌模型", "play"),
    ]
    vy = 430
    for i, (title, desc, icon) in enumerate(steps):
        c.chip(64, vy, 660, 50, title, [desc], color="rose" if i == 3 else "amber", icon=icon,
               label_size=11.8, line_size=9.6, bar=False)
        if i < len(steps) - 1:
            c.arrow([(394, vy + 50), (394, vy + 56)], "amber", sw=1.4)
        vy += 56
    c.note(64, 772, 660, 42, "验证不通过 → 失败日志作为证据回灌主循环，模型继续修复而不是直接失败",
           color="amber", icon="refresh", size=10.2)

    c.section(764, 370, 712, 464, "03", "沙箱加固与资源治理", "teal",
              sub="每次运行独立容器，结束即清理")
    hard = [
        ("容器配额", "CPU / 内存 / PID 限额 + 容器数量上限", "gauge"),
        ("运行身份", "可选非 root 用户（AGENTRUN_SANDBOX_USER）", "user"),
        ("文件系统", "只读根 + /tmp tmpfs + 仅工作区可写", "box"),
        ("网络", "network_mode=none，无法外联", "cloud"),
        ("生命周期", "任务结束清理 + 60s 周期 TTL 回收", "clock"),
        ("输出治理", "截断 + 脱敏后再落 trace", "scissors"),
    ]
    for i, (title, desc, icon) in enumerate(hard):
        col, row = i % 2, i // 2
        c.chip(784 + col * 344, 430 + row * 76, 328, 66, title, [desc], color="teal", icon=icon,
               label_size=11.8, line_size=9.6, bar=False)
    c.note(784, 666, 672, 36, "路径穿越 / 越界：ToolProxy 与 sandbox 双重校验，错误归类为工具错误", color="rose", icon="shield_x", size=10.2)
    c.note(784, 708, 672, 36, "审批超时与审计：actor 落库，超时自动拒绝并记录 approval.expired", color="violet", icon="user", size=10.2)
    c.note(784, 750, 672, 36, "保留期清理：runs / trace_events / memories 按天清理，0 表示关闭", color="slate", icon="db", size=10.2)

    c.footer("AgentRun · Security & Sandbox")
    return c


# --------------------------------------------------------------------------
# 08 provider & cost
# --------------------------------------------------------------------------


def build_provider() -> Canvas:
    c = Canvas(1520, 760)
    c.backdrop()
    c.header(META["provider"]["title"], META["provider"]["subtitle"], accent="blue",
             legend=[("协议适配", "blue"), ("容错", "amber"), ("计费", "emerald"), ("观测", "violet")])

    c.section(44, 140, 620, 300, "01", "统一协议与适配器", "blue",
              sub="业务层零感知厂商差异")
    c.chip(64, 196, 580, 58, "内部协议", [
        "Message · ToolCall · ChatRequest · ChatResponse · Usage",
    ], color="blue", icon="layers", label_size=12.2, line_size=10.0)
    c.arrow([(354, 254), (354, 266)], "blue", sw=1.5)
    c.chip(64, 268, 580, 76, "OpenAICompatibleProvider", [
        "OpenAI / DeepSeek / GLM / Qwen 兼容 / vLLM / Ollama / OpenRouter",
        "YAML profile + 环境变量插值 · reasoning_content 多轮透传",
    ], color="blue", icon="cloud", label_size=12.2, line_size=9.8, badge="DeepSeek 思考模式", badge_color="blue")
    c.arrow([(354, 344), (354, 356)], "blue", sw=1.5)
    c.chip(64, 358, 580, 62, "错误归一化", [
        "限流 / 超时 / 鉴权 / 上下文超限 / 服务端错误 → 上层按类型决策",
    ], color="amber", icon="warn", label_size=12.2, line_size=9.8)

    c.section(684, 140, 792, 300, "02", "降级链（ProviderChain）", "amber",
              sub="只对可重试错误降级；鉴权/配置错误快速失败")
    c.chip(704, 196, 200, 62, "primary", ["DeepSeek"], color="blue", icon="play", label_size=12.0, line_size=10.0)
    c.arrow([(904, 227), (934, 227)], "amber", sw=1.8)
    c.chip(936, 196, 200, 62, "fallback 1", ["GLM / Qwen"], color="amber", icon="route", label_size=12.0, line_size=10.0)
    c.arrow([(1136, 227), (1166, 227)], "amber", sw=1.8)
    c.chip(1168, 196, 288, 62, "fallback N", ["自定义端点 / Mock"], color="slate", icon="cloud", label_size=12.0, line_size=10.0)
    c.rect(704, 280, 366, 144, "#FFFFFF", PALETTE["amber"]["border"], rx=12, sw=1.1)
    c.text(720, 306, "会降级", size=11.6, weight=750, fill=PALETTE["amber"]["dark"])
    for i, item in enumerate(["限流（429）", "请求超时", "网络错误", "5xx 服务端错误"]):
        c.text(720, 330 + i * 23, "· " + item, size=10.4, weight=450, fill="#475569")
    c.rect(1090, 280, 366, 144, "#FFFFFF", PALETTE["rose"]["border"], rx=12, sw=1.1)
    c.text(1106, 306, "不降级（快速失败）", size=11.6, weight=750, fill=PALETTE["rose"]["dark"])
    for i, item in enumerate(["鉴权失败", "配置错误", "请求体非法"]):
        c.text(1106, 330 + i * 23, "· " + item, size=10.4, weight=450, fill="#475569")

    c.section(44, 456, 620, 264, "03", "成本核算与预算熔断", "emerald",
              sub="按实际应答方单价计费")
    c.chip(64, 512, 580, 62, "call_cost = prompt/1M × price_in + completion/1M × price_out", [
        "单价来自 ProviderProfile.price_input_per_m / price_output_per_m",
    ], color="emerald", icon="gauge", label_size=11.0, line_size=9.8, bar=False)
    c.arrow([(354, 574), (354, 586)], "emerald", sw=1.5)
    c.chip(64, 588, 580, 54, "state.cost_usd 累加", [
        "llm.response 事件携带 cost_usd；run 结果写入 result.cost_usd",
    ], color="emerald", icon="layers", label_size=11.6, line_size=9.8, bar=False)
    c.chip(64, 652, 580, 50, "limits.max_cost_usd 超限 → budget_exceeded", [
        "默认 0 表示不限；与 token 预算、步数、时长一起在步内检查",
    ], color="rose", icon="stop", label_size=11.4, line_size=9.6, bar=False)

    c.section(684, 456, 792, 264, "04", "观测、回放与脱敏", "violet",
              sub="trace 只追加，独立消费组落库")
    obs = [
        ("SSE 实时流", "Redis Pub/Sub → snapshot + run_event + end", "bolt"),
        ("Kafka trace", "批量幂等写 trace_events / token_ledger，失败进 DLQ", "layers"),
        ("确定性回放", "full / tool_snapshot 两种模式，零成本复现", "refresh"),
        ("脱敏", "API Key / Token / Bearer / 私钥块写入前替换", "key"),
    ]
    for i, (title, desc, icon) in enumerate(obs):
        col, row = i % 2, i // 2
        c.chip(704 + col * 384, 512 + row * 76, 368, 66, title, [desc], color="violet", icon=icon,
               label_size=11.8, line_size=9.6, bar=False)
    c.note(704, 670, 752, 36, "/metrics 输出 Prometheus 文本：run 计数、token、成本、状态分布",
           color="violet", icon="gauge", size=10.2)

    c.footer("AgentRun · Provider & Cost")
    return c


# --------------------------------------------------------------------------
# 09 evaluation loop
# --------------------------------------------------------------------------


def build_eval() -> Canvas:
    c = Canvas(1520, 700)
    c.backdrop()
    c.header(META["eval"]["title"], META["eval"]["subtitle"], accent="rose",
             legend=[("基准", "amber"), ("L1 确定性", "teal"), ("L2 主观", "violet"), ("实验对比", "rose")])

    c.section(44, 140, 440, 264, "01", "Benchmark · 50 题", "amber",
              sub="10 类缺陷 × 5 变体，确定性可复现")
    for i, (title, desc, icon) in enumerate([
        ("仓库快照", "小型 Python 仓库 + Issue 描述", "box"),
        ("隐藏单测", "Agent 不可见，验证时注入", "eye"),
        ("Mock 计划", "确定性修复路径，便于回归", "spark"),
    ]):
        c.chip(64, 196 + i * 62, 400, 54, title, [desc], color="amber", icon=icon,
               label_size=11.8, line_size=9.8, bar=False)

    c.arrow([(488, 270), (512, 270)], "teal", sw=1.6)
    c.section(516, 140, 460, 264, "02", "L1 · 确定性判定", "teal",
              sub="隐藏单测 + 沙箱验证")
    c.chip(536, 196, 420, 74, "pytest 退出码 = 0", [
        "在全新禁网沙箱中执行 test_command",
        "通过率 = 通过题数 / 总题数（硬指标）",
    ], color="teal", icon="shield_check", label_size=12.2, line_size=9.8)
    c.chip(536, 278, 420, 56, "失败归因", [
        "17 个 failure_reason 取值，区分模型问题与系统问题",
    ], color="teal", icon="warn", label_size=12.0, line_size=9.8)
    c.note(536, 344, 420, 42, "L1 是唯一客观通过依据，Judge 不能覆盖它", color="slate", icon="lock", size=10.0)

    c.arrow([(980, 270), (1004, 270)], "violet", sw=1.6)
    c.section(1008, 140, 468, 264, "03", "L2 · 独立 LLM Judge", "violet",
              sub="eval/judge.py · 三维 0–5 评分")
    for i, (title, desc, icon) in enumerate([
        ("正确性", "修复是否真正解决 Issue 根因", "target"),
        ("回归安全性", "是否引入新问题 / 破坏既有行为", "shield_check"),
        ("解释质量", "结论是否清晰、证据是否充分", "doc"),
    ]):
        c.chip(1028, 196 + i * 58, 428, 50, title, [desc], color="violet", icon=icon,
               label_size=11.6, line_size=9.4, bar=False)

    c.section(44, 424, 1432, 232, "04", "对照实验与 A/B 对比", "rose",
              sub="POST /experiments 批量提交；GET /experiments/compare?a=&b= 输出 B−A")
    flow = [
        ("批量提交", "task_ids / limit + 统一 config 覆盖", "play"),
        ("并发执行", "每题 run 走同一条 Kafka → Worker 链路", "route"),
        ("汇总报告", "通过率 / 平均 Token / 平均耗时 / Judge 均分", "doc"),
        ("失败分布", "按 failure_reason 聚合，定位瓶颈", "warn"),
        ("A/B 对比", "B−A 变化量 + 逐题差异表", "target"),
    ]
    for i, (title, desc, icon) in enumerate(flow):
        fx = 64 + i * 282
        c.chip(fx, 482, 268, 78, title, [desc], color="rose", icon=icon, label_size=12.0, line_size=9.6, bar=False)
        if i < len(flow) - 1:
            c.arrow([(fx + 268, 521), (fx + 282, 521)], "rose", sw=1.5)
    c.note(64, 580, 1392, 38, "典型实验：naive vs optimized 上下文策略 · 不同模型 / Provider · 不同 Profile（coding vs coding_strict）",
           color="rose", icon="spark", size=10.4)

    c.footer("AgentRun · Benchmark & Evaluation")
    return c


# --------------------------------------------------------------------------
# 10 custom tasks
# --------------------------------------------------------------------------


def build_tasks() -> Canvas:
    c = Canvas(1520, 820)
    c.backdrop()
    c.header(META["tasks"]["title"], META["tasks"]["subtitle"], accent="emerald",
             legend=[("工作区类型", "emerald"), ("流程", "indigo"), ("校验", "amber"), ("治理", "rose")])

    c.section(44, 140, 1432, 226, "01", "四种工作区来源", "emerald",
              sub="POST /tasks 或 POST /runs 内联 task 注册")
    kinds = [
        ("empty", "空工作区，从零开始写代码 / 写文档", "box", "emerald"),
        ("files", "内联文件树，≤500 文件 / 单文件 ≤500k 字符 / 总量 ≤5M", "file", "sky"),
        ("local_dir", "服务端 data/custom_sources 下的目录副本", "db", "violet"),
        ("git", "git clone --depth 1，超时 180s，剥离 symlink", "branch", "amber"),
    ]
    for i, (name, desc, icon, color) in enumerate(kinds):
        c.chip(64 + i * 354, 196, 342, 84, name, [desc], color=color, icon=icon,
               label_size=13.0, line_size=9.8, bar=False)
    c.note(64, 292, 1392, 36, "校验：workspace spec 非法 → 400；task_id 非法 → 400；重名 → 409；物化失败 → workspace_error",
           color="emerald", icon="shield_check", size=10.2)

    c.section(44, 384, 1432, 236, "02", "从注册到执行", "indigo",
              sub="benchmark 与自定义任务共用同一条执行链路")
    flow = [
        ("注册任务", "POST /tasks 或内联 task", "doc"),
        ("落库", "custom_tasks 表", "db"),
        ("创建 run", "先 benchmark 后 custom", "flag"),
        ("物化工作区", "runs/<id>/workspace", "box"),
        ("写可信基线", "runs/<id>/base 供验证恢复", "lock"),
        ("执行", "同一条引擎与验证链路", "play"),
    ]
    for i, (title, desc, icon) in enumerate(flow):
        fx = 64 + i * 232
        c.chip(fx, 442, 216, 78, title, [desc], color="indigo", icon=icon, label_size=12.0, line_size=9.4, bar=False)
        if i < len(flow) - 1:
            c.arrow([(fx + 216, 481), (fx + 232, 481)], "indigo", sw=1.4)
    c.note(64, 532, 1392, 36, "benchmark 走 benchmarks/tasks/<id>/repo，自定义任务走 workspace spec；两者都会生成 runs/<id>/base",
           color="indigo", icon="layers", size=10.2)
    c.note(64, 574, 1392, 36, "失败归类：任务不存在 → invalid_task；工作区准备失败 → workspace_error（worker 直接失败收尾）",
           color="slate", icon="warn", size=10.2)

    c.section(44, 636, 1432, 150, "03", "平台化治理", "rose",
              sub="多业务接入时必须的隔离与幂等")
    gov = [
        ("project_id", "runs / custom_tasks / memories 带项目维度隔离", "branch"),
        ("幂等提交", "Idempotency-Key + 请求体 hash，同 key 不同 body 返回 409", "key"),
        ("审计", "created_by 记录提交人；审批记录 actor / risk", "user"),
        ("Profile 绑定", "Profile 可绑定 provider / model；请求可覆盖", "gear"),
    ]
    for i, (title, desc, icon) in enumerate(gov):
        c.chip(64 + i * 354, 692, 342, 76, title, [desc], color="rose", icon=icon,
               label_size=12.0, line_size=9.4, bar=False)

    c.footer("AgentRun · Custom Tasks")
    return c


def build_subagent() -> Canvas:
    c = Canvas(1520, 840)
    c.backdrop()
    c.header(META["subagent"]["title"], META["subagent"]["subtitle"], accent="violet",
             legend=[("主 Agent", "indigo"), ("子 Agent", "violet"), ("只读工具", "teal"), ("治理约束", "amber")],
             tag="③ spawn_agent")

    c.section(44, 140, 700, 300, "01", "主 Agent 发起委派", "indigo",
              sub="模型在工具列表中看到 spawn_agent（Profile subagent.enabled 开启时）")
    c.chip(64, 200, 660, 64, "spawn_agent(task, context?, max_steps?)", [
        "task 必填：自包含子任务说明 · max_steps 1-8，默认取 Profile subagent.max_steps（4）",
    ], color="indigo", icon="route", label_size=13.2, line_size=10.4)
    c.arrow([(394, 264), (394, 288)], "indigo", sw=1.6)
    c.chip(64, 292, 660, 60, "AgentEngine._run_subagent", [
        "按 harness.allowed_tools 取只读工具 → 构造 SubAgentRunner → 子调用 token 计入同一次 run",
    ], color="indigo", icon="gear", label_size=12.6, line_size=10.2)
    c.arrow([(394, 352), (394, 376)], "violet", sw=1.6)
    c.note(64, 380, 660, 42, "子 Agent 使用同一 Provider / 同一 ToolProxy / 同一沙箱，但消息上下文完全独立，主上下文不被探索噪声污染",
           color="violet", icon="spark", size=10.4)

    c.section(776, 140, 700, 300, "02", "子循环：隔离上下文 + 只读工具", "violet",
              sub="SubAgentRunner.run(task, context, step_index)")
    sub_steps = [
        ("独立消息", "system 子提示 + 子任务，不继承主会话历史", "doc"),
        ("只读工具", "仅 search_code / read_file 定义下发", "search"),
        ("步数预算", "max_steps 1-8 截断，超限返回最后文本", "clock"),
        ("输出预算", "max_output_tokens 与摘要截断（6000 字符）", "scissors"),
        ("失败隔离", "子调用异常不崩溃主循环，返回 error 摘要", "shield_x"),
        ("usage 记账", "on_usage 回调累加到父 RunState", "gauge"),
    ]
    for i, (title, desc, icon) in enumerate(sub_steps):
        col, row = i % 2, i // 2
        c.chip(796 + col * 330, 200 + row * 72, 316, 62, title, [desc], color="violet", icon=icon,
               label_size=11.8, line_size=9.8, bar=False)

    c.section(44, 466, 700, 270, "03", "结构性白名单：嵌套与写操作不可能", "amber",
              sub="不依赖调用方自觉，SubAgentRunner 双重校验")
    guard = [
        ("CHILD_ALLOWED_TOOLS", "frozenset({'search_code', 'read_file'}) 硬白名单", "lock"),
        ("构造时裁剪", "__init__ 过滤 read_only_tools，调用方传更宽列表也被剔除", "scissors"),
        ("执行时复核", "_run_child_tool 再查一次，越权工具返回 tool_not_allowed", "shield_check"),
        ("结果", "子 Agent 结构上无法嵌套 spawn_agent，也不能 edit_file / run_command", "check"),
    ]
    gy = 526
    for title, desc, icon in guard:
        c.chip(64, gy, 660, 42, title, [desc], color="amber", icon=icon, label_size=11.8, line_size=9.6, bar=False)
        gy += 48

    c.section(776, 466, 700, 270, "04", "事件、预算与 Profile 开关", "teal",
              sub="可观测与成本可归因")
    c.chip(796, 526, 660, 58, "subagent.finished 事件", [
        "step / tool_call_id / task / steps / tokens / ok / summary_preview",
    ], color="teal", icon="bolt", label_size=12.4, line_size=10.0)
    c.arrow([(1126, 584), (1126, 600)], "teal", sw=1.4)
    c.chip(796, 602, 660, 54, "预算归属", [
        "子调用 usage 累加到父 RunState：max_tokens_per_run / max_cost_usd 统一生效",
    ], color="teal", icon="gauge", label_size=12.4, line_size=10.0)
    c.arrow([(1126, 656), (1126, 672)], "teal", sw=1.4)
    c.chip(796, 674, 660, 48, "harness.yaml · subagent", [
        "enabled / max_steps · coding 默认开启，其他 Profile 默认关闭",
    ], color="teal", icon="file", label_size=12.4, line_size=10.0)

    c.note(64, 760, 1392, 36, "对比：主 Agent 上下文只看到 spawn_agent 的摘要 JSON（ok/summary/steps/tokens/error），探索过程留在子循环里",
           color="violet", icon="layers", size=10.4)
    c.footer("AgentRun · Sub-Agent (spawn_agent)")
    return c


def build_streaming() -> Canvas:
    c = Canvas(1520, 800)
    c.backdrop()
    c.header(META["streaming"]["title"], META["streaming"]["subtitle"], accent="sky",
             legend=[("模型增量", "sky"), ("引擎合并", "indigo"), ("传输", "amber"), ("前端展示", "emerald")],
             tag="③ 流式 llm.delta")

    c.section(44, 140, 1432, 190, "01", "Provider 层：SSE 解析", "sky",
              sub="OpenAICompatibleProvider._chat_stream / AnthropicProvider._chat_stream")
    prov = [
        ("OpenAI 兼容", "stream=true + stream_options.include_usage", "content / reasoning / tool_calls 累积", "cloud"),
        ("Anthropic Messages", "SSE 事件 text_delta / thinking_delta / input_json_delta", "tool_use 块按 index 聚合", "spark"),
        ("Mock / Replay", "Mock 把最终内容作为一次 delta 回放", "Replay 按录制增量回放", "refresh"),
        ("回调容错", "on_delta 异常被吞掉，不影响模型调用", "非流式路径结构完全兼容", "shield"),
    ]
    for i, (title, l1, l2, icon) in enumerate(prov):
        c.chip(64 + i * 352, 196, 340, 86, title, [l1, l2], color="sky", icon=icon,
               label_size=12.6, line_size=9.8, bar=False)

    c.section(44, 356, 1432, 170, "02", "引擎层：合并节流", "indigo",
              sub="AgentEngine._on_llm_delta / _flush_llm_deltas")
    eng = [
        ("按 kind 缓冲", "content / reasoning 各自成桶", "layers"),
        ("400 字符触发", "_DELTA_FLUSH_CHARS = 400", "gauge"),
        ("250ms 触发", "_DELTA_FLUSH_SECONDS = 0.25", "clock"),
        ("收尾必刷", "每次模型调用结束 _flush_llm_deltas()", "check"),
    ]
    for i, (title, desc, icon) in enumerate(eng):
        c.chip(64 + i * 352, 412, 340, 62, title, [desc], color="indigo", icon=icon,
               label_size=12.2, line_size=9.8, bar=False)
        if i < len(eng) - 1:
            c.arrow([(64 + i * 352 + 340, 443), (64 + (i + 1) * 352, 443)], "indigo", sw=1.4)
    c.note(64, 486, 1392, 30, "每轮 _call_model 开头 _reset_llm_deltas() 清空残留缓冲；重试不会把上一轮增量带出去",
           color="indigo", icon="refresh", size=10.2)

    c.section(44, 552, 700, 200, "03", "传输层：只走 SSE，不写 trace 表", "amber",
              sub="emit(..., publish_trace=False)")
    c.chip(64, 612, 660, 54, "Redis Pub/Sub → SSE /runs/{id}/stream", [
        "llm.delta 仅推 SSE：不发 Kafka、不落 trace_events，事件放大归零",
    ], color="amber", icon="bolt", label_size=12.4, line_size=10.0)
    c.arrow([(394, 666), (394, 682)], "amber", sw=1.4)
    c.chip(64, 684, 660, 48, "文本先 redact_secrets 脱敏再发出", [
        "sk- / ghp_ / Bearer / password= / 私钥块替换为 [REDACTED]",
    ], color="rose", icon="key", label_size=12.4, line_size=10.0)

    c.section(776, 552, 700, 200, "04", "前端层：折叠展示与开关", "emerald",
              sub="Timeline.tsx collapseDeltas")
    c.chip(796, 612, 660, 54, "连续同 step+kind 增量合并为一条", [
        "合并计数徽章「已合并 N 段」，按时间戳与持久化事件交错排序",
    ], color="emerald", icon="layers", label_size=12.4, line_size=10.0)
    c.arrow([(1126, 666), (1126, 682)], "emerald", sw=1.4)
    c.chip(796, 684, 660, 48, "limits.llm_stream 可关", [
        "关闭后 on_delta=None，非流式路径行为不变",
    ], color="emerald", icon="gear", label_size=12.4, line_size=10.0)

    c.footer("AgentRun · Streaming (SSE llm.delta)")
    return c


def build_git() -> Canvas:
    c = Canvas(1520, 800)
    c.backdrop()
    c.header(META["git"]["title"], META["git"]["subtitle"], accent="emerald",
             legend=[("开启与初始化", "emerald"), ("执行与提交", "indigo"), ("安全约束", "rose"), ("产物", "amber")],
             tag="③ git_commit")

    c.section(44, 140, 700, 250, "01", "开启与基线", "emerald",
              sub="config.git_commit.enabled 或 AGENTRUN_GIT_COMMIT=true（单次显式优先）")
    c.chip(64, 200, 660, 56, "worker._init_git_baseline", [
        "工作区物化完成后：ensure_repo(workspace) 初始化仓库并提交 baseline",
    ], color="emerald", icon="branch", label_size=12.4, line_size=10.0)
    c.arrow([(394, 256), (394, 274)], "emerald", sw=1.4)
    c.chip(64, 276, 660, 56, "ensure_repo", [
        "已有 .git → 读取 HEAD；否则 git init + add -A + commit --allow-empty",
    ], color="emerald", icon="box", label_size=12.4, line_size=10.0)
    c.note(64, 342, 660, 30, "失败只记 warning：git 不可用或仓库异常绝不影响任务执行",
           color="emerald", icon="shield", size=10.2)

    c.section(776, 140, 700, 250, "02", "成功后提交", "indigo",
              sub="AgentEngine._finalize_success → _finalize_git")
    c.chip(796, 200, 660, 56, "compute_changed_files", [
        "对比 baseline 与 workspace：added / modified / deleted + 逐文件 patch",
    ], color="indigo", icon="layers", label_size=12.4, line_size=10.0)
    c.arrow([(1126, 256), (1126, 274)], "indigo", sw=1.4)
    c.chip(796, 276, 660, 56, "commit_changes", [
        "提交信息 = 前缀 + 最终回复摘要（或默认 agentrun: ...），无改动则 committed=false",
    ], color="indigo", icon="check", label_size=12.4, line_size=10.0)
    c.note(796, 342, 660, 30, "结果写入 run.result.git：ok / committed / commit / message / changed_files / error",
           color="indigo", icon="doc", size=10.2)

    c.section(44, 410, 700, 226, "03", "安全约束", "rose",
              sub="仓库内文件不可执行任意代码")
    sec = [
        ("hooks 禁用", "-c core.hooksPath=/dev/null，提交不触发 pre-commit 等脚本", "shield_x"),
        ("固定身份", "-c user.name=AgentRun -c user.email=agentrun@localhost", "user"),
        ("固定环境", "PATH 白名单 / GIT_CONFIG_NOSYSTEM=1 / GIT_TERMINAL_PROMPT=0", "lock"),
        ("超时", "每条 git 命令 30s 超时，异常被捕获", "clock"),
    ]
    sy = 466
    for title, desc, icon in sec:
        c.chip(64, sy, 660, 36, title, [desc], color="rose", icon=icon, label_size=11.6, line_size=9.4, bar=False)
        sy += 40

    c.section(776, 410, 700, 226, "04", "产物与事件", "amber",
              sub="审计与下游消费")
    c.chip(796, 468, 660, 48, "git.committed 事件", [
        "step + info（ok/committed/commit/message/changed_files/error）",
    ], color="amber", icon="bolt", label_size=12.2, line_size=9.8)
    c.arrow([(1126, 516), (1126, 530)], "amber", sw=1.4)
    c.chip(796, 532, 660, 48, "run.result.git", [
        "commit sha 可用于追溯本次 run 的全部代码改动",
    ], color="amber", icon="flag", label_size=12.2, line_size=9.8)
    c.note(796, 590, 660, 30, "注意：add -A 会一并提交 AGENTRUN_PROGRESS.md 等运行时产物",
           color="amber", icon="warn", size=10.2)

    c.note(64, 648, 1392, 36, "Dockerfile 已安装 git（git_ops.git_available() 检查）；宿主机直接运行同样可用",
           color="emerald", icon="box", size=10.4)
    c.footer("AgentRun · Git Integration")
    return c


def build_telemetry() -> Canvas:
    c = Canvas(1520, 800)
    c.backdrop()
    c.header(META["telemetry"]["title"], META["telemetry"]["subtitle"], accent="fuchsia",
             legend=[("OTel Span", "fuchsia"), ("Prometheus", "rose"), ("脱敏", "amber"), ("降级", "slate")],
             tag="③ OTel + /metrics")

    c.section(44, 140, 1432, 190, "01", "OpenTelemetry 追踪（可选，默认 no-op）", "fuchsia",
              sub="AGENTRUN_OTEL_ENABLED / AGENTRUN_OTEL_ENDPOINT / AGENTRUN_OTEL_SERVICE_NAME")
    spans = [
        ("agentrun.run", "run_id / task_id / profile / provider / model", "status / steps / tokens / cost_usd", "flag"),
        ("agentrun.llm.call", "step / provider / model / message_count / tool_count", "latency_ms / total_tokens / tool_calls", "cloud"),
        ("agentrun.tool.call", "tool_name / step / run_id", "duration_ms / is_error", "plug"),
    ]
    for i, (name, attrs, result, icon) in enumerate(spans):
        c.chip(64 + i * 472, 196, 456, 96, name, [attrs, result], color="fuchsia", icon=icon,
               label_size=13.0, line_size=9.8, bar=False)
    c.note(64, 300, 1392, 26, "未安装 OpenTelemetry SDK 或开关关闭 → configure() 返回 False，start_span() 返回 None，end_span() 空操作",
           color="slate", icon="shield", size=10.0)

    c.section(44, 350, 700, 240, "02", "Prometheus 指标 /metrics", "rose",
              sub="无第三方依赖，从 PostgreSQL 聚合")
    metrics = [
        ("agentrun_runs_total", "运行总数"),
        ("agentrun_runs_by_status", "按状态分布 + token + cost"),
        ("agentrun_waiting_approval", "待审批 run 数"),
        ("agentrun_runs_failed_total", "按 failure_reason 失败计数"),
        ("agentrun_tool_results_total", "按 tool 结果数 + 错误数"),
        ("agentrun_judge_score_avg", "LLM Judge 平均分"),
    ]
    for i, (name, desc) in enumerate(metrics):
        col, row = i % 2, i // 2
        c.chip(64 + col * 332, 408 + row * 54, 320, 46, name, [desc], color="rose", icon="gauge",
               label_size=10.8, line_size=9.4, bar=False)

    c.section(776, 350, 700, 240, "03", "轨迹脱敏", "amber",
              sub="AGENTRUN_PRIVACY_REDACT_TRACES 默认 true")
    red = [
        ("写入前脱敏", "EventPublisher.emit → redact_payload 递归处理字符串与敏感键", "key"),
        ("llm.delta 脱敏", "_flush_llm_deltas 对合并文本调用 redact_secrets", "bolt"),
        ("审批预览", "tool_preview 截断参数并脱敏", "eye"),
        ("规则覆盖", "sk- / ghp_ / AKIA / xox- / Bearer / key=value / 私钥块", "shield_check"),
    ]
    ry = 408
    for title, desc, icon in red:
        c.chip(796, ry, 660, 40, title, [desc], color="amber", icon=icon, label_size=11.6, line_size=9.4, bar=False)
        ry += 45

    c.section(44, 610, 1432, 130, "04", "降级与排障", "slate",
              sub="观测绝不能拖垮执行链路")
    c.chip(64, 666, 456, 56, "配置失败不抛错", [
        "endpoint 为空 / SDK 缺失 → 保持 no-op 并打日志",
    ], color="slate", icon="shield", label_size=12.0, line_size=9.8, bar=False)
    c.chip(532, 666, 456, 56, "事件发布容错", [
        "Redis / Kafka 发送异常只 warning，不中断 run",
    ], color="slate", icon="bolt", label_size=12.0, line_size=9.8, bar=False)
    c.chip(1000, 666, 456, 56, "验证方式", [
        "InMemorySpanExporter 单测断言 span 名称与属性",
    ], color="slate", icon="check", label_size=12.0, line_size=9.8, bar=False)

    c.footer("AgentRun · Telemetry & Metrics")
    return c


BUILDERS = {
    "architecture": build_architecture,
    "harness": build_harness,
    "memory": build_memory,
    "tools": build_tools,
    "approval": build_approval,
    "context": build_context,
    "sandbox": build_sandbox,
    "provider": build_provider,
    "eval": build_eval,
    "tasks": build_tasks,
    "subagent": build_subagent,
    "streaming": build_streaming,
    "git": build_git,
    "telemetry": build_telemetry,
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
    print(f"\n{len(BUILDERS)} diagrams written, {total_warnings} layout warning(s)")
    return 1 if total_warnings else 0


if __name__ == "__main__":
    sys.exit(main())
