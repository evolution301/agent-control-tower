# 反重力十大原生协作模式全栈指南（Antigravity Native Modes Suite）

> **一句话看懂**：按任务规模精准选武器 —— 小改动单智能体直出不白耗额度，复杂工程按场景启用「先追问签字（`/plan`）、死磕达标（`/goal`）、分片蜂群（`/swarm`）、四步排障（`/boost`）、编排流水线（`/run-workflow`）、里程碑门禁（`/teamwork`）、非阻塞定时（`/schedule`）、双端真机验货（`/browser`）、经验固化与防卡顿（`/learn` & `/compact-check`）」，全部落盘在 `.tower/` 纯文本目录，CLI、DSH 会话与离线网页 `/modes` 三端同源打通。

---

## 1. 十大模式选型矩阵（Mode Matrix）

开工前不确定该用哪种模式？直接跑 `tower modes recommend "<任务描述>"` 或在 DSH 输入 `/tower-modes <任务描述>`，确定性分类器会给出推荐模式、理由与可复制命令：

| # | 模式 ID | DSH `/slash` 快捷命令 | DSH 工具名 | 适用场景 | 核心铁律与门禁 | CLI 入口 |
|---|---|---|---|---|---|---|
| 1 | `single` | 直连对话 | `tower_dispatch` | 小改动、单文件修复、紧耦合逻辑 | 单智能体直接做；开集群只会更慢、白耗额度 | `tower dispatch <role> "<brief>"` |
| 2 | `plan` | `/plan` · `/grill-me` | `tower_plan` | 复杂需求先对齐边界与分步方案 | 先追问边界、列步骤，未经 `approve` 签字严禁 `execute` | `tower plan <grill\|answer\|draft\|approve\|execute\|show\|list>` |
| 3 | `goal` | `/goal` | `tower_goal` | 长期目标自动死磕到完全达标（如通宵交付） | 强制绑定非空 `verify_commands`，不达标自动派单修复重验直至归零 | `tower goal <set\|check\|run\|stop\|status>` |
| 4 | `swarm` | `/swarm` | `tower_swarm` | 多个独立页面 / 模块并行改版或审查 | 共享消息板 `@唤醒` + `share` 独立工位互不踩文件 + `verify --land` 合并门 | `tower swarm <add\|post\|status\|board\|model\|verify\|merge\|kill\|monitor\|demo>` |
| 5 | `boost` | `/boost` | `tower_boost` | 单个棘手 Bug、深度排障、上线前严审 | 严格四步：`reproduce → root-cause → fix → review`，且复查人严禁等于修复人 | `tower boost <start\|reproduce\|root-cause\|fix\|review\|status>` |
| 6 | `workflow` | `/run-workflow` | `tower_workflow` | 固定多步批处理 / 扇出流水线 | Python 确定性编排 `step()` / `parallel()` / `pipeline()` / `phase()` 阶段门禁 | `tower workflow <run\|status>` |
| 7 | `teamwork` | `/teamwork` | `tower_teamwork` | 跨多天、有阶段里程碑的大型研发 | 阶段 1 激活、后续阶段 `locked`，核验真实落盘文件并人工 `signoff` 后才解锁下一阶段 | `tower teamwork <create\|submit\|signoff\|status>` |
| 8 | `schedule` | `/schedule` · `/automation` | `tower_schedule` | 定时巡检、早晚报、一次性倒计时 | 纯非阻塞 5 段 Cron 与倒计时（严禁 shell `sleep`），`worker` 循环自动 `tick` | `tower schedule <add\|tick\|remove\|list>` |
| 9 | `browser` | `/browser` | `tower_browser` | 网页交互操作、登录态页面、视觉验货 | 强制剥离追踪参数验干净 URL，核查 HTTP/H1/裂图/JSON-LD 重复及 `1440×900` + `390×844` 双视口 | `tower browser <audit\|dispatch\|status>` |
| 10 | `learn` | `/learn` · `/compact-check` | `tower_learn` · `tower_compact` | 长会话防卡顿 & 踩坑经验固化 | 逼近 ~150k token 主动提醒 `/compact`；踩坑复盘写入 `.tower/skills/` 自动注入后续任务 | `tower learn <add\|search\|list\|hygiene>` |

---

## 2. DSH 插件工具与 `/slash` 命令总览（29 个工具 + 16 个斜杠命令）

