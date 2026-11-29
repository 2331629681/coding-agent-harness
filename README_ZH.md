> [English](README.md) · **简体中文**

# mini-harness

一个不依赖 Agent 框架的轻量 Coding Agent Harness（Python，openai SDK + pydantic + tiktoken）。
重点是**可切换的上下文管理策略**，以及在自建 30 题编程评测集上的对照实验。

## 架构

```
CLI (harness/__main__.py) / 评测 (eval/run_eval.py)
        │  都通过 harness/app.py::build(HarnessConfig) 装配
        ▼
Agent (harness/agent.py)  ── 主循环：prepare 上下文 → LLM → 执行工具 → 回填结果 → 直到无工具调用 / max_steps
  ├─ ContextStrategy (harness/context.py)   none | truncate | summarize | spill | spill_append，每次调用 LLM 前执行
  ├─ ToolRegistry (harness/tools.py)        签名→pydantic 模型→schema；校验失败/异常转成错误文本回传
  │    ├─ 内置工具 + Sandbox (harness/sandbox.py)   read/list/grep/edit/write/run_shell，路径锁定 + 命令三级权限
  │    ├─ delegate → Subagent (harness/subagent.py) 只读工具、独立上下文、只回传报告
  │    ├─ load_skill / read_skill_reference (harness/skills.py)  渐进式加载
  │    ├─ mcp__<server>__<tool> (harness/mcp.py)  手写 stdio JSON-RPC 客户端
  │    └─ remember (harness/memory.py)            写入项目记忆 HARNESS.md
  ├─ MeteredLLM / UsageMeter (harness/llm.py)  main / summary / subagent 分来源记账
  └─ Tracer                                     每次 LLM 调用、工具调用、压缩事件写 jsonl
SessionStore (harness/memory.py)  每步保存消息快照，--resume 继续
```

`harness/loop.py` 是最初的 <100 行最小原型循环，`agent.py` 是在它基础上的完整版。

## 关键设计

| 问题 | 做法 | 备选与取舍 |
|---|---|---|
| 并行工具调用 | 连续的只读调用并发执行，有副作用的调用串行作为屏障；结果按 tool_calls 原顺序回填；单个失败只影响自己那条结果 | 全并发：快但"先写后读"会乱序；全串行：简单但慢 |
| 错误处理 | 未知工具 / 非法 JSON / pydantic 校验失败 / 工具异常 / 权限拒绝，全部变成 `Error: ...` 文本回传，提示怎么改 | 抛异常终止：模型没机会自我修正 |
| 沙箱 | 进程级：路径 resolve 后必须在工作区内；shell 锁 cwd、超时杀进程树、截断输出、去掉含 KEY/TOKEN/SECRET 的环境变量；命令 allow/confirm/deny 三级 | Docker：真隔离但本机没装、磁盘不够；当前方案挡不住 `python -c` 访问外部文件，Sandbox 接口可换 docker exec 后端 |
| 压缩时机 | 高低水位：估计 token > trigger(20k) 才压缩，一次压到 target(10k) 以下 | 每步都压：前缀一直变，prompt cache 全部失效 |
| 缓存友好（v2 spill） | 大块输出在第一次进入上下文时就落盘、只留预览（这条消息还没发过，改它不破坏缓存）；之后历史尽量不改写；压缩后要再增长 trigger−target 才会再压；摘要压不出空间就丢弃 | 事后裁剪：每次都改写前缀；没有防抖：最近几轮本身超标时每步都压 |
| 压缩顺序 | 先按 tier 裁旧工具输出（便宜、无损可重取），仍超标再 LLM 摘要（贵、有损） | 直接摘要：每次多一次 LLM 调用且丢细节 |
| 分级保留 | bulky（读文件/grep/shell）→ 占位符 + 要点 + "可重新执行"；error → 保留头尾；keep（编辑结果、记忆、子 Agent 报告）→ 不动；最近 4 轮原样 | 统一截断：会把关键报错和大块日志一视同仁 |
| 摘要提示词 | 结构化：Progress / Files / Key facts / Dead ends / Next steps；要求原样引用标识符、不贴文件内容、限字数；旧摘要滚动合并 | 自由摘要：容易丢文件路径和"已经试过的失败方案" |
| 摘要丢信息 | 原始任务永不摘要；最近 K 轮原样；摘要保留文件清单便于重读；被裁的工具输出写明怎么重新获取；完整原始轨迹在 jsonl 里；摘要失败则只保留裁剪结果，不中断任务 | 可扩展：给模型一个检索历史轨迹的工具 |
| 切分边界 | 按"轮"切（assistant + 它的 tool 结果），保证每个 tool_call_id 都有来源 | 按消息条数切：会出现孤立的 tool 消息，API 直接报错 |
| Subagent 边界 | 只读、不可递归、独立 max_steps 与上下文策略实例、限字数报告（结论 + file:line 证据）；token 计入同一账本；只读所以多个 delegate 可以并行 | 子 Agent 也能写：两个上下文对同一文件认知不一致 |
| Skill | 启动只注入 name+description；load_skill 拿正文和 references 清单；read_skill_reference 读具体资料 | 全量注入：skill 越多每次请求越贵 |
| MCP | stdio 换行分隔 JSON-RPC；后台线程按 id 分发响应，支持并发请求；超时；server 退出唤醒所有等待者；tools/list 翻页 | 官方 SDK：省事但面试讲不清协议细节 |
| 记忆 | 会话：每步原子写入完整快照（压缩会改写历史，所以不做增量）；项目：HARNESS.md 注入 system prompt，超长只注入尾部 | 向量记忆：对单仓库编码任务收益不明显、引入依赖 |

