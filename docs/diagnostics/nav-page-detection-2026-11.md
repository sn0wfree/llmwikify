# 导航页检测（`_is_nav_page`）的失效核实与修复方案

> **日期**: 2026-11-16 · **状态**: ✅ **已按方案 B 实施**（commit `7f6b61e4`）
> **位置**: `apps/research/harness/source_filter.py::_is_nav_page`
> **起因**: 为 `source_filter` 补单元测试时，发现 6 个内容关键词里有 4 个是多词短语，
> 而判定逻辑按**单词**精确匹配 —— 那 4 个永不命中。
> **用户要求**: 修之前先调研核实。

---

## 1. 结论先说

这不是"4 个关键词写错"的小 bug，而是**整个检查在当前架构里从不生效**：

| 维度 | 应有作用 | 实际 |
|---|---|---|
| **标题模式**（`NAV_PAGE_PATTERNS`） | 标题含 `404` / `Page Not Found` → 拒绝 | **调用方把 `title` 传成了 URL**（`gatherer.py:215` / `:292`）→ 永不命中 |
| **内容关键词**（`NAV_CONTENT_KEYWORDS`） | 内容过半是导航词 → 拒绝 | 四重失效（见 §3） |

**实测证据**：

| 输入 | 实际 title | 判定 | 应该 |
|---|---|---|---|
| 404 页面 | `https://example.com/missing` | `False` | `True` |
| 纯导航页 | `https://example.com/` | `False` | `True` |
| **若 title 传对**：`"Page Not Found"` | — | `True` ✅ | `True` |
| **若 title 传对**：`"Home \| Example"` | — | `True` ✅ | `True` |

→ **标题维度本身是有效且廉价的，只是收不到正确的输入。**

---

## 2. 调用路径（唯一入口）

`_is_nav_page` 只在 `filter_sources` 的 Rule 3 被调用，而 `filter_sources`
**只在 gather 阶段**被调用两次：

```
WebFetchStrategy / WebSearchStrategy
  → gatherer._fetch_url(source_type, url)        # 返回 str（只有正文）
  → source_candidate = {
        "url":          fetch_url,
        "content":      content,
        "source_type":  source_type,
        "title":        fetch_url,               # ← 根因：标题 = URL
    }
  → filter_sources([source_candidate], query)
        Rule 1 内容 < 100 字符 → 拒
        Rule 2 重复 URL       → 拒
        Rule 3 _is_nav_page(title, content)  ← 标题维度失效
        Rule 4 质量分 < 0.3   → 拒
```

**根因**：`_fetch_url` 的返回类型是 `str`，4 处 `return result.text` 把
`ExtractedContent` 的 `title`（**真实页面标题，提取器本来就有**）丢掉了。
调用方拿不到标题，只能用 URL 顶上。

---

## 3. 内容维度的四重失效

```python
words = content.lower().split()
nav_count = sum(1 for w in words if w in self.NAV_CONTENT_KEYWORDS)
if nav_count / len(words) > 0.5:      # 严格大于 0.5
    return True
```

| # | 失效点 | 证据 |
|---|---|---|
| **①** | **4/6 关键词是多词短语**，`w in list` 是单词精确匹配 | `about us` / `privacy policy` / `terms of service` / `cookie policy` 永不命中；只有 `home` / `contact` 生效 |
| **②** | **阈值 `> 0.5` 不现实** | 即使 ① 修好，短导航页 `Home Products About Us Contact Privacy Policy Terms of Service` 命中 **5/10 = 50%**，严格大于 0.5 仍不触发 |
| **③** | **输入已去过导航** | `content` 来自 `extract_url()` → 优先 **trafilatura**，回落 **Jina Reader** —— 两者都做 boilerplate removal。长正文里导航词占比必然 ≈ 0（实测 258 词长文命中 2 个 → 0.01） |
| **④** | **`raw HTML` 回落并不存在** | `web.py:54` 的 docstring 写着 "trafilatura → Jina Reader → raw HTML"，但代码最后一行是 `return result`（trafilatura 的短结果），**没有任何路径让整页 HTML 进入 content** |

---

## 4. 业界核实

`trafilatura` 官方 benchmark（2026-10-02，990 文档 / 2951 正文段 / 2966 boilerplate 段）：

> The extraction focuses on the main content … without the left or right bars,
> the header or the footer … This task is also known as … **boilerplate removal**,
> DOM-based content extraction, main content identification, or web page cleaning.

