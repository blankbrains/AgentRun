"""Build the online documentation site from Markdown sources.

Outputs (all under ``docs/`` so GitHub Pages serves them from ``main /docs``):

    docs/.nojekyll            disable Jekyll processing
    docs/index.html           landing page (hero + feature cards + diagram entry)
    docs/guide/index.html     the full project guide (rendered from docs/guide/GUIDE.md)

Run from the repo root:

    pip install markdown          # one-off, only needed to rebuild the docs
    python scripts/build_docs.py

The Markdown source stays readable on GitHub as well: its image links
(``../assets/*.svg``) resolve identically from ``docs/guide/GUIDE.md`` and from
the generated ``docs/guide/index.html``.
"""

from __future__ import annotations

import html
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
GUIDE_MD = DOCS / "guide" / "GUIDE.md"
GUIDE_HTML = DOCS / "guide" / "index.html"
LANDING_HTML = DOCS / "index.html"

try:
    import markdown
    from markdown.extensions.toc import slugify_unicode
except ImportError:  # pragma: no cover - developer convenience message
    print("build_docs.py needs the 'markdown' package: pip install markdown", file=sys.stderr)
    raise SystemExit(2)


# ---------------------------------------------------------------------------
# Shared stylesheet (landing + guide share the same design tokens)
# ---------------------------------------------------------------------------