## 运行

```bash
python -m venv .venv && .venv/Scripts/pip install -r requirements.txt
# .env: LLM_BASE_URL / LLM_API_KEY / LLM_MODEL（OpenAI 兼容）
.venv/Scripts/python -m harness "修复 xxx 并跑通测试" --workspace path/to/repo --strategy summarize --subagent \
    --mcp-config mcp.json --trace runs/t.jsonl
.venv/Scripts/python -m pytest -q                       # 单元测试
.venv/Scripts/python eval/validate_tasks.py             # 校验评测题
.venv/Scripts/python eval/run_eval.py --tag full        # 跑评测（可续跑）
.venv/Scripts/python eval/summarize_results.py --tag full
```

## 评测

### 设置

- 评测集：自建 30 题，在一个 3.5k 行的 Python 项目 `eval/base_repo` 上构造。其中 bugfix 12 / diagnosis 8 / feature 6 / refactor 4，diagnosis 题附带 260–410KB 的日志或 CSV。
- 判定：隐藏测试与原有测试套件全部通过才算 resolved。`eval/validate_tasks.py` 保证每题修复前失败、套用参考答案后通过。
- 模型：deepseek-v4.1-flash（thinking 关闭，temperature 0），最多 40 步。
- 压缩参数：trigger 8k / target 5k，最近 4 轮原样保留。这是有意设置的"预算受限"场景，不是模型的真实窗口上限。
- token 统计：用 API 返回的 usage，包含摘要调用和子 Agent 的消耗。费用按 DeepSeek 非高峰价计算：未命中缓存 1 元、命中 0.02 元、输出 4 元 / 百万 token。
- 原始数据：`runs/eval/full/`（4 种配置 × 30 题 = 120 次运行）、`runs/eval/subforce/`（补充实验 16 次）、`runs/eval/v2/`（spill 实验）、`runs/eval/v3/`（spill_append vs spill，60 次）、`runs/eval/hard2/`（难题集 4 配置 × 10 题 = 40 次）。每次运行都有 jsonl 轨迹，汇总表见 `summary.md`。
- 难题集复现：`python eval/tools/build_hard.py` 生成 `eval/tasks_hard/`，再 `python eval/run_eval.py --tag hard --task-dir eval/tasks_hard --configs baseline,summarize,spill,spill_append`。

