"""Generate the README architecture diagram (docs/assets/architecture.svg).

The SVG is hand-laid-out with a small helper DSL so the diagram stays readable,
theme-consistent and easy to edit next to the code.
"""

from __future__ import annotations

from pathlib import Path

W, H = 1480, 1220
FONT = "'Inter','Segoe UI','PingFang SC','Microsoft YaHei',sans-serif"


def esc(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def rect(x, y, w, h, fill, stroke="#E2E8F0", rx=16, sw=1.4, dash=None, shadow=False):
    extra = ' filter="url(#shadow)"' if shadow else ""
    dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
    return (
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" '
        f'fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{dash_attr}{extra}/>'
    )


def text(x, y, content, size=15, weight=500, fill="#0F172A", anchor="start", spacing=None, opacity=None):
    ls = f' letter-spacing="{spacing}"' if spacing else ""
    op = f' opacity="{opacity}"' if opacity else ""
    return (
        f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" '
        f'fill="{fill}" text-anchor="{anchor}" font-family="{FONT}"{ls}{op}>{esc(content)}</text>'
    )


def chip(x, y, w, h, label, sub, fill, stroke, accent, *, label_size=14.0, sub_size=11.8, center=False, shadow=False):
    out = [rect(x, y, w, h, fill, stroke, rx=9, sw=1.1, shadow=shadow)]
    out.append(f'<rect x="{x}" y="{y}" width="4" height="{h}" rx="2" fill="{accent}"/>')
    if center:
        cy = y + h / 2
        if sub:
            out.append(text(x + w / 2, cy - 4, label, size=label_size, weight=650, fill="#0F172A", anchor="middle"))
            out.append(text(x + w / 2, cy + 13, sub, size=sub_size, weight=450, fill="#64748B", anchor="middle"))
        else:
            out.append(text(x + w / 2, cy + 4.5, label, size=label_size, weight=600, fill="#0F172A", anchor="middle"))
    else:
        if not sub:
            out.append(text(x + 16, y + h / 2 + 4.5, label, size=label_size, weight=650, fill="#0F172A"))
        else:
            lines = sub.split("\n")
            total = 15 + len(lines) * 13.2
            top = y + (h - total) / 2
            out.append(text(x + 16, top + 11, label, size=label_size, weight=650, fill="#0F172A"))
            for i, line in enumerate(lines):
                out.append(
                    text(x + 16, top + 26 + i * 13.2, line, size=sub_size, weight=450, fill="#64748B")
                )
    return "".join(out)


def band_label(x, y, num, title, color):
    return (
        f'<circle cx="{x + 11}" cy="{y - 4}" r="11" fill="{color}"/>'
        + text(x + 11, y, num, size=10.5, weight=700, fill="#FFFFFF", anchor="middle")
        + text(x + 30, y + 0.5, title, size=13.5, weight=700, fill=color, spacing="0.6")
    )


def v_arrow(x1, y1, x2, y2, color="#64748B", dash=None, sw=1.8):
    dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
    return (
        f'<path d="M {x1} {y1} L {x2} {y2}" fill="none" stroke="{color}" '
        f'stroke-width="{sw}" stroke-linecap="round" marker-end="url(#arrow)"{dash_attr}/>'
    )


def h_arrow(x1, y1, x2, y2, color="#64748B", both=False, sw=1.8):
    start = ' marker-start="url(#arrowStart)"' if both else ""
    return (
        f'<path d="M {x1} {y1} L {x2} {y2}" fill="none" stroke="{color}" '
        f'stroke-width="{sw}" stroke-linecap="round" marker-end="url(#arrow)"{start}/>'
    )


def build() -> str:
    p: list[str] = []
    p.append(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
        f'role="img" aria-label="AgentRun architecture">'
    )
    p.append(
        "<defs>"
        '<linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">'
        '<stop offset="0%" stop-color="#F8FAFC"/><stop offset="100%" stop-color="#EEF2F8"/>'
        "</linearGradient>"
        '<filter id="shadow" x="-20%" y="-20%" width="140%" height="160%">'
        '<feDropShadow dx="0" dy="3" stdDeviation="5" flood-color="#0F172A" flood-opacity="0.07"/>'
        "</filter>"
        '<marker id="arrow" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
        '<path d="M 0 1.2 L 9 5 L 0 8.8 z" fill="#64748B"/></marker>'
        '<marker id="arrowStart" viewBox="0 0 10 10" refX="1.5" refY="5" markerWidth="7" markerHeight="7" orient="auto">'
        '<path d="M 10 1.2 L 1 5 L 10 8.8 z" fill="#64748B"/></marker>'
        "</defs>"
    )
    p.append(rect(0, 0, W, H, "url(#bg)", stroke="none", rx=0, sw=0))

    # ---------------- header ----------------
    p.append(text(48, 60, "AgentRun 架构总览", size=30, weight=760, fill="#0F172A"))
    p.append(
        text(
            48,
            88,
            "精简内核 + 可插拔 Harness：模型负责思考，Harness 负责约束、执行、验证与沉淀",
            size=14.5,
            weight=450,
            fill="#64748B",
        )
    )
    # legend chips top-right
    legend = [("同步请求", "#4F46E5"), ("异步事件", "#D97706"), ("治理策略", "#7C3AED"), ("状态存储", "#334155")]
    lx = 1000
    for label, color in legend:
        p.append(f'<circle cx="{lx}" cy="54" r="4.5" fill="{color}"/>')
        p.append(text(lx + 11, 58.5, label, size=12, weight=550, fill="#475569"))
        lx += 112

    # ---------------- 01 clients ----------------
    p.append(band_label(48, 136, "01", "客户端 CLIENTS", "#2563EB"))
    p.append(chip(360, 116, 370, 58, "React 观测控制台", "SSE 实时轨迹 · 计划/审批 · 实验 A/B 对比", "#FFFFFF", "#BFDBFE", "#2563EB", center=True, shadow=True))
    p.append(chip(750, 116, 370, 58, "HTTP API / OpenAPI", "幂等提交 · 状态查询 · 断点续跑 · 回放", "#FFFFFF", "#BFDBFE", "#2563EB", center=True, shadow=True))
    p.append(v_arrow(545, 174, 545, 214, color="#2563EB"))
    p.append(v_arrow(935, 174, 935, 214, color="#2563EB"))

    # ---------------- 02 access ----------------
    p.append(rect(180, 218, 1080, 112, "#EEF2FF", "#C7D2FE", rx=18, shadow=True))
    p.append(band_label(204, 246, "02", "接入层 · FastAPI", "#4338CA"))
    p.append(chip(212, 258, 500, 56, "REST API 接入", "参数校验 · Idempotency-Key · 配置合并 · 任务派发 · 审批 / 记忆 / 实验接口", "#FFFFFF", "#C7D2FE", "#4F46E5"))
    p.append(chip(730, 258, 506, 56, "SSE 实时推送 /runs/{id}/stream", "Redis Pub/Sub 订阅 → snapshot + run_event + end（断线自动补偿）", "#FFFFFF", "#C7D2FE", "#4F46E5"))
    p.append(v_arrow(720, 330, 720, 368, color="#4F46E5"))

    # ---------------- 03 kafka bus ----------------
    p.append(rect(180, 372, 1080, 96, "#FFFBEB", "#FDE68A", rx=18, shadow=True))
    p.append(band_label(204, 400, "03", "异步任务总线 · Kafka (KRaft)", "#B45309"))
    p.append(chip(212, 412, 228, 42, "agentrun.runs", "任务派发", "#FFFFFF", "#FDE68A", "#D97706", center=False))
    p.append(chip(456, 412, 228, 42, "agentrun.trace", "轨迹事件 · Token 账本", "#FFFFFF", "#FDE68A", "#D97706", center=False))
    p.append(chip(700, 412, 236, 42, "Trace Consumer", "独立消费组 · 批量幂等落库", "#FFFFFF", "#FDE68A", "#D97706", center=False))
    p.append(chip(952, 412, 284, 42, "agentrun.runs.dlq / trace.dlq", "毒消息隔离 · 不阻塞主链路", "#FFFFFF", "#FDE68A", "#D97706", center=False))
    p.append(v_arrow(720, 468, 720, 506, color="#B45309"))

    # ---------------- 04 execution ----------------
    p.append(rect(180, 510, 1080, 350, "#FFFFFF", "#99F6E4", rx=18, shadow=True))
    p.append(band_label(204, 540, "04", "执行层 · Worker 消费池（并发控速）", "#0F766E"))

    # Worker card
    p.append(rect(204, 556, 220, 282, "#F0FDFA", "#99F6E4", rx=14))
    p.append(text(220, 586, "Worker 生命周期", size=14.5, weight=700, fill="#0F766E"))
    worker_items = [
        ("Redis 租约锁 · 幂等", "防重复执行"),
        ("心跳 + 对账 reconcile", "失联任务重派发"),
        ("续跑 · 回放编排", "从最新检查点恢复"),
        ("记忆沉淀 · Judge 触发", "任务后处理"),
    ]
    wy = 600
    for title, sub in worker_items:
        p.append(chip(218, wy, 192, 50, title, sub, "#FFFFFF", "#99F6E4", "#14B8A6", label_size=13.0, sub_size=10.9))
        wy += 58

    # Core engine card
    p.append(rect(456, 556, 292, 282, "#FFFFFF", "#5EEAD4", rx=14, sw=1.6))
    p.append(text(472, 586, "精简内核 · AgentEngine", size=14.5, weight=700, fill="#0F766E"))
    p.append(text(472, 604, "只做编排，治理决策全部外置", size=10.8, weight=450, fill="#64748B"))
    steps = [
        ("01", "上下文构建", "五阶段预算压缩 + 状态注入"),
        ("02", "Redis + Lua 限流", "RPM / TPM 滑窗 · 预算配额"),
        ("03", "调用 LLM", "OpenAI 兼容适配 · 退避重试"),
        ("04", "工具执行", "MCP 工具 + 快照录制 / 回放"),
        ("05", "自动验证", "隐藏测试 · 失败日志回灌"),
        ("06", "检查点", "规范消息 + 运行态持久化"),
    ]
    sy = 614
    for idx, (num, title, sub) in enumerate(steps):
        p.append(rect(470, sy, 264, 32, "#F0FDFA", "#CCFBF1", rx=8, sw=1))
        p.append(f'<circle cx="487" cy="{sy + 16}" r="9" fill="#0F766E"/>')
        p.append(text(487, sy + 19.5, num, size=8.5, weight=700, fill="#FFFFFF", anchor="middle"))
        p.append(text(502, sy + 14, title, size=11.6, weight=650, fill="#134E4A"))
        p.append(text(502, sy + 26.5, sub, size=9.4, weight=450, fill="#5B7C7A"))
        if idx < len(steps) - 1:
            p.append(v_arrow(602, sy + 32, 602, sy + 40, color="#14B8A6", sw=1.4))
        sy += 38

    # arrows worker <-> engine and engine <-> harness
    p.append(h_arrow(426, 680, 452, 680, color="#0F766E", both=True))
    p.append(h_arrow(750, 680, 790, 680, color="#6D28D9", both=True))

    # Harness card
    p.append(rect(794, 556, 446, 282, "#F5F3FF", "#C4B5FD", rx=14, sw=1.6))
    p.append(text(812, 586, "Harness Runtime · 可插拔治理层", size=14.5, weight=700, fill="#5B21B6"))
    p.append(text(812, 604, "Profile 声明式组合 → Policies + Hooks + Plugins", size=10.8, weight=450, fill="#6B7280"))
    harness_cards = [
        ("Approval Gate", "人工审批门控", "风险分级 + 超时自动拒绝"),
        ("Permission Policy", "权限规则引擎", "allow / ask / deny + 受保护路径"),
        ("Loop Guard", "重复调用守卫", "同工具同参数拦截"),
        ("Tool Registry", "工具注册表", "内置 + 外部 MCP（mcp__server__*）"),
        ("Memory Policy", "长期记忆 / memory 工具", "按类别召回 · /memories 读写"),
        ("Hook Bus", "决策 Hook + 超时", "tool.pre / tool.post / stop_check"),
    ]
    for i, (title, sub, desc) in enumerate(harness_cards):
        col, row = i % 2, i // 2
        cx = 810 + col * 212
        cy = 616 + row * 60
        p.append(chip(cx, cy, 198, 52, title, f"{sub} · {desc}", "#FFFFFF", "#DDD6FE", "#8B5CF6", label_size=13.1, sub_size=9.9))
    p.append(rect(810, 796, 414, 28, "#EDE9FE", "#DDD6FE", rx=8, sw=1))
    p.append(text(1017, 814, "Hooks: run.start · llm.* · tool.pre/post · approval · stop_check · run.finish", size=10.2, weight=550, fill="#5B21B6", anchor="middle"))

    # ---------------- 05 bottom columns ----------------
    col_y, col_h, col_w = 890, 286, 344
    cols = [(180, "05", "状态与存储 · PostgreSQL / Redis", "#334155", "#F1F5F9", "#CBD5E1"),
            (568, "06", "模型 · 工具 · 沙箱", "#0369A1", "#F0F9FF", "#BAE6FD"),
            (956, "07", "轨迹与评测闭环", "#BE123C", "#FFF1F2", "#FECDD3")]

    # column 1: storage
    x, num, title, color, bg, border = cols[0]
    p.append(rect(x, col_y, col_w, col_h, bg, border, rx=18, shadow=True))
    p.append(band_label(x + 20, col_y + 32, num, title, color))
    p.append(chip(x + 20, col_y + 48, col_w - 40, 84, "PostgreSQL 16", "runs · checkpoints · tool_snapshots · trace_events\nmemories · approvals · custom_tasks · experiments · judgements", "#FFFFFF", border, "#475569", label_size=13.8, sub_size=10.5))
    p.append(chip(x + 20, col_y + 142, col_w - 40, 78, "Redis", "幂等键 · 租约锁 · 取消标记 · 事件序号\nRPM/TPM Lua 滑动窗口 · SSE Pub/Sub 频道", "#FFFFFF", border, "#DC2626", label_size=13.8, sub_size=10.5))
    p.append(chip(x + 20, col_y + 230, col_w - 40, 42, "Trace Consumer → PG", "Kafka trace 批量幂等写入（失败进 DLQ）", "#FFFFFF", border, "#D97706", label_size=13.2, sub_size=10.3))

    # column 2: model/tools/sandbox
    x, num, title, color, bg, border = cols[1]
    p.append(rect(x, col_y, col_w, col_h, bg, border, rx=18, shadow=True))
    p.append(band_label(x + 20, col_y + 32, num, title, color))
    p.append(chip(x + 20, col_y + 46, col_w - 40, 60, "LLM Provider 适配", "OpenAI 兼容：DeepSeek / GLM / 自定义 / Mock\nfallback 链 · Profile 绑定模型", "#FFFFFF", border, "#2563EB", label_size=13.6, sub_size=10.4))
    p.append(v_arrow(x + col_w / 2, col_y + 108, x + col_w / 2, col_y + 124, color="#0369A1", sw=1.5))
    p.append(chip(x + 20, col_y + 128, col_w - 40, 64, "MCP Server（FastMCP）", "search_code · read_file · edit_file · run_command\nupdate_plan · memory · verify_task · 外部 MCP 联邦", "#FFFFFF", border, "#0EA5E9", label_size=13.6, sub_size=10.2))
    p.append(v_arrow(x + col_w / 2, col_y + 194, x + col_w / 2, col_y + 210, color="#0369A1", sw=1.5))
    p.append(chip(x + 20, col_y + 214, col_w - 40, 58, "Docker 沙箱（每次运行独立）", "禁网 · 只读根文件系统 · 1 CPU / 512MB / 64 PID\n超时强杀 · 容器上限 · 受保护文件篡改检测", "#FFFFFF", border, "#0F766E", label_size=13.6, sub_size=10.1))

    # column 3: trace & eval
    x, num, title, color, bg, border = cols[2]
    p.append(rect(x, col_y, col_w, col_h, bg, border, rx=18, shadow=True))
    p.append(band_label(x + 20, col_y + 32, num, title, color))
    p.append(chip(x + 20, col_y + 46, col_w - 40, 56, "Benchmark · 50 题", "仓库快照 + Issue + 隐藏单测 + Mock 计划", "#FFFFFF", border, "#FB7185", label_size=13.6, sub_size=10.4))
    p.append(v_arrow(x + col_w / 2, col_y + 104, x + col_w / 2, col_y + 120, color="#BE123C", sw=1.5))
    p.append(chip(x + 20, col_y + 124, col_w - 40, 72, "双层评估", "L1 隐藏单测确定性判定通过率\nL2 独立 LLM Judge：正确性 / 回归 / 解释质量", "#FFFFFF", border, "#BE123C", label_size=13.6, sub_size=10.2))
    p.append(v_arrow(x + col_w / 2, col_y + 198, x + col_w / 2, col_y + 214, color="#BE123C", sw=1.5))
    p.append(chip(x + 20, col_y + 218, col_w - 40, 56, "对照实验 + A/B 对比", "批量提交 · 通过率 / Token / 耗时 / 失败归因\n确定性回放回归验证", "#FFFFFF", border, "#9F1239", label_size=13.6, sub_size=10.2))

    # dashed links from execution to bottom columns
    p.append(v_arrow(360, 860, 352, 886, color="#64748B", dash="4 5", sw=1.4))
    p.append(v_arrow(740, 860, 740, 886, color="#64748B", dash="4 5", sw=1.4))
    p.append(v_arrow(1120, 860, 1128, 886, color="#64748B", dash="4 5", sw=1.4))
    p.append(text(1432, 1206, "AgentRun · Thin Core + Pluggable Harness", size=12, weight=550, fill="#94A3B8", anchor="end"))
    p.append("</svg>")
    return "\n".join(p)


def main() -> None:
    out = Path(__file__).resolve().parent.parent / "docs" / "assets" / "architecture.svg"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(build(), encoding="utf-8")
    print(f"wrote {out} ({out.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