STYLE = r"""
:root{
  --bg:#ffffff; --bg-soft:#f7f8fd; --ink:#0f172a; --muted:#5b6b82; --line:#e6eaf5;
  --blue:#4f46e5; --blue-2:#7c3aed; --blue-soft:#eef2ff; --code-bg:#f1f5f9; --radius:14px;
}
*{box-sizing:border-box}
html{scroll-behavior:smooth;scroll-padding-top:78px}
body{
  margin:0;background:var(--bg);color:var(--ink);
  font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei","PingFang SC","Noto Sans CJK SC",sans-serif;
  font-size:15.5px;line-height:1.8;-webkit-font-smoothing:antialiased;
}
a{color:var(--blue);text-decoration:none}
a:hover{text-decoration:underline}
/* top bar */
.topbar{
  position:sticky;top:0;z-index:50;display:flex;align-items:center;gap:14px;
  padding:12px 26px;background:rgba(255,255,255,.92);backdrop-filter:blur(10px);
  border-bottom:1px solid var(--line);
}
.topbar .brand{display:flex;align-items:center;gap:10px;font-weight:800;font-size:17px;letter-spacing:.2px;color:var(--ink)}
.topbar .brand:hover{text-decoration:none}
.topbar .dot{width:22px;height:22px;border-radius:8px;background:linear-gradient(135deg,#4f46e5,#7c3aed);box-shadow:0 4px 10px rgba(79,70,229,.28)}
.topbar .tag{font-size:12px;color:var(--muted);font-weight:500;margin-left:2px}
.topbar .spacer{flex:1}
.topbar .nav{display:flex;align-items:center;gap:8px}
.topbar .nav a{
  font-size:12.5px;font-weight:600;color:#334155;border:1px solid var(--line);border-radius:999px;
  padding:5px 13px;background:#fff;
}
.topbar .nav a:hover{text-decoration:none;background:var(--bg-soft)}
.topbar .nav a.active{background:linear-gradient(135deg,#4f46e5,#7c3aed);color:#fff;border-color:transparent;box-shadow:0 3px 8px rgba(79,70,229,.25)}
/* layout */
.layout{display:grid;grid-template-columns:280px minmax(0,1fr);gap:0;align-items:start}
.sidebar{
  position:sticky;top:69px;height:calc(100vh - 69px);overflow-y:auto;
  background:var(--bg-soft);border-right:1px solid var(--line);padding:18px 14px 40px 20px;
}
.sidebar h4{margin:4px 0 10px;font-size:12px;letter-spacing:.08em;color:var(--muted);text-transform:uppercase}
.sidebar ul{margin:0;padding:0;list-style:none}
.sidebar > div > ul > li > a{display:block;padding:5px 8px;border-radius:8px;font-size:13.5px;color:#1f2937;font-weight:650;margin:2px 0;line-height:1.5}
.sidebar ul ul{margin:0 0 6px 10px;padding-left:8px;border-left:1px solid var(--line)}
.sidebar ul ul a{display:block;padding:3px 8px;border-radius:8px;font-size:12.3px;color:#5b6b82;font-weight:400;line-height:1.55}
.sidebar a:hover{background:#e9edfe;text-decoration:none}
.sidebar a.active{background:#e0e7ff;color:#3730a3}
.content{max-width:1080px;padding:34px 46px 100px;margin:0 auto;min-width:0}
/* typography */
.content h1{font-size:31px;line-height:1.3;margin:6px 0 10px;letter-spacing:-.4px}
.content blockquote{
  margin:16px 0 26px;padding:12px 16px;background:var(--bg-soft);
  border:1px solid var(--line);border-left:4px solid var(--blue);border-radius:12px;color:#475569;font-size:14px;
}
.content blockquote p{margin:4px 0}
.content h2{
  font-size:24px;margin:52px 0 14px;padding-bottom:10px;border-bottom:1px solid var(--line);
  letter-spacing:-.2px;
}
.content h3{font-size:18px;margin:32px 0 10px;color:#1e293b}
.content h4{font-size:15.5px;margin:24px 0 8px;color:#334155}
.content p{margin:10px 0}
.content ul,.content ol{padding-left:24px;margin:10px 0}
.content li{margin:5px 0}
.content li>p{margin:4px 0}
.content hr{border:0;border-top:1px solid var(--line);margin:40px 0}
.content strong{font-weight:700}
/* inline code + code blocks */
code{
  font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,"Liberation Mono",monospace;
  font-size:.88em;background:var(--code-bg);color:#0f172a;padding:1.5px 6px;border-radius:6px;
  border:1px solid #e2e8f0;
}
pre{
  background:#0f172a;color:#e2e8f0;padding:16px 18px;border-radius:12px;overflow-x:auto;
  border:1px solid #1e293b;margin:14px 0;
}
pre code{background:transparent;border:0;color:inherit;padding:0;font-size:12.8px;line-height:1.65}
/* tables */
table{
  width:100%;border-collapse:separate;border-spacing:0;margin:16px 0;font-size:13.5px;
  border:1px solid var(--line);border-radius:12px;overflow:hidden;display:block;overflow-x:auto;
}
thead th{background:var(--bg-soft);text-align:left;font-weight:700;color:#0f172a;white-space:nowrap}
th,td{padding:9px 12px;border-bottom:1px solid var(--line);vertical-align:top;line-height:1.65}
tbody tr:nth-child(even) td{background:#fbfcfe}
tbody tr:last-child td{border-bottom:0}
/* in-page table of contents */
.toc-inline{
  margin:22px 0 30px;padding:16px 20px 12px;border:1px solid var(--line);border-radius:14px;
  background:var(--bg-soft);
}
.toc-inline-title{font-size:13px;font-weight:800;color:#334155;letter-spacing:.04em;margin-bottom:8px;cursor:pointer;user-select:none;list-style:none}
.toc-inline-title::-webkit-details-marker{display:none}
.toc-inline summary::before{content:"▸";display:inline-block;margin-right:6px;color:#64748b;transition:transform .15s ease}
.toc-inline[open] summary::before{transform:rotate(90deg)}
.toc-inline ul{margin:0;padding:0;list-style:none;columns:2;column-gap:28px}
.toc-inline ul ul{margin:0 0 4px 12px;padding-left:10px;border-left:1px solid var(--line);columns:1;break-inside:avoid}
.toc-inline li{margin:2px 0;break-inside:avoid}
.toc-inline > ul > li{margin:6px 0}
.toc-inline a{font-size:12.8px;color:#334155;display:inline-block;padding:1px 0;line-height:1.55}
.toc-inline > ul > li > a{font-weight:700;color:#1f2937;font-size:13.2px}
.toc-inline a:hover{color:var(--blue)}
@media (max-width:900px){.toc-inline ul{columns:1}}
/* figures */
.content figure{margin:20px 0 22px}
.content img{
  display:block;max-width:100%;height:auto;margin:0 auto;
  border:1px solid var(--line);border-radius:14px;background:#fff;
  box-shadow:0 6px 22px rgba(15,23,42,.08);
}
.content figcaption{text-align:center;font-size:12.5px;color:var(--muted);margin-top:8px}
.content p.caption{text-align:center;font-size:12.5px;color:var(--muted);margin:0 0 20px}
/* callout badges */
.kbd{font-size:12px;border:1px solid var(--line);border-bottom-width:2px;border-radius:6px;padding:1px 6px;background:#fff}
/* misc */
.totop{
  position:fixed;right:22px;bottom:22px;z-index:60;width:40px;height:40px;border-radius:12px;
  border:1px solid var(--line);background:#fff;color:#334155;cursor:pointer;font-size:16px;
  box-shadow:0 6px 18px rgba(15,23,42,.12);display:none;
}
.totop.show{display:block}
.totop:hover{background:var(--bg-soft)}
/* landing page */
.landing{max-width:1000px;margin:0 auto;padding:60px 28px 90px}
.landing .hero{text-align:center;margin-bottom:44px}
.landing .hero .logo{
  width:66px;height:66px;border-radius:20px;margin:0 auto 20px;
  background:linear-gradient(135deg,#4f46e5,#7c3aed);box-shadow:0 14px 30px rgba(79,70,229,.28);
}
.landing h1{font-size:40px;line-height:1.2;margin:0 0 12px;letter-spacing:-.8px}
.landing .sub{font-size:16px;color:var(--muted);max-width:720px;margin:0 auto;line-height:1.75}
.landing .chips{display:flex;gap:10px;justify-content:center;flex-wrap:wrap;margin-top:22px}
.landing .chip{
  font-size:12.5px;font-weight:600;padding:5px 13px;border-radius:999px;
  border:1px solid var(--line);background:var(--bg-soft);color:#475569;
}
.landing .cta{display:flex;gap:12px;justify-content:center;flex-wrap:wrap;margin-top:28px}
.landing .cta a{
  font-size:14px;font-weight:700;padding:10px 22px;border-radius:999px;border:1px solid var(--line);background:#fff;color:#1f2937;
}
.landing .cta a.primary{background:linear-gradient(135deg,#4f46e5,#7c3aed);color:#fff;border-color:transparent;box-shadow:0 10px 24px rgba(79,70,229,.28)}
.landing .cards{display:grid;grid-template-columns:repeat(3,1fr);gap:18px;margin-top:46px}
.fcard{
  display:block;border:1px solid var(--line);border-radius:18px;padding:22px 22px 18px;
  background:#fff;box-shadow:0 8px 26px rgba(15,23,42,.06);color:var(--ink);
  transition:transform .16s ease, box-shadow .16s ease, border-color .16s ease;
}
.fcard:hover{text-decoration:none;transform:translateY(-3px);box-shadow:0 16px 38px rgba(15,23,42,.12);border-color:#c7d2fe}
.fcard .ic{font-size:13px;font-weight:800;color:var(--blue);letter-spacing:.04em}
.fcard .name{font-size:16.5px;font-weight:800;margin:6px 0 6px;letter-spacing:-.2px}
.fcard .desc{font-size:13.5px;color:#5b6b82;line-height:1.7;margin:0}
.landing .foot{margin-top:44px;text-align:center;color:#94a3b8;font-size:12.5px;line-height:1.9}
.landing .foot code{font-size:.92em}
@media (max-width:1000px){
  .layout{grid-template-columns:1fr}
  .sidebar{position:static;height:auto;border-right:0;border-bottom:1px solid var(--line)}
  .content{padding:24px 18px 72px}
  .landing .cards{grid-template-columns:1fr}
  .landing h1{font-size:30px}
}
@media print{
  .topbar,.sidebar,.totop{display:none}
  .layout{display:block}
  .content{max-width:none;padding:0}
  pre{white-space:pre-wrap}
}
"""