### 主实验（30 题 × 4 种配置）

| 配置 | 解决率 | 平均总 token | 平均峰值上下文 | 最大峰值上下文 | 平均步数 | 缓存命中 | 平均费用 |
|---|---|---|---|---|---|---|---|
| baseline（不管理） | 30/30 | 68,850 | 8,146 | 21,943 | 8.4 | 76.1% | ¥0.0240 |
| truncate | 30/30 | 70,826 | 7,265 | 17,282 | 10.3 | 66.4% | ¥0.0319 |
| summarize（截断 + 摘要） | 30/30 | 69,914 | 6,986 (−14%) | 16,218 (−26%) | 10.4 | 70.3% | ¥0.0312 |
| summarize + subagent | 30/30 | 72,801 | 7,648 | 18,312 | 10.2 | 57.2% | ¥0.0416 |

### 诊断题子集（8 道大日志/大数据题），含"强制委派"补充实验

| 配置 | 解决率 | 平均总 token | 其中主 Agent 输入 | 其中子 Agent | 平均峰值上下文 | delegate 次数 | 缓存命中 | 平均费用 |
|---|---|---|---|---|---|---|---|---|
| baseline | 8/8 | 124,241 | 121,805 | 0 | 13,268 | 0 | 77% | ¥0.040 |
| truncate | 8/8 | 125,377 | 122,660 | 0 | 11,280 | 0 | 58% | ¥0.064 |
| summarize | 8/8 | 110,071 (−11%) | 102,194 | 0 | 9,342 (−30%) | 0 | 60% | ¥0.061 |
| summarize + subagent（模型自主决定） | 8/8 | 133,060 | 123,762 | 0 | 10,903 | 0 | 51% | ¥0.086 |
| baseline + 强制委派 | 8/8 | 149,870 | 113,883 | 33,626 | 11,101 | 3 | 73% | ¥0.054 |
| summarize + 强制委派 | 8/8 | 124,892 | 77,946 (−36%) | 41,074 | 8,494 (−36%) | 5 | 53% | ¥0.077 |

### 结论（如实记录）

1. **解决率没有区分度**。136 次运行全部解决，这是天花板效应：题目对这个模型偏简单，单次峰值上下文最大也只有 22k，远低于模型的窗口上限。所以"压缩能否提高解决率"这个问题，这套评测回答不了。
2. **压缩降低了峰值上下文，但没有省下总 token，反而更贵**：
   - summarize 让平均峰值降低 14%、最大峰值降低 26%（诊断题上降低 30%）。但全部 30 题的总 token 和 baseline 持平（+1.5%）。
   - 原因一：被裁掉的内容模型会再去读。read_file / grep / shell 的完全重复调用，baseline 只有 3 次，truncate 21 次，summarize 26 次；平均步数也从 8.4 增加到 10.4。
   - 原因二：每次压缩都改写历史前缀，prompt cache 失效。缓存命中从 76% 降到 66–70%。DeepSeek 的缓存命中价格只有未命中的 1/50，所以费用反而增加了约 30%。
   - 在这种"窗口足够、缓存很便宜"的条件下，不压缩才是最省钱的。压缩的价值在于窗口真正放不下的场景，或者需要控制单次请求延迟的场景。
3. **Subagent 不会被模型主动使用**。只给出"建议委派"的提示时，120 次运行里 delegate 调用次数是 0。改成强制委派以后，8 道题里也只触发了 3 次和 5 次。一旦真的用了，主 Agent 的输入 token 降低 36%，峰值上下文降低 36%；但子 Agent 自己要花 3–4 万 token，总量并没有减少。
4. **Agent 修改测试的情况**：有 28 次运行改动了 `tests/`，大多是新增测试，其中 t19、t27 的参考答案本身就要求改测试。判定用的是 Agent 看不到的隐藏测试，所以 resolved 仍然有效。

### v2：针对 v1 问题的改进（`spill` 策略）