安装或更新 `packages/dsh-tower` 后，DeepSeek Harness 会话内共挂载 **29 个 `tower_*` 工具**（原有 19 个核心调度工具 + 新增 10 个原生模式工具）以及 **16 个聊天斜杠命令**（原有 2 个引导命令 `/tower-guide`、`/塔台引导` + 新增 14 个原生模式斜杠命令）：

- **新增 10 个 Agent 工具**：`tower_modes`、`tower_plan`、`tower_goal`、`tower_swarm`、`tower_boost`、`tower_workflow`、`tower_teamwork`、`tower_schedule`、`tower_browser`、`tower_learn`。
- **16 个聊天斜杠命令（2 个引导体检 + 14 个原生模式）**：
  - `/tower-guide` 或 `/塔台引导`：运行 `tower doctor` 渲染四绑定实时体检清单
  - `/tower-modes [描述]` 或 `/模式选型 [描述]`：无参查看 10 模式矩阵；带描述执行 `tower modes recommend <描述>`
  - `/plan [需求]` 或 `/grill-me [需求]`：带描述执行 `tower plan grill <需求>` 生成 4 道边界追问；无参执行 `tower plan list`（起草与审批可调用 `tower_plan` 工具或 `tower plan draft/approve`）
  - `/goal [目标]`：带目标描述执行 `tower goal set <目标>`；无参执行 `tower goal status`
  - `/swarm [@消息]`：输入以 `@` 开头（如 `@coder ...` 或 `@all ...`）时执行 `tower swarm post <@消息>` 唤醒工蜂；否则执行 `tower swarm status`
  - `/boost [缺陷描述]`：带描述执行 `tower boost start <缺陷描述>` 开启四步排障；无参执行 `tower boost status`
  - `/run-workflow [script.py]`：带脚本路径执行 `tower workflow run --script <script.py>`；无参执行 `tower workflow status`
  - `/teamwork`：执行 `tower teamwork status` 查看跨阶段里程碑进度与签字门禁
  - `/schedule` 或 `/automation`：执行 `tower schedule list` 查看非阻塞 Cron 周期任务与倒计时队列
  - `/browser [url]`：传入 `http://` 或 `https://` 网址时执行 `tower browser audit <url> --clean-url`；否则执行 `tower browser status`
  - `/learn [关键词]`：带关键词执行 `tower learn search <关键词>` 检索经验库；无参执行 `tower learn list`（写入新卡片使用 `tower_learn { action: "add", ... }` 或 `tower learn add`）
  - `/compact-check`：执行 `tower learn hygiene` 检查会话、消息板与返工轮次的 150k 上下文压力（不与宿主原生 `/compact` 冲突）

---

## 3. 各模式详细用法与可复制 CLI 示例

### 3.0 智能选型路由器（`tower modes`）

```bash
# 列出完整 10 大模式矩阵
tower modes

# 根据任务描述获取确定性模式推荐（支持 --json）
tower modes recommend "跨多天重做结账与库存同步，每阶段汇报签字再推进"
tower modes recommend "修一个单文件拼写错误"   # -> 推荐 single，明确警告切勿盲目开集群
```

### 3.1 `/plan` 与 `/grill-me`：先问透边界、签字后再执行

状态流转：`grilling -> answered -> draft -> approved -> executing -> executed`（未处于 `approved` 状态调用 `execute` 会直接硬拒绝）。

```bash
# 1. 发起需求边界追问（自动产出 4 个维度的澄清问题，落盘 .tower/plans/PL-0001.json）
tower plan grill "重构多币种账单结算与退款对账模块" --title "多币种结算重构"

# 2. 记录澄清回答
tower plan answer PL-0001 --answers-json '{"Q1":"沿用 decimal 分账模型","Q2":"严禁改动旧网关配置"}'

# 3. 写入编号分步草案
tower plan draft "重构多币种账单结算与退款对账模块" --plan-id PL-0001 \
  --steps "定义汇率快照数据结构" "实现结算与退款核心逻辑" "补齐边界与幂等单测"

# 4. 人工签字批准（记入 .tower/ledger.jsonl）
tower plan approve PL-0001 --note "边界清晰，准予执行"

# 5. 按分步方案派发给蜂群独立工位（share）或指定角色（dispatch）
tower plan execute PL-0001 --via swarm
```

### 3.2 `/goal`：绑定真实校验命令，不达标绝不停工

`set` 时若没有任何 `verify_commands`（命令行未传且 `tower.toml` 未配），直接抛错拒绝创建“口头空头目标”。