GITHUB = "https://github.com/blankbrains/AgentRun"
SITE = "https://blankbrains.github.io/AgentRun/"


def _page(title: str, description: str, body: str, *, extra_script: str = "", body_class: str = "") -> str:
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}</title>
<meta name="description" content="{html.escape(description)}">
<style>{STYLE}</style>
</head>
<body{f' class="{body_class}"' if body_class else ''}>
{body}
{extra_script}
</body>
</html>
"""


# ---------------------------------------------------------------------------
# Markdown -> guide page
# ---------------------------------------------------------------------------


def _postprocess(rendered: str) -> str:
    """Wrap images in <figure> with the alt text as caption; lazy-load images."""

    def figure(match: re.Match[str]) -> str:
        img = match.group(1)
        alt = re.search(r'alt="([^"]*)"', img)
        caption = alt.group(1) if alt else ""
        if 'loading="lazy"' not in img:
            img = img.replace("<img ", '<img loading="lazy" ', 1)
        cap = f"<figcaption>{caption}</figcaption>" if caption else ""
        return f"<figure>{img}{cap}</figure>"

    rendered = re.sub(r"<p>(<img [^>]+>)</p>", figure, rendered)
    # The Markdown source opens with a "目录" section so GitHub readers can jump
    # around. On the site the sidebar repeats the same outline, but the in-page
    # copy is still useful at the top of a long page, so keep it inside a
    # collapsible <nav> box instead of deleting it.
    rendered = re.sub(
        r'<h2 id="目录">目录</h2>\s*(<ul>.*?</ul>)\s*(?=<blockquote>)',
        lambda m: (
            '<details class="toc-inline" open>'
            '<summary class="toc-inline-title">目录（点击折叠）</summary>'
            f'{m.group(1)}</details>\n'
        ),
        rendered,
        count=1,
        flags=re.S,
    )
    # external links open in a new tab
    rendered = rendered.replace('<a href="http://', '<a target="_blank" rel="noopener" href="http://')
    rendered = rendered.replace('<a href="https://', '<a target="_blank" rel="noopener" href="https://')
    return rendered


def _render_toc(tokens: list[dict]) -> str:
    """Nested <ul> from python-markdown's toc_tokens (h2 + h3 only)."""

    def walk(items: list[dict], level: int) -> str:
        out = ["<ul>"]
        for item in items:
            if item["level"] > 3:
                continue
            label = re.sub(r"<[^>]+>", "", item["name"])
            if label == "目录":
                # the Markdown source keeps a 目录 section for GitHub readers;
                # the sidebar itself is the table of contents on the site.
                continue
            out.append(f'<li><a href="#{item["id"]}">{html.escape(label)}</a>')
            kids = [k for k in item.get("children", []) if k["level"] <= 3]
            if kids:
                out.append(walk(kids, level + 1))
            out.append("</li>")
        out.append("</ul>")
        return "".join(out)

    return walk(tokens, 2)


