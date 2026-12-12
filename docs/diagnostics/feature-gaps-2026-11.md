# 功能缺口核实（2026-11-16，基线 main @ `da5b2479`）

> 逐条 grep 代码核实「功能全景与缺口清单」里列的占位是否还在，
> 并补上本会话（授权 / 搜索合并 / 多 wiki 接线 / 配置中枢）之后**新产生**的缺口。

---

## 1. A 类：代码内占位（用户可见的功能确实没完成）

全部 6 项**仍然存在**，行号已复核：

| # | 功能 | 位置 | 证据 |
|---|---|---|---|
| **A1** | research skill 路径的**查询分解** | `skills/actions/plan_action.py:36` | `# TODO: wire to engine._action_plan in Phase 6` / `return a minimal plan placeholder` |
| **A2** | research skill 路径的**多源综合** | `skills/actions/summarize_action.py:28` | `# TODO: wire to engine._action_synthesize in Phase 6` / `minimal synthesis placeholder` |
| **A3** | research skill 路径的**打分** | `skills/actions/score_action.py:26` | `# Phase 5 placeholder; Phase 6 wires to LLM-based scorer` |
| **A4** | 通知**订阅**（pub/sub） | `skills/crud/notify_skill.py:69,75,121` | `# Placeholder for future pub/sub` / `"_note": "subscribe is a placeholder; notifications are currently poll-based"` |
| **A5** | scheduler **任务真正执行** | `skills/crud/scheduler_skill.py:53,59` | `def _placeholder() -> dict: return {"status": "placeholder", ...}` 挂成了 job 的 handler |
| **A6** | workflow **隔离 worktree** | `skills/workflows/executor.py:478` | `worktree_path=None,  # TODO: worktree handling in v1.1` |

**影响**：chat 里走 `/study` 是走 engine 路径（真实），但 LLM 若自己调用 skill 路径的
`research.plan` / `research.summarize` / `research.score`，拿到的是占位结果；
`/notify subscribe` 与 scheduler 建的任务不会真的执行。

---

## 2. B 类：计划有、代码无（已复核）

| # | 功能 | 证据 | 状态 |
|---|---|---|---|
| **B1/B9** | Share 链接（share JWT / `GET /share/{slug}` / share CLI / RemoteWiki 只读 / WebUI ShareView） | `interfaces/server/http/share_routes.py` **不存在**；但 `foundation/auth/share.py` **存在** | 🟡 **数据层就绪，功能未做**（本会话 P6 落了 `share_tokens` 表 + Repository） |
| **B2** | Central Hub（发布/订阅中央知识库） | `foundation/hub/` **不存在** | ⬜ 未开始 |
| **B5** | SkillsLoader **hot-reload** | `skills/loader.py` 无 `reload` / `hot_reload` | ⬜ 未开始 |
| **B3** | Skill Action 按用途分组 | `skills/actions/` 仍扁平 | ⬜ 未开始 |
| **B4** | Memory 双系统合并 | `MemoryManager` 与 `context_entries` 并存 | ⬜ 未开始 |
| **B6** | AI Test Framework (ATF) | 无实现 | ⬜ 未开始 |

---

## 3. 本会话改动**新产生**的缺口

这几项是本会话自己留下的尾巴，优先级高于上面多数 B 类 —— 因为它们是**已上线能力的遗留问题**。