```bash
# 1. 设立可客观验证的目标
tower goal set "修复全部单元测试与类型检查报错" \
  --verify "python -m pytest -q" \
  --role backend \
  --max-iter 5

# 2. 单次实跑全部验证命令，全 0 退出码即自动标记 achieved
tower goal check GL-0001

# 3. 启动自动闭环：校验失败 -> 自动把报错摘要派给 backend 修复 -> 复验，直到 achieved 或耗尽轮次
tower goal run GL-0001

# 4. 查看进度或人工中止
tower goal status GL-0001
tower goal stop GL-0001 --reason "等待外部接口恢复"
```

### 3.3 `/swarm`：公开消息板 + 独立工位并行 + 验证合并门

```bash
# 按模块分片召唤独立 worktree 工蜂并行开发
tower swarm add coder --brief "补齐模块代码与单元测试" --tasks "auth" "billing" --workspace share

# 克隆已有工蜂记忆给只读 QA 审查员
tower swarm add qa --brief "审查 coder-1 改动" --fork coder-1 --workspace inherit

# 走控制塔验证门，全部通过才合并回主工作区
tower swarm verify coder-1 --land
```

→ 蜂群完整机制详见 **[docs/swarm.md](swarm.md)**。

### 3.4 `/boost`：四步深度排障与异体独立复查铁律

强制顺序：`created -> reproduced -> root_caused -> fixed -> verified`（跳步报错；复查人 `reviewer` 严禁与修复角色 `role` 相同；复查不通过打回 `rework`）。

```bash
# 1. 创建排障单
tower boost start "高并发下偶现队列任务重复认领" --role backend --reviewer qa

# 2. 第 1 步：实跑复现命令并留存真实输出证据
tower boost reproduce BS-0001 --cmd "python -m pytest tests/test_worker_race.py -q" --run

# 3. 第 2 步：登记根因假设与定位文件
tower boost root-cause BS-0001 --hypothesis "认领锁释放早于状态落盘" --files src/control_tower/worker.py

# 4. 第 3 步：提交修复并实跑回归校验（退出码必须为 0）
tower boost fix BS-0001 --cmd "python -m pytest tests/test_worker_race.py -q" --run --files src/control_tower/worker.py

# 5. 第 4 步：由独立角色 qa 复核（若传 --reviewer backend 会因违反异体复查铁律被直接拒绝）
tower boost review BS-0001 --verdict pass --reviewer qa --run --note "锁粒度与并发回归验证通过"
```

### 3.5 `/run-workflow`：Python 确定性编排流水线

支持在脚本中使用 `step()`、`parallel()`、`pipeline()`、`phase(..., gate_cmd="...")` 编排扇出与阶段关卡；任一阶段或 `gate_cmd` 失败立即阻断后续阶段并如实记录落盘。

```python
# release_check.py
WORKFLOW = pipeline(
    parallel(
        step("audit-api", brief="审查 API 边界与鉴权", via="swarm", workspace="inherit"),
        step("audit-ui", brief="审查前端暗色模式对比度", via="swarm", workspace="inherit"),
    ),
    phase(
        "verify-gate",
        step("summary", brief="汇总两路审查结果：{prev}", via="swarm"),
        gate_cmd="python -m pytest -q",
    ),
)
```

```bash
tower workflow run --script release_check.py --name "上线前双路联审"
tower workflow status WF-0001
```

### 3.6 `/teamwork`：跨多天阶段里程碑与签字门禁

```bash
# 1. 创建多阶段研发单（Phase 1 为 active，Phase 2..3 自动 locked）
tower teamwork create "B2B 独立站多语言与询盘改版" \
  --phases "阶段1：架构摸底与词库定稿" "阶段2：双端页面实现" "阶段3：性能与 SEO 验收"

# 2. 提交第 1 阶段成果（自动校验声明文件在工作区真实存在）
tower teamwork submit TW-0001 --phase 1 --summary "完成词库与路由设计文档" --files docs/i18n-plan.md

# 3. 人工签字放行（approve 自动解锁阶段 2；rework 打回阶段 1 并保持后续阶段锁定）
tower teamwork signoff TW-0001 --phase 1 --verdict approve --note "方案清晰，进入阶段 2"
```

### 3.7 `/schedule`：零阻塞 Cron 与倒计时调度

基于纯计算 5 段 Cron 解析器与到期时间戳存储（`.tower/schedules.json`），绝不调用 `sleep` 阻塞会话；`tower worker` 主循环自动按周期静默执行 `tick_schedules`。