v1 轨迹里查到三个问题：
- 被裁内容会被整段重读。
- 每次压缩都改写前缀，导致缓存失效。
- 压缩抖动：发生压缩的步骤里，约一半紧跟上一步又压一次（33 步里 15 步）；27 次摘要里有 8 次压完反而没变小。原因是最近 4 轮本身就超过 target，每一步都会重新触发。

`SpillStrategy`（`harness/context.py`）的对应做法：
- 工具输出超过 3000 token 时，在进入上下文时就落盘到 `.harness/spill/`，上下文里只留预览和路径，需要时用 grep 或 read_file 按段取。
- 压缩后把触发线抬到"压缩后大小 + (trigger − target)"。
- 摘要区小于 1500 token，或摘要后上下文没变小，就放弃这次摘要。

实验：baseline、summarize 各再跑 1 遍，spill 跑 2 遍，每题取两遍的平均值。95% 置信区间是按题做配对 bootstrap 得到的。

| 配置（每个 2 遍 × 30 题） | 解决率 | 平均费用 | 平均峰值上下文 | 发生压缩的步数 | 其中紧接上一步又压 | LLM 摘要次数 | 重复读取 |
|---|---|---|---|---|---|---|---|
| baseline | 60/60 | ¥0.0242 | 8,148 | 0 | 0 | 0 | 3 / 7 |
| summarize | 60/60 | ¥0.0323 | 6,986 | 33 / 30 | 15 / 10 | 27 / 19 | 26 / 17 |
| spill | 60/60 | ¥0.0295 | 7,173 | 18 / 21 | **0 / 0** | 4 / 6 | 17 / 18 |

| 对比（配对，95% CI） | 费用 | 峰值上下文 | 总 token |
|---|---|---|---|
| summarize vs baseline | +33.7% [+5.3%, +66.7%] | −14.3% [−26.7%, −3.8%] | +1.0% [−11%, +14%] |
| spill vs baseline | +22.3% [+1.8%, +46.2%] | −12.0% [−21.4%, −4.1%] | +1.3% [−10%, +13%] |
| spill vs summarize | −8.6% [−27.0%, +9.5%] | +2.7% [−2.9%, +8.7%] | +0.3% [−16%, +15%] |

结论（如实记录）：
1. **机制层面的改进是确定的**：压缩抖动从 25 次降到 0；LLM 摘要次数从 46 次降到 10 次（−78%）；发生压缩的步数减少 38%。峰值上下文和 summarize 持平，比 baseline 低 12%，这一点统计上显著。
2. **费用改进不显著**：spill 平均比 summarize 便宜 8.6%，但置信区间跨过 0；而且仍然显著比不压缩更贵（+22%）。在"窗口够用、缓存只要 1/50 价格"的条件下，不压缩依然是最省钱的。
3. **落盘没有减少重复读取**（17–18 次，summarize 是 17–26 次）。模型并不会去 grep 落盘文件，而是直接重新执行原工具。
4. **方差很大**：同一配置在诊断题上两遍的费用能差 34%（spill：¥0.050 和 ¥0.066）。前缀完全没变的 baseline 也有约 15% 的调用缓存命中接近 0，这是服务端的随机性。所以只跑一遍得出的小差异都不可信，v1 结论里"summarize 比 baseline 贵 30%"在两遍数据下仍然成立（+34%）。

v2 留下两条后续方向，下面的 v3 和难题集分别对应：

### v3：追加式压缩（`spill_append`）

spill 的回退压缩仍然从**最旧**的输出开始裁、而且会重写旧摘要——第一个改动点靠前，它之后的整段历史都要按未命中价重新计费。`SpillAppendStrategy` 把裁剪方向改成**从靠近最近轮的输出开始**（newest-first），旧摘要冻结不再重写，只在新段落上追加摘要。目的是让缓存失效的范围尽量小。

| 配置（原始 30 题，各 1 遍） | 解决率 | 平均费用 | 平均峰值上下文 |
|---|---|---|---|
| spill | 30/30 | ¥0.0305 | 7,261 |
| spill_append | 30/30 | ¥0.0279 | 7,229 |