| 工具 | Precision | Recall | F-Score |
|---|---|---|---|
| **trafilatura 2.3.0 (standard)** | 0.906 | 0.946 | **0.926** |
| baseline (text markup) | 0.767 | 0.869 | 0.814 |
| readability-lxml | 0.892 | 0.817 | 0.853 |
| justext (custom) | 0.864 | 0.859 | 0.862 |
| goose3 | **0.936** | 0.713 | 0.810 |

来源：[trafilatura.readthedocs.io/en/latest/evaluation.html](https://trafilatura.readthedocs.io/en/latest/evaluation.html)

**含义**：`content` 已经过业界最强（F-score 第一）的 boilerplate removal。
在**提取后文本**上再做导航词检测，属于**在已清洗的数据上重复清洗** —— 收益接近零。

**但不等于可以完全删掉**：trafilatura 精度 0.906 而非 1.0，仍有少量导航文本漏网；
而**标题维度**（`404` / `Page Not Found` / `Access Denied`）是提取器**不做**的判断，
成本极低、价值明确。

---

## 5. 修复方案

| 方案 | 内容 | 改动量 | 风险 | 评价 |
|---|---|---|---|---|
| **A · 完整修好检测** | ① `_fetch_url` 保留 title ② 多词关键词改 substring ③ 阈值重设计 | 中（改签名 + 2 处调用 + 调参） | 中：阈值调不好会误杀正常短页 | 收益不确定 —— ② 修好后仍受 ③ 限制 |
| **B · 修根因 + 收窄内容维度**（推荐） | ① `_fetch_url` 返回 `(text, title)` ② gatherer 传真实 title → **标题维度立即生效** ③ 内容维度改为「**仅当 content < 500 字符时**才启用，且短语按 substring 匹配」 | 小（1 个函数签名 + 2 处调用 + 1 个判定） | 低 | 让有效的那一半真正工作，把无意义的那一半收窄到它还有意义的场景 |
| **C · 整体删除** | 依赖 trafilatura 的 boilerplate removal | 极小 | 中：丢掉 404/Page Not Found 这类**提取器不做**的判断 | 丢掉了廉价且有效的信号 |

### 为什么推荐 B

- **标题维度修好即生效**：实测 `"Page Not Found"` / `"Home | Example"` 都能正确判定，
  且提取器的 `ExtractedContent.title` **本来就有**，只是被 `_fetch_url` 丢了。
- **内容维度必须收窄**：长正文（已去导航）里做占比检测没有意义；
  但**短内容**（<100 字符已被 Rule 1 挡，100–500 字符）仍可能是纯导航页，
  这时它有实际价值。
- **阈值同时要修**：把 `> 0.5` 改成「短语按 substring 计数 + 阈值放宽」
  或「导航短语命中数 ≥ 3」—— 单纯修关键词匹配仍过不了 50%。

### B 的具体改动点

| # | 位置 | 改动 |
|---|---|---|
| 1 | `gatherer._fetch_url` | 返回 `tuple[str, str]`（text, title），或直接返回 `ExtractedContent` |
| 2 | `gatherer.py:215` / `:292` | 用返回的 title 填 `source_candidate["title"]` |
| 3 | `source_filter._is_nav_page` | 短语改 `phrase in content.lower()`；阈值改为「短语命中 ≥ 3 或 命中比例 > 0.4」 |
| 4 | `source_filter._is_nav_page` | 内容维度加前置条件 `len(content) <= 500` |
| 5 | 测试 | 现有 43 项中 2 项需按新行为更新；新增 title 传递与短语匹配用例 |

---

## 6. 影响面

| 场景 | 现状 | 修 B 后 |
|---|---|---|
| 404 / 错误页进 research | **可能进入**（被 Rule 4 质量分偶然挡住时才拦下） | 标题维度直接拒绝 |
| 纯导航短页 | **可能进入** | 被内容维度拒绝 |
| 正常长正文 | 正常保留 | 不变（内容维度不再介入） |
| 误杀风险 | — | 低：标题模式是精确字符串，短内容才做内容判定 |

---

## 7. 本次核实**未**发现的问题（避免误伤）

- `compute_quality_score` / `compute_evidence_score` 的加权与 clamp —— 正常
- `_normalize_url` —— 正常（语义是"在 tracking 参数处截断"，非"移除参数"）
- `_score_*` 各维度 —— 正常，已有 43 项测试锁定
- `_score_url_clarity` 的下限是 0.3 而非 0.0 —— 是扣分上限的必然结果，非 bug

---

## 7b. 实施结果（方案 B，commit `7f6b61e4`）

| # | 位置 | 实际改动 |
|---|---|---|
| 1 | `gatherer._fetch_url` | 签名 `-> str` 改为 `-> tuple[str, str]`；4 处 `return result.text` 改为 `return result.text, result.title or url`（提取器无标题时回落 URL）；`_do_fetch_sync` 同步改注解 |
| 2 | `gatherer._fetch_web_content` | `for fetch_url, fetched in zip(...)` 解包为 `text, page_title`；`isinstance(fetched, Exception)` 改 `BaseException`（`gather(return_exceptions=True)` 的类型要求）；`source_candidate["title"]` 与 `_add_source(...)` 都改用 `page_title` |
| 3 | `WebFetchStrategy.gather` | 同上：`content, page_title = await gatherer._fetch_url(...)`，两处使用 `page_title` |
| 4 | `_is_nav_page` | 短语改 `kw in content_lower`（substring）；新增 `NAV_CONTENT_MAX_CHARS = 500` 前置条件；改用 `NAV_CONTENT_MIN_HITS = 3`（**不同**短语命中数） |
| 5 | 测试 | 更新 2 项（短语匹配、长度短路），新增 9 项（3 个 `_fetch_url` 标题用例 + 3 个 `filter_sources` 端到端 + 短语/阈值/长度各 1） |

### 阈值为什么用「不同短语 ≥ 3」而不是「比例 > 0.4」

- `≥3` 已是强约束 —— 需要 **3 个不同的**导航短语同时出现，正常正文中概率极低。
- 比例条件在 `≥3` 之下是**冗余的**（长度 ≤500 的正文里 3 个短语必然有可观占比），
  再加比例只会让阈值更难解释。
- 配合长度上限（≤500 字符），把检测限定在"短页 + 多导航短语"这个真正有意义的场景。

### 实测：修复前 vs 修复后

| 输入 | 修复前 | 修复后 |
|---|---|---|
| 404 页（`title="Page Not Found"` 传对时） | `True`（但**生产传不到**，实际 `False`） | `True` ✅ 生产也能触发 |
| 纯导航短页 `Home Products About Us Contact Privacy Policy Terms of Service` | `False` | `True` ✅（5 个短语命中） |
| 短页仅 2 个导航短语 | `False` | `False` ✅ 不误杀 |
| 500 字符以上的长正文（哪怕含导航词） | `False` | `False` ✅ 跳过内容维度 |
| 正常研究报告正文 | `False` | `False` ✅ |

### 验证

| 检查 | 结果 |
|---|---|
| `test_apps_research_source_filter.py` | **45 passed**（原 43，+2） |
| `test_apps_research_gatherer_units.py` | **20 passed**（原 13，+7） |
| `test_phase4_diagnostic_logging.py` | 8 passed（mock 的 `_fetch_url` 已同步为 tuple） |
| 四项门禁 | ruff 干净 · mypy 416 文件 0 错 · 架构 0 violation · **pytest 5763 tests / 0 failures / 0 errors** |

---

## 8. 复现

```bash
# 现状：404 页与纯导航页都漏检
python -c "
from llmwikify.apps.research.harness.source_filter import SourceFilter
sf = SourceFilter()
print(sf._is_nav_page('https://example.com/missing', 'Page Not Found'))  # False
print(sf._is_nav_page('Page Not Found', 'Page Not Found'))                # True ← title 传对就生效
"

# 短语命中 5/10 = 50%，严格大于 0.5 仍不触发
python -c "
from llmwikify.apps.research.harness.source_filter import SourceFilter
c = 'Home Products About Us Contact Privacy Policy Terms of Service'
hits = [k for k in SourceFilter.NAV_CONTENT_KEYWORDS if k in c.lower()]
print(len(hits), len(c.split()), len(hits)/len(c.split()))   # 5 10 0.5
"
```

---

*关联: [json-truncation-repair-2026-11.md](json-truncation-repair-2026-11.md) ·
[mcp-tool-surface-2026-11.md](mcp-tool-surface-2026-11.md) —— 同属"补测试反查实现缺陷"系列*