| # | 缺口 | 位置 | 影响 | 建议 |
|---|---|---|---|---|
| **N1** | `ResearchEngine` 的 skill 路径**拿不到 wiki registry** | `apps/research/engine.py:236` 构造 `SkillContext(config=self.config)`，research 的 config 里没有 `wiki_registry` | 研究流程里若触发 `wiki_query` 的 8 个 multi-wiki action，仍会返回 `wiki_registry not configured` | 给 `ResearchEngine` 加可选 `wiki_registry` 参数并注入；或显式文档化"research 只做单 wiki" |
| **N2** | `wiki_search_cross` 是 **deprecated 薄壳** | `interfaces/mcp/tools.py` | 工具表里长期存在两个搜索入口，靠 description 引导 LLM | 外部客户端迁移完后删除，工具数 26 → 25 |
| **N3** | 多 wiki MCP 只在**显式传 registry** 时生效 | `interfaces/server/core.py` 的 `_multi_wiki` 标志 | `WikiServer(single_wiki)` 仍是 20 工具（设计如此），但若有人传了只含 1 个 wiki 的 registry，会得到 26 工具面 | 文档已注明；如需"按 wiki 数量自动判定"要拍板 |
| **N4** | `_is_nav_page` 的内容维度**只对 ≤500 字符生效** | `harness/source_filter.py` | 长正文不再查导航词（合理，因为 trafilatura 已去 boilerplate），但如果 Jina/trafilatura 都漏了导航，长页里的导航文本不会被二次拦截 | 可考虑改为"标题维度 + 链接密度"，但需要 DOM 信息，当前架构拿不到 |
| **N5** | `_close_open_brackets` 对末尾悬空 `\` 的处理是**保留字面反斜杠** | `apps/research/engine_helpers.py` | 若截断本想切出 `\n` 的一半，结果末尾多一个 `\` | 已文档化取舍；如要改成丢弃，改一行 |

---

## 4. 测试面的缺口（本会话已补 / 仍缺）

### 已补（本会话累计 +529 项）

| 批次 | 内容 |
|---|---|
| 单元测试 | 搜索共享实现、MCP adapter 模式、授权裁决接入、auth_routes 辅助、microcompact、query_sink、tool_registry、workflows executor/dag/subagent_worker、research gatherer/engine_helpers/source_filter/reasoning_checker、text_mode_tool、skill types、openai helpers、wiki utility、RemoteWiki、research base config、builtin_commands |
| 功能性测试 | **scenario 15 多用户授权**（15）· **scenario 16 配置中枢**（20）· **scenario 17 搜索作用域**（15） |

### 仍缺（按价值排序）

| # | 缺什么 | 为什么值得补 |
|---|---|---|
| **T1** | scenario：**MCP 多 wiki 工具面**（20 vs 26、`wiki_switch` 后核心工具跟随） | 目前只有单元级覆盖；缺"起一个真 server、用 MCP 协议连上去数工具"的场景 |
| **T2** | scenario：**来源过滤 + 入库**（导航页/短内容/重复 URL 被拦，正常页通过） | `_is_nav_page` 刚修完，缺一个从"抓到网页"到"写入 wiki"的完整链路测试 |
| **T3** | scenario：**配置改动的运行时生效**（改 params → 重建 Config → 行为变化） | scenario 16 只验证了文件写回，没验证"改了真的生效" |
| **T4** | WebUI：`/agent/access` 页面 | 目前无前端测试；`ui/webui` 的 vitest 覆盖未知 |
| **T5** | `apps/knowledge/db.py`（main 上 1072 行，定向覆盖率 ~11%） | 本会话测到的最低覆盖模块 |
| **T6** | `apps/chat_db/_facade.py`（722 行，74 个公开 API） | repo 门面，公开 API 几乎全未在测试中出现 |

---

## 5. 建议的补充顺序

| 序 | 做什么 | 成本 | 价值 | 理由 |
|---|---|---|---|---|
| **1** | **N1** research 注入 wiki_registry | 小（1 个构造参数 + 调用点） | 高 | 本会话留下的**已上线能力缺口**，用户可达 |
| **2** | **T2** 来源过滤 scenario | 小 | 高 | 刚修的 `_is_nav_page` 需要一条端到端链路锁住 |
| **3** | **T5/T6** knowledge db + chat_db facade 单测 | 中 | 高 | 覆盖率最低的两块 |
| **4** | **A1/A2/A3** research skill 三占位 | 中 | 高 | README 头牌能力在 skill 路径上是假的 |
| **5** | **T1** MCP 多 wiki 场景测试 | 小 | 中 | 补场景级证据 |
| **6** | **B1/B9** Share 功能 | 大 | 中高 | 数据层已就绪，只差 JWT + 路由 + CLI + 只读约束 |
| **7** | **A4/A5/A6** notify/scheduler/worktree | 中 | 中 | 自动化能力的基础设施 |
| **8** | **B2** Central Hub | 大（含跨仓立项） | 中 | 产品决策 |

---

## 6. 复现

```bash
# A 类占位
grep -rn "Phase 5 placeholder\|Phase 5\|TODO.*Phase 6" src/llmwikify/apps/chat/skills/actions/
grep -n "Placeholder for future pub/sub" src/llmwikify/apps/chat/skills/crud/notify_skill.py
grep -n "_placeholder" src/llmwikify/apps/chat/skills/crud/scheduler_skill.py
grep -n "worktree_path=None" src/llmwikify/apps/chat/skills/workflows/executor.py

# B 类
ls src/llmwikify/foundation/hub 2>/dev/null || echo "B2: no hub"
ls src/llmwikify/interfaces/server/http/share_routes.py 2>/dev/null || echo "B9: no share routes"
ls src/llmwikify/foundation/auth/share.py   # 数据层已就绪

# N1
grep -n "SkillContext(" src/llmwikify/apps/research/engine.py
```

---

*关联: [docs/llmwikify-功能全景与缺口清单.md](../llmwikify-功能全景与缺口清单.md)（11-10 基线）·
[docs/designs/auth-and-sharing-roadmap.md](../designs/auth-and-sharing-roadmap.md)*