| 对比（配对 bootstrap 95% CI） | 费用 | 峰值上下文 | 总 token |
|---|---|---|---|
| spill_append vs spill | −8.4% [−26.5%, +26.6%] | −0.4% [−6.8%, +8.0%] | −4.3% [−21.7%, +26.6%] |

结论（如实记录）：**在原始题上测不出差异**。置信区间全部跨过 0。原因是原始题历史太短，每次压缩平均只裁掉 4 条消息，无论从旧端还是新端裁，改动点位置几乎一样，缓存失效范围没区别。追加式压缩只有在"历史很长、压缩频繁发生"时才可能显现收益——这正是难题集要验证的。

### 难题集：让上下文窗口真正成为瓶颈

主实验是天花板效应（单次峰值最大才 22k，远低于模型窗口）。为此用 `eval/tools/build_hard.py` 确定性生成 10 道难题（多模块重构、>1MB 日志/CSV 诊断、跨文件 feature），峰值被推到原始题的 4–5 倍。题集约 23MB，不入库，可一键重算。

| 配置（难题集 10 题，trigger 8k） | 解决率 | 平均费用 | 平均峰值上下文 | 平均步数 | 撞 max_steps |
|---|---|---|---|---|---|
| baseline（不压缩） | **8/10** | **¥0.122** | 29,661 | 28.1 | 3 |
| summarize | 4/10 | ¥0.448 | 17,145 (−42%) | 33.7 | 7 |
| spill | 6/10 | ¥0.293 | 17,909 (−40%) | 34.8 | 5 |
| spill_append | 6/10 | ¥0.261 | 18,994 (−36%) | 38.6 | 9 |

| 费用对比 baseline（配对 bootstrap 95% CI） |  |
|---|---|
| summarize vs baseline | +268% [+138%, +410%] |
| spill vs baseline | +140% [+67%, +224%] |
| spill_append vs baseline | +115% [+70%, +172%] |

结论（如实记录）：

1. **压缩机制是有效的**：峰值上下文被压低 36–42%，这是它该做的事，做到了。
2. **但在这套题上压缩显著更贵，解决题数也更少**：三个压缩策略的费用是不压缩的 2.1–3.7 倍，置信区间全部远离 0，显著。解决题数不压缩 8/10、压缩 4–6/10，方向一致，但 10 题样本下置信区间跨 0（不压缩 vs summarize：+0.4 [−0.1, +0.9]），不显著，要确认需要扩大题量。可能的原因是难题的答案依赖大日志里的具体行，压缩把它裁掉后，模型要么反复重读落盘文件、要么丢了线索——平均步数从 28 涨到 34–39，撞 max_steps 的次数从 3 涨到 5–9。峰值变小省下的，远不够抵消重读和多走的步数。
3. **v2/v3 的改进在长上下文场景下相对朴素摘要显著省钱**：spill / spill_append 比 summarize 便宜 35% [−52%, −10%] / 42% [−57%, −10%]；解决 6 题对 4 题，同样不显著。spill_append 是三个压缩策略里最省的（¥0.261），和"newest-first 在长历史上才有收益"的推断一致，但它与 spill 的差异未做检验，不作为结论。
4. **但再好的压缩仍然输给不压缩**。真正的教训是：trigger=8k 对这套题太激进，在窗口其实还装得下时就触发了压缩。压缩只有在内容**真的超过模型窗口**时才划算；DeepSeek 窗口很大，这套题还没逼到那一步，我们用 8k 的低触发线人为强压，代价就直接体现在解决率上。要让压缩赢，得把题做到峰值逼近真实窗口上限（几十万 token），或改用更贴近窗口的 trigger。

一句话总结整个评测：**压缩不是"更好的默认"，而是"窗口放不下时的止损"。** 窗口够用、缓存便宜（命中价 1/50）时，不压缩在费用和解决率上都更优；只有当上下文真的溢出，压缩从"更贵"变成"唯一能跑下去的选择"。这个结论比"我做了个很厉害的压缩策略"更经得起追问。
