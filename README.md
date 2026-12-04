<div align="center">

# agent-control-tower

**你只跟一个 agent 说话；干活的是多个角色 agent；说"做完了"之前先过验证。**

面向角色制 AI agent 团队的本地控制塔 —— 派活、回执、校验、接受或打回。
DSH 优先，适配器可换，无 SaaS、无数据库、无守护进程。

[![简体中文](https://img.shields.io/badge/lang-%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-red.svg)](README.md) [![English](https://img.shields.io/badge/lang-English-blue.svg)](README.en.md)

[![Python](https://img.shields.io/badge/python-3.10%2B-3776AB?style=flat&logo=python&logoColor=white)](pyproject.toml)
[![License](https://img.shields.io/badge/license-MIT-2EA44F?style=flat)](LICENSE)
[![Tests](https://img.shields.io/badge/tests-CI%20green-brightgreen?style=flat)](https://github.com/evolution301/agent-control-tower/actions/workflows/ci.yml)
[![CI](https://github.com/evolution301/agent-control-tower/actions/workflows/ci.yml/badge.svg)](https://github.com/evolution301/agent-control-tower/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/evolution301/agent-control-tower?style=flat&label=release)](https://github.com/evolution301/agent-control-tower/releases)
[![DeepSeek Harness](https://img.shields.io/badge/DeepSeek%20Harness-plugin-D97757?style=flat)](packages/dsh-tower)

</div>

![architecture](docs/assets/architecture.png)

## 这是什么（30 秒）

`agent-control-tower` 是给 AI agent 团队用的本地控制塔（塔台：调度所有角色 bot 的本地指挥台）。你只跟一个"秘书"agent 说话（秘书：你唯一直接对话的 agent，负责派活、收口、给你带证据的结论）；它把活分给侧栏里的角色 bot，收回执，拿真实文件系统和真实测试运行去核对每一个说法，最后给你一个带证据的结论。第一原则是"先有证据，再说做完了"——它不是 SaaS，不是数据库，也没有守护进程：一个文件目录、一个 CLI、一个 DSH 插件，对 git 友好，拷到另一台机器上照样能跑。

## 它解决什么问题

1. **bot 互相踩文件。** → 角色道（每个角色独占的工作区和写权限边界）+ `write_scopes`，运行时物理上不让一个角色改另一个角色的文件。
2. **bot 说"做完了"，文件却不存在。** → 报告里的文件必须真实存在，并且声明的检查命令必须在隔离的 git worktree 快照里重跑通过，否则验证门（accept 之前用真实文件和真实命令核对回执）直接拒绝。
3. **活丢在侧栏里，没人知道谁卡住了。** → 截止时间、心跳，`tower worker --status` 列出每个在跑的任务，逾期任务自动催办。
4. **加一个 bot 要重启 DSH 还要手改注册表。** → 会话池：认领一个预注册会话，立刻可见（`adapters.dsh.pool_size`）。
5. **自己审自己，永远 100% 通过。** → 专职 qa 审查员跑对抗审查（审查门：验证通过后由独立 qa 再挑毛病，发现必须带证据）；每条发现必须带可复现的命令和输出，否则不算数。

## 功能全景

1. **先开会，再决策，最后才干活。** `tower kickoff --discuss` 让各组长先开两轮会：第一轮摆立场、提问题，第二轮做决策、给承诺；产出的方案（分工、验收标准、合并顺序）写进任务包，之后派进这个组的每个任务都自动继承这套方案。每轮 90 秒硬超时，缺席的组长记 `absent`，会开不完也不会把流程挂死。纪要和任务包全程落在 `.tower/` 里，随时可以回放。
2. **自我进化，三个闭环。** 审查闭环：qa 审查员专职"弄坏这个改动"，每条发现必须带可复现的命令和输出，没证据不算数；被驳回的活带着证据自动重做。度量闭环：verified rate 和 rework rate 都是真实统计，不是"永远 100%"这种假话。记录闭环：任务史、纪要、判定全部落盘，可审计。
3. **自己学会技能。** 任务验证通过并被接受后，用 `tower skill save` 把做法沉淀成 playbook（步骤、输出格式、验收命令），存进 `roles/<role>/skills/`；之后派给同一角色的任务会自动注入技能索引——解决过一次的问题，团队就永远会了。

## 它是怎么工作的

```
你 → tower dispatch → .tower/tasks/ + .tower/queue/ → worker（心跳、截止时间）
   → 该角色的 DSH 会话 → bot 干活并写报告（## Status / Summary / Files / Checks）
   → 塔台校验（文件在不在？命令过没过？worktree 快照）
   → 通过：qa 审查员试着打穿这次改动（发现必须带命令 + 输出）
   → accept；有实证发现：rework；校验失败：带原话自动 rework
```

每个箭头一行：

- **你 → `tower dispatch`**：你的 brief 变成一份契约，写清写权限、截止时间和回执要求。
- **`tower dispatch` → `.tower/tasks/` + `.tower/queue/`**：任务是磁盘上的文件，作业是队列里的一条；没有任何东西只活在聊天里。
- **队列 → worker**：一个 worker 进程原子认领作业，跑线程池（默认 4），写心跳并盯截止时间。
- **worker → 该角色的 DSH 会话**：作业投进这个角色的长期会话，bot 保留自己的上下文。
- **会话 → bot + 报告**：bot 干完活按契约交回执：`## Status`、`## Summary`、`## Files`、`## Checks`。
- **报告 → 校验**：塔台逐个 stat 报告里的文件，并在干净的 worktree 快照里重跑声明的命令；没有真实运行的说法过不了。
- **校验 → qa**：报告校验通过后，审查角色拿到一轮对抗审查，发现必须附命令和输出。
- **qa → accept 或 rework**：干净通过就 accept；有实证发现就带着证据打回；校验失败则带原话自动 rework。

`tower.toml` 声明角色 → 会话、写权限、截止时间和审查角色——这个文件本身就是组织架构图。DSH 插件把 `tower_*` 工具注册进会话，秘书不用离开聊天窗口就能派活。开会发生在干活之前：`tower kickoff --discuss` 让各条线的 lead 在任何 bot 开工前先对齐计划、分工和验收线。

## 60 秒演示（不需要模型、不需要网络、不需要 Key）

```bash
tower demo
```

```
[1] dispatched T-0001 -> reported
[2] verify: PASS
[3] accepted T-0001
[4] ledger lines: 5
```

`mock` 适配器会写一个占位交付物和一份**格式正确**的报告，所以整条派活→回执→校验→接受链路是确定的、可进 CI 的。

## 用 DSH 跑（主推）

这套模式本来就是从一个真实的 [DeepSeek Harness](https://github.com/) 部署里抽出来的：一个 lead 会话带多个长期角色会话跑完多周项目，每个交付都先验证再接受。

```yaml
# tower.toml
roles:
  frontend:
    description: 版式、组件、样式、浏览器双端验证。
    adapter: dsh
    write_scopes: ["web/"]

adapters:
  dsh:
    base_url: "http://127.0.0.1:65163"
    sessions:
      frontend: "session-acc99990-..."
```

→ 完整步骤见 **[docs/dsh-quickstart.md](docs/dsh-quickstart.md)**（建角色会话、接配置、跑闭环，以及参考项目踩过的 5 个坑和代码里怎么防）。

### 在 DSH 会话里直接调用：`packages/dsh-tower`

配套插件在 harness 工具注册表里注册 29 个工具，会话不用离开对话窗口；最常用的五个：

```bash
dsh plugin --profile <name> add ./packages/dsh-tower
```

`tower_dispatch` · `tower_inbox` · `tower_accept` · `tower_rework` · `tower_status`
→ [packages/dsh-tower](packages/dsh-tower/README.md)

## 异步派单与中继（0.9.x）

```python
# DSH 插件
tower_dispatch { role, brief, async: true }     # <1s 返回任务号，worker 后台跑
tower_relay    { to, message, await_receipt: true }
```

```bash
# CLI
tower dispatch seo "..." --async          # 立即返回；后台 worker 跑 adapter + 自动分诊
tower worker --once                       # 手动清队列（一般不用，自动拉起）
tower relay --to <目标> -m "..." [--await-receipt] [--timeout 45m] [--wait 回执文件]
```

- `--to` 支持三种写法：**会话 id** / **`role:<角色名>`** / **标题唯一子串**；别名 `tower` = 本塔收件箱。
- 结算（自动验收/打回/升级）后写一条 `async_settled` 到 `tower inbox`；配置
  `notify.kind: lead_session` + `session:` 时还会推一条消息到 lead 会话。
- 回执：对方用 `tower relay --to tower --reply <R-id> -m "..."` 回话（或 `--wait <文件>`
  直接盯文件），`relay_receipt` / `relay_timeout` 落 inbox。

```yaml
# tower.toml
dispatch_mode: sync     # 默认 sync 完全兼容；async 全塔异步
workers: 4              # worker 线程池
async_roles: [seo, ops] # 角色级覆盖
notify:
  kind: lead_session
  session: session-…
```

### 上下文卫生（0.10.2）

`tower ctx` 打印各会话 contextPressure（≥50% 标 ⚠，John 规则：50% 必须压缩）；DSH 插件 `tower_compact { session }` 在宿主进程内直接调用压缩服务（等价原生 /compact，不多花一个 turn），支持 `role:<角色名>` 定位。

DSH 自带自动压缩（`@deepseek-ai/dsh-compaction-basic`，base 默认挂载）。阈值在 `compaction-basic.thresholdRatio`（默认 **0.8**）；在 cordis patch 里改成 **0.5** 即全局「50% 自动压缩」，无需任何插件：
```yaml
- id: compaction-basic
  config:
    thresholdRatio: 0.5
```
插件的 `tower_compact { session }` 保留为手动一键触发；`tower ctx` 照常打印各会话实时压力。

## 实时看板、蜂群与模式面板（0.8+ / Swarm / Modes）

`tower panel` 起来后可切换三个视图：
- **`/`**：运营总控值守台（聚焦「需要你决定」与任务流转）；
- **`/swarm`**：**蜂群实时面板** —— 公开共享消息板（`@名字` 唤醒）、工蜂状态灯（`working` / `waiting` / `stopped` / `killed`）、独立工位（`inherit` / `share` / `branch`）状态、一键召唤/换模型/质检验收/合并工位；
- **`/modes`**：**模式武器库控制台** —— 顶部 4-KPI 指标条、交互式「模式智能选型器」（一键复制 CLI 与 DSH `/slash` 指令），以及 `/plan`、`/goal`、`/boost`、`/teamwork`、`/run-workflow`、`/schedule`、`/browser`、`/learn` 实时操作台。

每个数字的口径见 `docs/board-model.md`，中英切换 `?lang=zh|en`。蜂群混合架构见 **[docs/swarm.md](docs/swarm.md)**，十大原生模式全栈指南见 **[docs/antigravity-modes.md](docs/antigravity-modes.md)**。

## 闭环长什么样

![demo](docs/assets/demo.gif)

| 派活 | 校验后接受 |
|---|---|
| ![dispatch](docs/assets/terminal-dispatch.png) | ![accept](docs/assets/terminal-accept.png) |

| 审计轨迹（就是文件） |
|---|
| ![status](docs/assets/terminal-status.png) |

```bash
tower dispatch frontend "重做首页版式。交付 1440/390 前后截图和逐段说明。"
tower inbox                      # 角色交了什么都在这
tower accept T-0001              # 文件真的存在？checks 带结果？verify_commands 过？
tower rework T-0001 --note "Checks 没写结果，重跑测试"
```

## 适合谁用

**合适**

- 你已经在同时跑 **2–8 个 agent 会话**（DSH、Claude Code、Codex、Cursor、Aider、直接调 API），并且正在充当它们之间的人肉中转站
- **独立开发者 / 小团队**，在做多工种协作的项目：应用（后端 + 前端 + QA）、内容站（调研→文案→设计→SEO）、数据管道
- **乙方 / 外包 / 代运营**，需要向客户证明"做了什么、怎么验的"——ledger 和报告就是答案
- 被 agent 一句"done"坑过的人
- 想把 agent 工作放进 **CI / 自动化**：`tower demo` 可以离线 1 秒跑完整个闭环

**不合适**

- 一次性小任务（"把这个变量改名"）——直接一个 prompt 更快
- 你希望 agent 之间自由通信——这套是刻意设计的中心辐射结构
- 你想要托管面板 / 多租户服务——这是本地 CLI + 适配器

## 你会得到什么

| 没有这套 | 有了这套 |
|---|---|
| 你在多个窗口之间复制粘贴 brief | `tower dispatch <role> "<brief>"`，契约和写权限一起下发 |
| "Done ✅"，没有证据 | 报告必须写 **Files**（文件要真存在）和 **Checks**（每行要带结果）；`verify_commands` 真的会跑 |
| 交付物散落在聊天里 | 交付物在 `roles/<role>/`，报告是 `<task>-REPORT.md` |
| 没人知道谁改了什么 | 追加式 `.tower/ledger.jsonl`，带时间戳 |
| 轮次无限循环 | `round` 计数 + `max_rounds`，到头就停下让你升级人工 |
| 两个 agent 互相覆盖 | 每个角色一个 `write_scopes`，一个目录 |
| 上下文一压缩就丢活 | 状态落盘，`tower rework T-0012` 带着意见继续 |
| 项目没法交接 | 报告和任务的 `git log` 本身就是交接文档 |
| 每份回执都要你读一遍才知道要不要人插手 | `tower attention` 只列 `ready` / `blocked` / `failed` |
| 重试或双击产生重复任务 | `tower dispatch --key <id>` 直接返回已有任务 |

## 0.20 有什么新东西：反重力十大原生模式全栈移植

把反重力（Antigravity）全套 10 大协作与门禁模式完整移植进本地控制塔、DSH 插件（扩展至 **29 个工具 + 新增 14 个模式 `/slash` 命令，共 16 个斜杠命令**）与离线 `/modes` 网页控制台。按任务规模精准选武器：小改动单智能体直连不白耗集群额度，复杂工程全部落盘 `.tower/` 纯文本目录并受硬门禁保护：

![modes-panel](docs/assets/modes-panel.png)

- **智能选型路由器（`tower modes` / `/tower-modes`）**：内置 10 大模式选型矩阵与确定性分类器，输入任务描述即返回推荐模式、选型理由与可复制 CLI / DSH 命令，自动拦截“改一行代码也盲目开集群”。
- **方案对齐与签字门禁（`tower plan` / `/plan` · `/grill-me`）**：先针对架构、改动禁区、异常兜底与验收标准生成 4 道追问，再写编号分步草案；未经人工 `approve` 签字严禁进入 `execute`（支持一键扇出到蜂群 `share` 独立工位或按角色派发）。
- **可验证长期死磕闭环（`tower goal` / `/goal`）**：拒绝无客观验证命令的空头目标；在工作区实跑 `verify_commands`，失败自动把真实报错派给修复角色重跑复验，直到全绿 `achieved` 或预算耗尽。
- **四步深度排障与异体严审（`tower boost` / `/boost`）**：强制执行 `reproduce（复现）→ root-cause（查根因）→ fix（修复实跑过测）→ review（独立复查）` 状态机，硬性规定复查角色严禁等于修复角色（干活与验货分离）。
- **编排流水线与跨天里程碑（`tower workflow` · `tower teamwork` / `/run-workflow` · `/teamwork`）**：支持 Python `step` / `parallel` / `pipeline` / `phase` 门禁脚本编排；跨多天大型研发默认仅解锁第 1 阶段，核验真实落盘文件并人工 `signoff` 放行后才解锁下一阶段。
- **非阻塞定时、双视口真机验货与经验固化（`tower schedule` · `tower browser` · `tower learn`）**：纯计算 5 段 Cron 与倒计时调度（零 `sleep` 阻塞，`worker` 自动 `tick`）；干净 URL 剥离追踪参数实测 `1440×900` + `390×844` 双视口与 JSON-LD 去重；踩坑经验版本化沉淀进 `.tower/skills/` 并监控 150k 上下文健康度。
- **离线 `/modes` 模式武器库面板**：`tower panel` 新增 `/modes` 视图（零 CDN、明暗双主题、同源回环写保护），集成 4-KPI 状态条、交互式模式智能选型器与 8 栏实时工作台。

快速上手（复制粘贴即可跑）：

```bash
# 1. 输入任务描述，确定性推荐最合适的协作模式
tower modes recommend "偶现死锁 Bug 需要先复现再查根因并由独立 QA 复核"

# 2. 复杂需求先追问边界、起草步骤、人工签字批准后再执行
tower plan grill "重构多币种账单结算模块" --title "结算重构"
tower plan draft "重构多币种账单结算模块" --plan-id PL-0001 --steps "定义模型" "实现结算逻辑" "补齐回归单测"
tower plan approve PL-0001 --note "边界清晰，准予执行"

# 3. 设立带客观验证命令的死磕目标并实跑校验
tower goal set "单元测试全绿达标" --verify "python -m pytest -q" --role backend --max-iter 5
tower goal check GL-0001

# 4. 注册非阻塞 Cron 定时巡检 + 沉淀踩坑经验技能卡
tower schedule add morning-check --cron "0 9 * * *" --action inbox --prompt "检查逾期与阻塞队列"
tower learn add "SQLite 锁超时防坑" --problem "并发写库锁冲突" --fix "开启 WAL 并串行化写事务"

# 5. 打开离线模式武器库网页控制台
tower panel   # 浏览器访问 http://127.0.0.1:8787/modes
```

→ 完整 10 大模式状态机、DSH `/slash` 命令与落盘结构见 **[docs/antigravity-modes.md](docs/antigravity-modes.md)**。

## 0.19 有什么新东西：蜂群混合模式（Swarm Mode）

把「公开共享消息板 + `@唤醒` + 动态招人分片 + 独立工位 + 无损换模型」的蜂群协作体验，和控制塔最硬核的「真文件实查 + `verify_commands` 真跑 + 合并门」融为一体。全部状态以纯文本落在 `.tower/swarm/`，关键动作同步记入 `.tower/ledger.jsonl`，现有 `tower.toml` 无需修改即可启用。

![swarm-panel](docs/assets/swarm-panel.png)

- **公开共享消息板 + `@唤醒` + 自动复活。** 所有派活、回复、换模型和质检结果统一落在 `.tower/swarm/board.jsonl`。工蜂空闲时处于 `waiting`（零消耗），群里发 `@名字` 或 `@all` 立刻唤醒；离线/暂停的 `stopped` 工蜂被 `@` 时自动复活。
- **随时动态招人、分片并行、记忆克隆与帮手招帮手。** 不用提前把所有角色写死在配置里：`tower swarm add` 支持 `--n N` 克隆同构工蜂、`--tasks ...` 按清单分片并行、`--fork <老工蜂>` 复制既有对话记忆续跑，也允许在岗工蜂通过 `--by <自己>` 召唤并管理自己的小帮手。
- **独立工位隔离 + 安全合并清理。** 三种工位模式按需选用：`inherit`（共享主目录，适合只读审查/QA）、`share`（`git worktree` 独立工作副本，非 git 目录自动降级为安全拷贝，多人改代码互不踩文件）、`branch`（独立本地克隆）。通过 `merge` 合并回主分支，`kill` 永久解散时自动清理临时工位（默认拦截未合并改动，防止误删成果）。
- **多后端单工蜂路由 + 无损换模型。** 每只工蜂可分别指定 `mock` / `cli` / `openai` / `dsh` 后端与模型；额度用完或任务变难时，`tower swarm model <工蜂> <新模型> --reason "..."` 原地切换引擎、完整保留对话记忆与工位并自动续跑。
- **控制塔质检门 + 巡检催办。** `tower swarm verify <工蜂> --land` 先检查声明文件是否真实存在、再在工蜂工位里真实跑完 `verify_commands`，全部通过才自动合并，失败则把真实报错 `@回` 群里返工；`tower swarm monitor --nudge` 自动排查卡死的 `working` 工蜂与未响应 `@提及` 并催办。
- **离线实时 `/swarm` 网页看板。** `tower panel` 新增 `/swarm` 视图（零 CDN 离线哑光主题、明暗双色、同源回环写保护），实时展示 4 色状态灯、工位/未合并徽章、一键召唤/换模型/质检/合并/解散，以及底部 `@提及` 群聊发送框。

快速上手（复制粘贴即可跑）：

```bash
# 1. 离线 1 秒体验完整蜂群闭环（无需模型、无需网络）
tower swarm demo

# 2. 按模块分片召唤多只工蜂（独立 git worktree 工位）
tower swarm add coder --brief "按模块补齐代码与测试" --tasks "auth模块" "pay模块" --workspace share --model openai:gpt-4.1-mini

# 3. 克隆 coder-1 的对话记忆召唤只读审查工蜂
tower swarm add qa --brief "复核 coder-1 的改动" --fork coder-1 --workspace inherit

# 4. 在公开消息板 @唤醒 指定工蜂（或 @all）
tower swarm post "@coder-1 补充边界单测并重跑验证"

# 5. 无损换模型（保留工蜂完整历史记忆与工位）
tower swarm model coder-1 claude-sonnet-4 --reason "复杂逻辑切换更强模型"

# 6. 走控制塔质检门，通过后自动合并独立工位
tower swarm verify coder-1 --land

# 7. 打开离线实时蜂群面板
tower panel   # 浏览器访问 http://127.0.0.1:8787/swarm
```

→ 完整架构、磁盘结构与权限边界见 **[docs/swarm.md](docs/swarm.md)**。

## 0.18 有什么新东西

- **派活前先开会。** `tower kickoff "<brief>" --role backend --role qa` 写出计划、分工、验收线和合并顺序；`[kickoff].require = true` 时，包不完整 `dispatch` 直接拒绝开工。
- **会议真的把包填满。** `--discuss` 加一轮开会（每轮 90 秒，缺席角色记录在案），`--json` 在 `package.discuss` 之外给出顶层 `discuss: {state, absent, seconds}`。
- **有牙齿的审查闸。** 塔台有可用审查角色时，没有 qa 结论的任务 `tower accept` 会拒绝；`--no-review` 留下显式豁免记录，而不是静默放过。
- **会话池。** 配好 `adapters.dsh.pool_size`，用 `tower dsh pool list` 查看；`tower role add` 会认领一个空闲会话——新 bot 不用重启 DSH 就能看见。
- **真正的 worker 并发。** `tower worker --concurrency N` 指定池大小（默认取 `workers`，否则 4），`tower worker --status` 列出每个在跑的任务；第二个 worker 会拒绝启动并报出持锁进程的 pid。
- **诚实的生命周期。** 迟到和不完整的回执如实记录；输入不可信的校验降级为 `verify-deferred`；人工已接受后迟到的 settle 以 `settle_ignored` 丢弃，而 accept 会取消还在跑的那一轮。
- **面板写入有闸。** 写入要求 loopback 的 `Host`、缺省或同源的 `Origin`、以及缺省或 `same-origin` 的 `Sec-Fetch-Site`；`?project=` 不能指向面板未启动时的项目。
- **引导式建队。** `tower role add --guided --template b2b-site` 一次写好角色、会话、角色章程和侧栏注册表。
- **一任务一房间。** 每次派单都挂到一个组，组按 `created → discussing → working → reviewing → closed` 走，accept 后归档。
- **一个技能库。** `.tower/skills` 跨角色共享：search、show、patch（带历史）和 stats。

## 部署守卫：线上文件漂移时绝不覆盖

bot 直接改了**线上**主题文件、本地工作副本没同步，下一次正常 upload 把线上改动静默
抹掉（2026-11-11 事故）。塔台现在内置这道闸：

```bash
tower deploy check generatepress-child/functions.php --remote ./functions.php
# in_sync       → 无需上传
# local_changed → 可以上传（只有本地变了）
# remote_drift  → 拒绝：先 `tower deploy pull ...`
```

`init` 以当前线上状态建基线；`pull` 把线上内容拉回本地（本地旧版备份到
`.tower/deploy/backup/`）；`done` 验证上传确实生效并推进基线。所有动作进 ledger，
回执写 `.tower/deploy/receipts/`，带 `--role <角色>` 时还追加到
`roles/<角色>/DEPLOY-SYNC.md`。读远端只需一行配置：

```yaml
deploy:
  fetch: ["{python}", "-m", "control_tower.deploy_fetch",
          "--cwd", "<站点>/generatepress-child", "--remote", "{remote}"]
```

`--remote` 规范写法是主题内相对路径 `./functions.php`；`wp-content/themes/<主题>/…` 也会被自动归一化。把纪律写进 `docs/deploy-rules.md`，它会随每次派单注入 bot 的 prompt。

## 安装

```bash
git clone https://github.com/evolution301/agent-control-tower.git
cd agent-control-tower
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e .
```

Python 3.10+，运行时只依赖 `PyYAML`。

版本以 `v0.18.0`、`v0.18.5` 到 `v0.19.0` 打在 [GitHub Releases](https://github.com/evolution301/agent-control-tower/releases) 上。

## 面板：一眼看清谁在干什么

同一份快照的两种呈现 —— 终端 `tower board` 和本地只读网页 `tower panel`。**"等人"的排最前，健康状态不占地方。**

![panel](docs/assets/panel.png)

```bash
tower board            # 打印一次
tower board --watch    # 原地刷新（tmux/ssh 友好）
tower panel            # http://127.0.0.1:8787/  只读，2 秒自刷新
```

顺序固定：**需要你决定**（ready/blocked/failed，每个带那一个具体问题）→ **进行中** → **各角色此刻在做什么** → ledger 尾巴。
读的就是 CLI 读的那几个文件，没有数据库、没有守护进程、不写任何东西。

## 命令打给哪个塔台？

解析顺序严格是：**`--workspace <目录>` > 从 cwd 向上找到 `tower.toml` > 报错**。
CLI **不会**回落到全局「活跃项目」指针（`tower projects use`）——多个塔台并存时
它曾把 `say` / `dispatch` / `accept` 静默投到别的塔台（2026-11-10 实测）。● 指针只
影响 GUI 面板，不影响 CLI 写操作。

所有写操作（`dispatch`、`accept`、`rework`、`relay`、`say`、`escalate`、`batch`、
`restate`、`review`、`attention claim|resolve`）都会在 stderr 先打印
`resolved workspace = <路径>`，`--json` 时 stdout 仍是单一可解析 JSON。

```bash
tower --workspace G:/projects/tower-a dispatch ops "deploy"
```

## 适配器

适配器是唯一知道"怎么让 agent 动起来"的组件。四个后端同一套契约：

| 适配器 | 驱动什么 | 什么时候用 |
|---|---|---|
| `dsh` | 活着的 DeepSeek Harness 会话（`session/prompt`，排队投递） | **主推**：带浏览器/终端工具的长会话 |
| `cli` | 任何吃 prompt 的 agent 二进制（`claude -p`、`codex exec`、Aider、你自己的脚本） | 你本来就在用 agent CLI |
| `openai` | 任何 OpenAI 兼容 `/chat/completions`，配一个极小的 `run_shell` 循环 | 托管模型、vLLM、Ollama |
| `mock` | 什么也不驱动，只写占位交付物 | 测试、演示、CI |

自己加一个大约 40 行 → [docs/adapters.md](docs/adapters.md)。

## 回执契约（以及为什么必须有校验器）

```markdown
## Status         → progress | waiting | ready | blocked | failed | dropped
## Summary        → 2–5 句话
## Files          → - <路径> — <改了什么>            （文件必须真实存在）
## Checks         → - <实际跑的命令> → <实际看到的结果>  （只写命令 = 不合格）
## Open issues    → 没做完的，或 "none"
## Attention      → 仅当 Status 是 blocked/failed：一个具体问题
```

状态是一套封闭词表，来自 DeepSeek 的 [dsh-superagent](https://github.com/deepseek-ai/dsh-superagent-prototype) 研究原型：
lead 按状态路由而不是读散文，`tower attention` 只显示真的在等人的任务。我们抄了什么、刻意没抄什么，见
[docs/superagent-ideas.md](docs/superagent-ideas.md)。

`tower accept` 会机械地拒掉：缺章节 · check 没带结果 · 报告里的文件不存在 · `verify_commands` 任何一条失败。

```yaml
verify_commands:
  - "pytest -q"
  - "npm run build"
```

这就是"agent 说它能跑"和"控制塔验过了"的区别。

## 命令

| 命令 | 作用 |
|---|---|
| `tower init <dir>` | 生成配置和角色目录 |
| `tower dispatch <role> "<brief>" [--due 90m]` | 建任务并执行（`--key` 幂等，`--due` 给期限） |
| `tower dispatch <role> "<brief>" --restate` | 复述确认：角色先用自己的话复述 brief，不派活 |
| `tower restate ok <task>` | 接受复述，这时才真正派活 |
| `tower say <谁> <对谁> "…"` | bot 对 bot 留言：同时投进对方会话 + 归档给总控，发完即走不等回 |
| `tower huddle 角色1 角色2 … --topic "…"` | 最多六个角色进房讨论，两轮为限；纪要落在 `.tower/huddles/` |
| `tower kickoff "<brief>" --role 角色1 --role 角色2 [--discuss]` | 派活前对齐计划/分工/验收；`--discuss` 加一轮开会 |
| `tower supervise` | 到期未交的任务，总控进它的会话逐个催办 |
| `tower notify test` | 往解析出的通知目标推一条测试消息 |
| `tower batch role1 role2 --brief "…"` | 同一 brief 分发给多个角色 |
| `tower worker [--concurrency N] [--status]` | 异步队列 worker：指定池大小，或列出每个在跑的任务 |
| `tower dsh pool list` | 会话池：哪些空闲、哪些已被哪个角色占用 |
| `tower inbox [--all] [--read]` | 角色提交的全部回执（审计日志） |
| `tower attention` | **只**列出在等人的任务 |
| `tower board [--watch]` / `tower panel` | 同一画面：终端面板 / 本地网页 |
| `tower accept <task>` | 校验后接受（校验不过自动转打回；没有 qa 结论时拒绝，`--no-review` 可豁免） |
| `tower review <task>` | 对已交回执的任务跑一轮对抗审查 |
| `tower rework <task> --note "…"` | 带意见打回并重派 |
| `tower status [--json]` | 任务看板 |
| `tower swarm <add\|post\|status\|board\|model\|verify\|merge\|kill\|monitor\|demo>` | **蜂群协作模式**：共享消息板 `@唤醒`、随时招人分片、独立工位隔离、无损换模型、联动验证门合并 |
| `tower modes [recommend "<描述>"]` | **10 模式智能选型器**：列出十大模式矩阵或按任务描述确定性推荐最佳协作模式 |
| `tower plan <grill\|answer\|draft\|approve\|execute\|show\|list>` | **方案与追问门禁（`/plan` · `/grill-me`）**：追问边界、列步骤草案，未经 `approve` 严禁执行 |
| `tower goal <set\|check\|run\|stop\|status>` | **长期目标死磕闭环（`/goal`）**：强制绑定 `verify_commands`，自动修复重验直至达标 |
| `tower boost <start\|reproduce\|root-cause\|fix\|review\|status>` | **四步深度排障（`/boost`）**：复现 → 根因 → 修复 → 异体独立复查状态机 |
| `tower workflow <run\|status>` | **确定性流水线（`/run-workflow`）**：编排 Python `parallel()` / `pipeline()` / `phase()` 阶段门禁 |
| `tower teamwork <create\|submit\|signoff\|status>` | **阶段里程碑门禁（`/teamwork`）**：核验真实落盘产物并人工签字解锁下一阶段 |
| `tower schedule <add\|tick\|remove\|list>` | **非阻塞定时调度（`/schedule`）**：5 段 Cron 与一次性倒计时，`worker` 自动巡检触发 |
| `tower browser <audit\|dispatch\|status>` | **干净 URL 双端验货（`/browser`）**：剥离脏参数核查 HTTP/H1/裂图/JSON-LD 及 1440/390 双视口 |
| `tower learn <add\|search\|list\|hygiene>` | **经验固化与上下文卫生（`/learn` · `/compact-check`）**：沉淀 `.tower/skills/` 技能卡并巡检 150k 压力 |
| `tower show <task>` / `tower log` | 看单个任务 / 跟 ledger |
| `tower demo` | 离线全链路演示 |
| `tower doctor` | 检查配置、适配器、Key、会话 |

`--restate` 是用一次便宜的调用换掉一次昂贵的调用。角色只回 `## Restatement` / `## Assumptions` /
`## Done looks like` 三段，任务停在 `restating`、出现在 **needs you** 里、而且**不能**被 accept
（此时还没有回执）。`tower restate ok <task>` 把这段复述以 `## Confirmed understanding` 写进正式派活的
提示词，然后才派活。这个关口是失败关闭的：适配器报错或缺这段，任务进 `failed`，绝不会进 `restating`。

## 磁盘上有什么

```
my-project/
├── tower.toml              # 角色、适配器、验证命令
├── roles/
│   ├── backend/            # 这个角色唯一可写目录
│   │   ├── AGENT.md
│   │   └── T-0001-REPORT.md
│   ├── frontend/
│   └── qa/
└── .tower/
    ├── tasks/T-0001.json   # 任务物化视图
    ├── ledger.jsonl        # 追加式事件日志（事实来源）
    └── inbox.jsonl         # 回执 + 未读标记
```

## 和别的方案比

|  | 单 agent | agent 框架（图/DSL） | **agent-control-tower** |
|---|---|---|---|
| 谁来路由任务 | 那个 agent 自己脑子里 | 你写的图 | lead 显式地按任务路由 |
| 交付物 | 聊天文本 | 节点输出 | 文件 + 四段式报告 |
| "完成"的定义 | agent 说的 | 节点跑完了 | 控制塔验过了 |
| 审计轨迹 | 滚动聊天记录 | 框架日志 | 可以 `git diff` 的 `ledger.jsonl` |
| 上手成本 | 一个 prompt | 图 + 运行时 + 基建 | `pip install` + 一个 YAML |
| 能离线/进 CI | 不能 | 有时可以 | 能（`tower demo`） |

## 常见问题

**必须用 DSH 吗？** 不。DSH 是主适配器，因为模式来自那里；`cli`、`openai`、`mock` 用同一套契约。

**它会自己跑 agent 吗？** 不会。它渲染 prompt、调你的适配器、校验回来的东西。运行时还是你的。

**agent 之间能互相通信吗？** 不能。中心辐射是刻意的：只有 lead 路由，任务树才可审计，两个角色也不会悄悄改同一个文件。

**角色一直失败怎么办？** 每次 `rework` 都 `round + 1`；超过 `max_rounds` 控制塔会停下并提示升级人工，而不是继续循环。

**ledger 能提交进 git 吗？** 能，追加式 JSONL；提交它等于把审计轨迹放进 `git log`。只想要交付物就 `.tower/` 加进 `.gitignore`。

**它会往哪写？** 只在工作区内：交付物在 `roles/<role>/`，状态在 `.tower/`。

## 文档

| 文档 | 内容 |
|---|---|
| [反重力十大原生模式](docs/antigravity-modes.md) | 10 模式智能选型矩阵、`/plan`、`/goal`、`/boost`、`/run-workflow`、`/teamwork`、`/schedule`、`/browser`、`/learn` 全栈指南 |
| [蜂群协作模式](docs/swarm.md) | 共享消息板 `@唤醒`、动态招人分片、独立工位隔离、无损换模型与质检合并门 |
| [DSH 快速开始](docs/dsh-quickstart.md) | 主推配置的完整步骤 + 它能避免的 5 个失败模式 |
| [架构](docs/architecture.md) | 组件、状态机、为什么用文件而不是队列 |
| [适配器](docs/adapters.md) | mock / cli / dsh / openai，以及怎么加自己的 |
| [从 dsh-superagent 抄了什么](docs/superagent-ideas.md) | 吸收的 5 个设计 + 刻意没抄的 |
| [贡献指南](CONTRIBUTING.md) | 硬规则、PR 检查清单、适配器写法 |

## 许可

MIT —— 见 [LICENSE](LICENSE)。

## 说明

- 模式来自一个真实的 DeepSeek Harness 长期项目，之后抽象成不依赖 harness 也能跑的实现。
- `dsh-tower` 插件遵循 [DeepSeek Harness 文档](https://github.com/deepseek-ai/deepseek-harness) 的 bundle 约定：`dsh.bundle` + `cordis.patch.yml` + `ctx.tools.register`。
- README 里的终端截图是**真实命令输出**，由 [`docs/assets/build_assets.py`](docs/assets/build_assets.py) 生成，不是设计稿。

## Star 历史

[![Star History Chart](https://api.star-history.com/svg?repos=evolution301/agent-control-tower&type=Date)](https://star-history.com/#evolution301/agent-control-tower&Date)