def build_guide() -> str:
    source = GUIDE_MD.read_text(encoding="utf-8")
    md = markdown.Markdown(
        extensions=["tables", "fenced_code", "toc", "sane_lists", "attr_list"],
        extension_configs={"toc": {"slugify": slugify_unicode, "toc_depth": "2-3"}},
    )
    body_html = _postprocess(md.convert(source))
    toc_html = _render_toc(md.toc_tokens)

    nav = f"""<header class="topbar">
  <a class="brand" href="../" title="AgentRun 文档"><span class="dot"></span>AgentRun<span class="tag">项目文档</span></a>
  <div class="spacer"></div>
  <nav class="nav"><a class="active" href="./">项目指南</a><a href="../#architecture">架构图</a><a target="_blank" rel="noopener" href="{GITHUB}">GitHub</a></nav>
</header>"""

    page_body = f"""{nav}
<div class="layout">
  <aside class="sidebar" aria-label="文档目录">
    <h4>目录</h4>
    <div class="toc">{toc_html}</div>
  </aside>
  <main class="content">
{body_html}
  </main>
</div>
<button class="totop" aria-label="回到顶部" title="回到顶部">↑</button>"""

    script = """<script>
(function(){
  var bars = document.querySelectorAll('.sidebar a[href^="#"]');
  var map = new Map();
  bars.forEach(function(a){ map.set(decodeURIComponent(a.getAttribute('href')).slice(1), a); });
  var heads = Array.prototype.slice.call(document.querySelectorAll('.content h2[id], .content h3[id]'));
  function mark(id){
    bars.forEach(function(a){ a.classList.remove('active'); });
    var hit = null;
    for (var i = 0; i < heads.length; i++) { if (heads[i].id === id) { hit = heads[i]; break; } }
    if (!hit) return;
    var link = map.get(hit.id);
    if (link) {
      link.classList.add('active');
      var top = document.querySelector('.sidebar');
      var y = link.offsetTop - top.offsetTop - 90;
      if (y > 0) top.scrollTo({ top: y, behavior: 'smooth' });
    }
  }
  var io = new IntersectionObserver(function(entries){
    entries.forEach(function(e){ if (e.isIntersecting) mark(e.target.id); });
  }, { rootMargin: '-70px 0px -76% 0px', threshold: 0 });
  heads.forEach(function(h){ io.observe(h); });
  var btn = document.querySelector('.totop');
  if (btn) {
    window.addEventListener('scroll', function(){ btn.classList.toggle('show', window.scrollY > 600); });
    btn.addEventListener('click', function(){ window.scrollTo({ top: 0, behavior: 'smooth' }); });
  }
})();
</script>"""

    return _page(
        "AgentRun 项目指南 · 从零开始读懂长周期 Agent Harness",
        "AgentRun 项目指南：概念、架构、各模块、配置、安全治理、数据模型、排障与扩展。",
        page_body,
        extra_script=script,
    )


# ---------------------------------------------------------------------------
# Landing page
# ---------------------------------------------------------------------------

