# AgentRun Benchmark（Python 排障任务集）

参考 SWE-bench 的任务组织方式构建的一套**离线、可复现**的 Python 缺陷修复 benchmark，用于对 AgentRun 的上下文策略、执行约束与评测链路做对照实验。

## 任务形态

每个任务位于 `benchmarks/tasks/<task_id>/`：

```
py-fix-001/
├── meta.json           # issue、分类、难度、隐藏测试点名称、mock_plan（仅供 Mock Provider 使用）
├── repo/               # 交给 Agent 的仓库快照（包含 bug；/workspace 内容）
│   ├── README.md
│   └── app/
│       ├── __init__.py
│       └── service.py
└── tests/              # 隐藏测试（仅在自动验证阶段注入到独立的验证沙箱）
    └── test_service.py
```

与 SWE-bench 的对应关系：

| SWE-bench | AgentRun Benchmark |
|---|---|
| `repo` 快照 | `repo/`（复制到 `data/runs/<run_id>/workspace`，Agent 只能看到它） |
| `problem_statement` | `meta.json.issue`（进入首条 user 消息） |
| `test_patch` + `FAIL_TO_PASS` | `tests/` + `meta.json.fail_to_pass`（Agent 不可见，验证时注入新容器） |
| `eval script` | `verify_task` MCP 工具：复制 workspace → 注入隐藏测试 → 在全新禁用网络的 Docker 沙箱运行 `pytest -q` |

## 任务规模与难度分层

共 **50 道任务**，按难度分三层：

| 难度 | 数量 | 任务 ID | 形态 |
|---|---|---|---|
| easy | 30 | `py-fix-001` .. `py-fix-030` | 单文件 `app/service.py`，一个显性缺陷，6 类模式 × 5 个变体 |
| medium | 15 | `py-fix-031` .. `py-fix-045` | 2–3 个模块的交互约束与边界条件（如时间解析、CSV 引号、TTL 缓存、重试退避、游标分页、深度合并） |
| hard | 5 | `py-fix-046` .. `py-fix-050` | 3–4 个模块的算法 / 状态机语义（LRU+TTL、拓扑排序、谓词表达式求值、补丁引擎、路由匹配） |

easy 层的 6 类模式：

| 分类 | 任务数 | 缺陷模式 |
|---|---|---|
| `off_by_one` | 5 | 边界条件 off-by-one（`<` vs `<=`） |
| `mutable_default` | 5 | 可变默认参数导致跨调用状态共享 |
| `string_parsing` | 5 | 空白切分/字符串解析 |
| `falsy_check` | 5 | 用真值判断过滤字段导致 `0/False/""` 丢失 |
| `data_grouping` | 5 | 分组时覆盖已有列表 |
| `pagination` | 5 | 1-based 分页偏移计算错误 |

medium / hard 题每题是一个多文件小仓库（例如 `app/clock.py` + `app/lru.py`），隐藏测试与 `mock_plan` 也相应包含多步 `edit_file`。生成器在 `build_advanced_tasks.py`，easy 层的另外 4 类构建函数保留在 `build_tasks.py` 中用于后续扩展。

## Mock Plan 与离线验证

每个任务在 `meta.json` 中带有一段确定性的 `mock_plan`（search_code → read_file → edit_file → final），使平台在没有真实 LLM API Key 时也能完整演练：

- 上下文构建（context.built）
- 工具调用与 Docker 沙箱文件编辑
- 隐藏测试自动验证
- 检查点/续跑/取消/回放/对照实验/LLM Judge

`mock` Provider 的上下文窗口为 32K，会在估算 prompt 超过窗口时抛出 `ContextOverflowError`，因此也可用于测试 `strategy=naive` 与 `strategy=optimized` 的差异；真实模型（DeepSeek / GLM 等）的指标对照在填入 API Key 后运行同一套任务即可。

**注意**：`mock` 结果只验证平台功能正确性，不代表真实模型指标；真实通过率、Token 与失败分布需接入真实模型后通过 `experiments` 对照实验统计。

## 重新生成与校验

```bash
# 本地需要 pytest
python benchmarks/build_tasks.py --validate           # 30 道 easy（py-fix-001..030）
python benchmarks/build_advanced_tasks.py --validate  # 15 道 medium + 5 道 hard（py-fix-031..050）
```

生成器会对每道题做双向校验：**初始仓库必须让隐藏测试失败，应用修复后必须全部通过**（starter=fail, fixed=pass）。medium / hard 的“修复”由 `mock_plan` 中的 `edit_file` 步骤重放得到，因此同时校验了 `mock_plan` 的可执行性。当前 50 道任务校验结果：`failures=0`。

## 扩展新任务

1. easy 题：在 `build_tasks.py` 中增加 `<builder>` 并注册到 `CATEGORIES`；medium / hard 题：在 `build_advanced_tasks.py` 中增加 builder 并加入 `MEDIUM_BUILDERS` / `HARD_BUILDERS`。
2. 运行对应脚本的 `--validate` 校验。
3. 启动 API 时会自动 `seed` 到 `benchmark_tasks` 表，前端「Benchmark 任务集」页面自动可见。