```bash
# 每日 09:00 向塔台收件箱投递巡检提醒
tower schedule add morning-report --cron "0 9 * * *" --action inbox --prompt "检查昨日失败任务与逾期队列"

# 15 分钟后唤醒蜂群 @all 汇报进度
tower schedule add standup-ping --in 15m --action "swarm:@all" --prompt "请同步各自切片最新进展"

# 手动立即巡检触发所有到期任务
tower schedule tick
tower schedule list
```

### 3.8 `/browser`：无参数干净 URL 审计与双视口验货契约

```bash
# 模式 A：自动剥离 utm_*/fbclid/nocache 等脏参数，检查 HTTP 状态码、title、H1、裂图、JSON-LD 重复，
# 并在本机有 Edge/Chrome 时自动抓取 1440×900（桌面）与 390×844（手机）双端截图
tower browser audit "https://example.com/pricing?utm_source=ads&nocache=1" --clean-url

# 模式 B：生成包含双视口、零横向溢出、菜单/弹窗/表单真点及按钮 :hover/:focus/:active 锁死要求的验货契约并派单
tower browser dispatch "https://example.com/pricing" --role qa --brief "核验价格切换开关与移动端抽屉菜单"
```

### 3.9 `/learn` 与 `/compact-check`：经验技能沉淀与 150k 上下文卫生

```bash
# 1. 将排障经验写成结构化技能卡（未指定 --role 时落盘 .tower/skills/；指定合法 --role 时写入 roles/<role>/skills/ 并同步总库索引与 .history/<role>/ 历史备份）
tower learn add "Panel 同源回环写保护规范" \
  --problem "浏览器跨站页面可向本地 127.0.0.1 端口伪造 POST 请求" \
  --cause "未校验 Host 回环地址、Origin 端口与 Sec-Fetch-Site" \
  --fix "所有 POST 路由统一先过 _post_refusal() 与 _post_target()，先读空 body 再回 403 防 Windows 重置连接" \
  --role backend

# 2. 检索已沉淀经验
tower learn search "回环写保护"

# 3. 检查 150k 上下文窗口健康度（估算消息板、工蜂历史、会话线程与返工轮次压力）
tower learn hygiene --threshold 50
```

---

## 4. 离线实时网页控制台：`/modes`

运行 `tower panel` 后，打开 `http://127.0.0.1:8787/modes`（支持 `?lang=zh|en` 双语与明暗主题同步）：

- **顶部 4 格 KPI 指标条**：一眼总览活跃方案/目标、排障/里程碑、生效定时任务、已沉淀技能卡与实时上下文压力百分比。
- **交互式模式智能选型器**：输入任务描述（或点预设场景胶囊）实时调用 `/api/modes/action` 高亮匹配模式，提供**一键复制 CLI 命令**与 **DSH `/slash` 指令**，并可直接跳入对应模式工作台。
- **8 栏无障碍工作台**：在线发起 `/grill-me` 追问与 `Approve` 签字、创建 `/goal` 并实跑 `Check`、开启 `/boost` 四步排障、推进 `/teamwork` 阶段签字放行、管理 `/schedule` 定时队列与一键 `Tick`、执行 `/browser` 干净 URL 审计、查看 150k 上下文卫生建议并写入 `/learn` 经验卡。
- **同源回环写保护**：`/api/modes/action` 完整复用控制塔 Loopback `Host` + 同源 `Origin` + `Sec-Fetch-Site` + 项目写权限门禁，跨站伪造请求一律返回 `403` 且零落盘改动。

---

## 5. `.tower/` 磁盘落盘全景

```text
.tower/
├── plans/PL-0001.json          # /plan 与 /grill-me 追问、分步草案与签字状态
├── goals/GL-0001.json          # /goal 验证命令、迭代预算与历次实跑输出
├── swarm/                      # /swarm 状态、共享消息板 board.jsonl 与独立工位
├── boosts/BS-0001.json         # /boost 四步排障证据链与异体复查记录
├── workflows/WF-0001.json      # /run-workflow 扇出/管道/阶段门禁运行回执
├── teamwork/TW-0001.json       # /teamwork 多阶段解锁状态与签字记录
├── schedules.json              # /schedule 非阻塞 Cron 与倒计时调度表
├── browser/BR-0001/            # /browser 干净 URL 审计报告与 1440×900 / 390×844 截图
├── skills/                     # /learn 跨角色共享经验技能库（含 .history/ 历史版本）
└── ledger.jsonl                # 全模式统一追加式审计账本
```