CARDS = [
    ("01", "长周期运行时", "任务提交、幂等、Kafka 异步调度、Redis 租约锁、检查点增量、续跑 / 取消 / 回放，17 个失败原因取值。", "#一问题与概念长周期-agent-的四个基本问题"),
    ("02", "上下文与记忆", "五阶段预算压缩、稳定前缀、运行态恢复；长期记忆 BM25 检索 / TTL / 合并 / 审计，/memories 虚拟文件系统。", "#七上下文工程与长期记忆"),
    ("03", "工具治理与安全", "工具白名单、权限规则 allow/ask/deny、受保护路径、危险命令升级审批、Docker 沙箱隔离、验证完整性。", "#九安全与治理四道防线"),
    ("04", "Harness 与审批", "声明式 Profile 作为策略天花板，生命周期 Hook / 插件 / 外部 MCP 联邦，人工审批带风险分级与职责分离。", "#八harness-治理层可插拔的策略壳"),
    ("05", "评测与实验闭环", "50 道基准任务、L1 隐藏单测 + L2 独立 LLM Judge、对照实验与 A/B 对比，回放做零成本回归。", "#十任务接入与评测闭环"),
    ("06", "部署与排障", "9 个容器的职责、数据模型 14 张表、配置四层优先级、5 层测试体系、故障排查对照表与上线检查清单。", "#十四故障排查与上线检查清单"),
]


def build_landing() -> str:
    cards_html = "".join(
        f'<a class="fcard" href="guide/{href}"><div class="ic">{num}</div><div class="name">{name}</div><p class="desc">{desc}</p></a>'
        for num, name, desc, href in CARDS
    )
    nav = f"""<header class="topbar">
  <a class="brand" href="./" title="AgentRun 文档"><span class="dot"></span>AgentRun<span class="tag">项目文档</span></a>
  <div class="spacer"></div>
  <nav class="nav"><a href="guide/">项目指南</a><a href="#architecture">架构图</a><a target="_blank" rel="noopener" href="{GITHUB}">GitHub</a></nav>
</header>"""
    body = f"""{nav}
<div class="landing">
  <div class="hero">
    <div class="logo"></div>
    <h1>AgentRun</h1>
    <p class="sub">长周期 Agent 异步执行引擎与 Harness 治理平台。基于 FastAPI、Kafka、Redis、PostgreSQL、Docker 沙箱和 MCP，覆盖任务调度、可恢复执行、上下文预算、审批与权限、长期记忆、评测实验与可观测。配套项目指南 18 章加 5 个附录，共 24 张架构图。</p>
    <div class="chips">
      <span class="chip">Python 3.13 + FastAPI</span>
      <span class="chip">Kafka · Redis · PostgreSQL 16</span>
      <span class="chip">Docker 沙箱 + MCP</span>
      <span class="chip">可插拔 Harness Profile</span>
      <span class="chip">127 单元测试 · 36 项 e2e</span>
      <span class="chip">24 张彩色架构图</span>
    </div>
    <div class="cta">
      <a class="primary" href="guide/">阅读项目指南 →</a>
      <a target="_blank" rel="noopener" href="{GITHUB}">GitHub 仓库 ↗</a>
      <a href="#architecture">架构图</a>
    </div>
  </div>
  <div class="cards">{cards_html}</div>
  <div class="foot" id="architecture">
    <h3 style="color:#1f2937;font-size:17px;font-weight:800;margin:0 0 16px">架构图</h3>
    <p style="margin:0 0 10px">共 24 张架构图。14 张系统分主题图覆盖整体架构、Harness、记忆、工具、审批、上下文、沙箱、Provider、评测、任务、子 Agent、流式、git 和遥测；10 张指南配图覆盖核心概念、任务旅程、部署地图、数据模型、配置优先级、治理四问、续跑与回放、事件、失败原因和测试体系。索引见<a href="guide/#附录-a架构图索引">文档附录</a>，完整讲解见<a href="guide/">项目指南</a>。</p>
    <p>仓库：<a target="_blank" rel="noopener" href="{GITHUB}">blankbrains/AgentRun</a> ｜ 站点：<code>{SITE}</code></p>
  </div>
</div>"""
    return _page(
        "AgentRun 项目文档",
        "AgentRun：长周期 Agent 异步执行引擎与 Harness 治理平台。包含项目指南、架构图与部署说明。",
        body,
    )


def main() -> int:
    (DOCS / "guide").mkdir(parents=True, exist_ok=True)
    (DOCS / ".nojekyll").write_text("", encoding="utf-8")
    guide_html = build_guide()
    GUIDE_HTML.write_text(guide_html, encoding="utf-8")
    landing_html = build_landing()
    LANDING_HTML.write_text(landing_html, encoding="utf-8")
    print(f"[ok] docs/index.html        {len(landing_html) // 1024} KB")
    print(f"[ok] docs/guide/index.html  {len(guide_html) // 1024} KB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
