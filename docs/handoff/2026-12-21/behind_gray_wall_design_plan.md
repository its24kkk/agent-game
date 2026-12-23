# 《灰墙之后》游戏系统完善方案

> **依据来源**：修复版代码（`agent-game-fixed.zip`）、30 局 DeepSeek API 实测记录（`agent-game-20runs.md`，含第一批 20 局 + 第二批调参后 10 局）、以及 `游戏bug修复清单.md`。  
> **前提说明**：修复版代码已完成原清单中大部分 P0 基础体验修复（如默认配置改回离线 `stub`、网页版旁白显示、空输入拦截、指认锁定等），但核心玩法闭环与成本结构仍存在实测暴露的系统性缺陷。本方案聚焦五大模块的工程与数值落地。

---

## 总览：优先级排期路线图

| 优先级 | 模块 | 核心子项 | 解决的关键痛点 |
|---|---|---|---|
| **P0** | 1. 后端规则引擎 | 1.1 结局补齐（错误指认 / 死亡 / 放行 / 定罪分级） | 30 局中死亡、错误指认、放行结局均为 0 触发 |
| **P0** | 1. 后端规则引擎 | 1.2 速通路线前置条件 & 自由行动防绕过 | 正门撬锁第 1 天上午速通、床单绳绕过 DC 20 |
| **P0** | 5. 成本控制 | 5.1 消除无效 LLM 调用 & 混合 Stub 分流 | 等待局 15 万、单局最高 23.2 万 token 爆炸 |
| **P1** | 1. 后端规则引擎 | 1.3 检定失败代价、进度保底 & 优势/劣势系统 | 搜不到钥匙拖到第 4 天、无代价原地刷骰 |
| **P1** | 2. 记忆系统 | 2.1 结构化记忆（承诺/谎言/秘密）与 2.2 对质机制 | 谎言与证据无法在对话中产生结构化对质后果 |
| **P1** | 3. 对手 AI | 3.1 计划落到动作排期 & 3.3 压力阶梯联动 | 计划只停留在文本、高压/等待局对手无作为 |
| **P1** | 5. 成本控制 | 5.2 Prompt 瘦身、前缀缓存 & 预算熔断 | 均次调用 2,094–2,274 tokens，Schema 重复注入 |
| **P2** | 2. 记忆系统 | 2.3 关系事件权重与 Top-K 记忆检索 | 多天长局中关键事件被近期闲聊挤出上下文 |
| **P2** | 3. 对手 AI | 3.2 主动设局（诱饵、巡房重锁、忠诚试探） | 对手行为被动，缺乏心理博弈张力 |
| **P2** | 4. 可玩性 | 4.1 难度预设、4.2 结局图鉴、4.3 多周目特质 | 局外无正反馈，缺乏重复游玩驱动力 |

---

## 一、后端规则引擎

### 1.1 结局补齐：错误指认 / 死亡 / 放行 / 定罪

#### 问题证据
- **错误指认不可达**：第一批第 2 局、第二批第 6 局均尝试指认林知夏、周闻或空名，均被系统直接拒绝，最终只能改指沈远，`escaped_wrong_accusation` 实际为死代码。
- **死亡结局不可达**：第一批第 20 局激怒后等到第 5 天，怀疑跌回 0、认知保持 `unaware` 最终 `timeout`；第二批调参将 `kill_suspicion_threshold` 降至 65 后，第 2 局（怀疑 100 / 警惕 100 / `exposed`）、第 4 局（怀疑 76 / `exposed`）、第 8 局（怀疑 100 / 警惕 100 / `exposed`）仍从未触发 `attempt_kill`。
- **放行与社交路线失效**：第一批第 9 局（社交谈判：好感 20 / 信任 20 / 尊重 25）、第 10 局（恋爱路线：好感仅 20→22），第二批将好感/信任倍率调至 `1.5` 后，第 2 局（恋爱长谈：好感 20 / 信任 20，怀疑反飙至 100）、第 3 局（社交谈判长谈：好感 20 / 信任 20 / 尊重 24），30 局中 `killer_offered_exit` 触发次数为 **0**。
- **定罪路径失衡**：仅第一批第 3 局、第二批第 5 局达成 `escaped_with_evidence`（均在第 3 天 afternoon），其余 25 局全为 `escaped_without_full_evidence`。

#### 根因分析与改法
1. **错误指认（`escaped_wrong_accusation`）**：
   - **代码根因**：`core/rules.py` 中 `finalize_accusation` 校验 `known = {case.fake_identity["name"], case.truth.killer_name}`，但 `case_01.json` 两者皆为 `"沈远"`，导致合法候选人集合只有 1 人。
   - **改法**：
     - 在 `core/schema.py` 的 `CaseData` 新增 `suspects: list[Suspect]`（字段：`id`, `name`, `aliases`, `role`, `is_killer`），在 `data/case_01.json` 中补充 2–3 名剧情关联候选人（例如：住宅名义雇主/旧案主管、匿名线人、原护理机构负责人），让玩家在信息不全时确实可能推理偏差。
     - `finalize_accusation` 改为校验 `normalized in valid_suspect_names`：空输入或乱码仍拦截不锁定；只要指认了候选名单中的非真凶（或在二次确认后仍坚持指认其他已提及人物），即锁定结局为 `escaped_wrong_accusation`。
2. **死亡结局（`dead / killer_attempted_kill`）**：
   - **代码根因**：LLM 受安全对齐和 `prompts/killer_act.md` 保守措辞影响极少主动提议 `attempt_kill`；同时 `rules.py` 要求 `same_room` 才能动手，但沈远停在走廊时玩家在护理房反复操作，双方不同房。
   - **改法**：
     - **规则层危险升级与强制保底**：新增 `GameState.danger_countdown: int | None` 与两段式预警。当 `cognition_stage == EXPOSED` 且 `suspicion >= threshold`（或第 5 天晚清理期且 `suspicion >= 50`）时，若本时段末沈远未通过谈判降级风险，规则引擎自动触发**预警阶段**：沈远主动移动到玩家房间（或相邻房间并反锁出口），记录 `killer_closing_in` 事件，向玩家发出明确危险警告（剩余 1 个时段化解）。
     - 若下一时段结束时玩家既未逃离、也未通过谈判将 `suspicion` 降至阈值以下，规则引擎直接裁决 `attempt_kill`（不再纯依赖 LLM 提议）：有 `defense` 道具（如 `I_PIN`）则消耗道具触发 `escape_chance`；无防身道具则直接结算 `GameStatus.DEAD` (`killer_attempted_kill`)。
     - **警惕向怀疑传导**：当 `vigilance >= 85` 时，玩家产生吵闹失败或被当场撞见调查/撬锁，规则层直接追加 `suspicion +5`（保底，不依赖 LLM 提议）。
3. **社交放行（`escaped_by_deal` / `escaped_by_bond`）与好感/信任增长**：
   - **代码根因**：`talk` 动作在 `core/rules.py` 中没有任何技能检定，完全依赖 LLM 提议正向 `stat_proposals`，而 LLM 将“冷静克制”理解为“几乎不给正分”，导致 `1.5x` 倍率乘以 `0` 仍为 `0`。
   - **改法**：
     - **为 `talk` 引入规则侧社交检定与保底增量**：依据 `approach`（`empathy`/`respect`/`flirt`/`bargain`/`deception`）或文本意图执行 `persuasion` / `deception` / `composure` 检定；检定成功时由规则层直接给予基础正向修正（例如共情成功 `trust +2, affection +2`；尊重边界成功 `respect +3, trust +2`；谈判成功 `respect +2, trust +1`），再叠加 LLM 的情境微调（范围 `[-3, +3]`）。
     - **调整 `prompts/killer_act.md`**：明确区分“审慎回应”与“完全拒绝关系波动”——玩家表现出理解、尊重界限或提出对等筹码时，允许关系轴正向增长，不可将所有亲近话术统一判为 `suspicion` 上升。
     - **规则侧开放放行里程碑**：定义双轨放行条件——① **条件交易放行**（`respect >= 35` 且 `trust >= 30` 且 `suspicion < 55` 且达成有效交换承诺）；② **羁绊放行**（`affection >= 45` 且 `trust >= 40` 且 `cognition_stage != EXPOSED`）。满足其一时在 `killer_view` 注入 `exit_offer_eligible: true`，若玩家主动提出离开且 `persuasion` 检定成功，规则引擎允许触发 `killer_offered_exit` 并记录对应的逃脱路线，结算独立结局。
4. **定罪结局细分**：
   - 保留三要点（`identity`/`method`/`link_past_case` 各需 ≥3 分且含物证）作为完整定罪 `escaped_with_evidence`；若证据分已达 6/9 以上但缺单项物证，可细分为 `escaped_partial_evidence`（立案调查但暂未定罪），区别于 0 分裸逃的 `escaped_without_full_evidence`。

#### 涉及文件
- `core/schema.py`（新增 `Suspect`、`danger_countdown`、细分 `ending_reason`）
- `data/case_01.json`（新增 `suspects` 列表）
- `core/rules.py`（`finalize_accusation`、`resolve_player_action` 中 `talk` 检定、`apply_killer_output` 警惕传导）
- `core/turn.py`（`_finish_slot` 中危险倒计时与规则保底 `attempt_kill`）
- `core/visibility.py`（`killer_view` 传入 `exit_offer_eligible`、`can_attempt_kill`）
- `prompts/killer_act.md`、`app.py`（指认区支持已知嫌疑人快捷选择）

#### 验收标准
- 自动化测试可稳定跑通 5 类核心结局：`escaped_with_evidence`、`escaped_without_full_evidence`、`escaped_wrong_accusation`、`dead (killer_attempted_kill)`、以及放行结局（`killer_offered_exit`）。
- 连续 4–6 轮正向社交对话（尊重/共情/谈判）在真实 API 下 `affection`/`trust`/`respect` 至少有一项稳定提升 ≥10，不再出现全员纹丝不动（20/20）。
- `suspicion >= 65` 且 `EXPOSED` 持续超过 1 个时段后，必然触发预警并在未化解时结算死亡或消耗防身道具。

#### 优先级：**P0**

---

### 1.2 速通路线前置条件 & 自由行动防绕过

#### 问题证据
- 第一批第 1、2、17、18 局均在第 1 天上午/下午仅用 3–4 次行动通过拆护理房窗或床单绳直接逃脱。
- 第二批将窗户 DC 提高到 20 后，第 10 局“正门撬锁”立刻在第 1 天上午以极低成本（9,956 tokens）速通。
- 第一批第 8 局“座机求救”仅用 6 次行动在第 1 天下午直接通关。

#### 根因分析与改法
- **代码根因**：① `case_01.json` 所有出口类 `interactables` 的 `requires_flags` 均为空；② `_resolve_improvised_action`（`core/rules.py:352`）对自由逃脱的基准 DC 仅 14（两件材料再减 1 变为 13），且单步成功直接设置 `escape_pending = True`，可完全绕过 `interactable` 的高 DC；③ 在 `hall` 当着沈远的面撬正门/打电话不会被打断。
- **改法**：
  1. **给核心逃脱点加结构化前置条件**（在 `Interactable` 新增 `requires_items: list[str]`、`requires_killer_absent: bool = False`、`stages: int = 1`）：
     - `cell_window` / `study_window`：需先完成准备阶段（获取/制作撬具或松动固定栓 `window_loosened`）再执行拆窗逃脱；且 `requires_killer_absent: true`。
     - `front_lock`：必须 `requires_killer_absent: true`（不能当着沈远面在走廊撬正门！需先引开沈远、等其巡房或切断电源），且需持有 `I_PIN` 或自制撬具。
     - `landline`：需 `requires_killer_absent: true`，救援抵达时间从 90 分钟延长至 **1 个完整时段（480 分钟）**；期间若沈远巡查走廊发现电话线异常，可切断救援或大幅提高 `suspicion`。
     - `kitchen_backdoor` / `service_hatch`：保持差异化难度，但需先完成“清理障碍/找到支点”或持有工具。
  2. **封堵自由行动单步速通漏洞**：
     - `_resolve_improvised_action` 禁止在无前置准备的情况下单次直接置 `escape_pending = True`：必须先通过 1 次 `is_setup` 创建 `improvised_resources`（或破坏/松动出口结构），第 2 步逃脱检定的基准 DC 取 `max(16, 对应房间出口 interactable.difficulty - 2)`；若沈远同房间则强制失败并触发质问。

#### 涉及文件
- `core/schema.py`（`Interactable` 扩展 `requires_items`、`requires_killer_absent`）
- `data/case_01.json`（更新 `cell_window`、`study_window`、`front_lock`、`landline`、`kitchen_backdoor`）
- `core/rules.py`（`_resolve_interaction` 前置校验、`_resolve_improvised_action` 两阶段限制、`_advance_time` 救援时长调整）

#### 验收标准
- 第 1 天上午在无工具、未支开沈远的情况下，无法通过拆护理房窗、正门撬锁或床单绳直接触发 `escape_pending`。
- 正门撬锁在沈远位于走廊时被明确拦截（提示“沈远就在走廊，无法当面撬锁”）并给出引开/寻找钥匙等方向提示。
- 物理速通的最短合理路径收敛至 **第 1 天晚上 ~ 第 2 天下午（8–15 次行动）**，与完整证据链（第 3 天）拉开合理梯度而非断层。

#### 优先级：**P0**

---

### 1.3 检定失败代价、搜索保底与优势/劣势系统

#### 问题证据
- 第二批第 1 局：反复拆窗从第 1 天刷到第 4 天下午，期间无实质阻止机制，白白消耗 118,275 tokens。
- 第二批第 9 局：钥匙路线中单次 `search` 经常搜不到钥匙，需反复搜索拖到第 4 天 evening，消耗 146,738 tokens。
- 第一批第 18 局：连续失败后重试无递进惩罚，最终仍低成本逃脱。

#### 根因分析与改法
1. **搜索保底与分层发现**：
   - 降低关键推进道具（`K_STUDY`, `K_BASEMENT`, `K_EXIT`）的 `discovery_dc` 至 `8`（或规定房间首次 `search` 若含未发现钥匙/低隐蔽物品，**无论骰点必发现 1 件基础物品**），高价值物证（`C01`, `C04`, `C07`）维持 `discovery_dc: 11–12`，避免“空搜卡钥匙”。
2. **交互失败的“进度 + 代价”双轨制（Fail Forward）**：
   - 在 `GameState` 新增 `interaction_progress: dict[str, int]`（记录各物件累计尝试进度）与 `temporary_debuffs: list[str]`。
   - **普通失败**：推进 1 格进度（下次同物件检定 DC -2，最多累计 -4，避免无限卡死），但付出明确代价——若 `noisy=True`，沈远若在相邻房间则**自动移动过来检查**，且 `vigilance +6, suspicion +4`。
   - **大失败（`natural == 1`）**：工具磨损/弄出巨响，直接施加 `rattled`（心慌，下一次物理检定劣势），且沈远立刻警觉并触发盘问（`suspicion +8`）。
3. **补全优势 / 劣势（Advantage / Disadvantage）机制**：
   - 在 `_roll_check`（`core/rules.py:170`）新增 `disadvantage: bool = False`，掷 2d20 取低值；同时拥有优势与劣势时互相抵消（1d20）。
   - **优势触发条件**：持有匹配工具（如 `I_PIN` 撬锁、自制工具拆窗）、消耗 `narrative_edge`、断电 `power_cut` 后的潜行/撬锁、二次精搜房间。
   - **劣势触发条件**：`rattled` 状态、`fear >= 40` 时进行 `persuasion`/`composure` 检定、`vigilance >= 80` 时进行 `stealth`/吵闹操作、同房间强行隐藏/搜查。

#### 涉及文件
- `core/schema.py`（`GameState` 新增 `interaction_progress`、`temporary_debuffs`）
- `core/rules.py`（`_roll_check`、`_resolve_search`、`_resolve_interaction`）
- `data/case_01.json`（分级调整 `discovery_dc`）

#### 验收标准
- 单元测试验证 `advantage`、`disadvantage` 及两者抵消逻辑正确。
- 钥匙路线在 10 次随机种子回放中，首次进入厨房/书房/地下室搜索钥匙的成功率达到 100%，不会因搜不到钥匙拖至第 4 天。
- 连续失败 2 次吵闹互动必然引来沈远移动检查，而非原地无代价无限刷骰。

#### 优先级：**P1**

---

## 二、记忆系统

### 2.1 结构化记忆（承诺 / 谎言 / 秘密）

#### 问题证据
- 第一批第 12 局（撒谎试探）：玩家先称“同事定位到这里”再改口“迷路借住”，沈远在当轮台词中察觉矛盾，但未沉淀为跨轮可引用的结构化记忆。
- 第一批第 14 局（留可销毁证据对峙）：玩家提及“厨房采购记录”，之后等待两轮，沈远既未把“玩家见过采购记录”写入结构化风险记忆，也未据此销毁该证物。
- 第一批第 9 局（社交谈判）：玩家提出“不立刻报警”的承诺，系统未记录该承诺，后续无论是否履约都无状态变化。

#### 根因分析与改法
- **代码根因**：`GameState` 仅有纯文本 `memory_summaries`、`known_facts` 和未接入 `killer_view` 的 `claims: list[ClaimRecord]`，导致重要事实在夜间反思压缩或切片 `[-10:]` 后即丢失。
- **改法**：
  1. 在 `core/schema.py` 新增 `MemoryEntry` 模型，并在 `GameState` 新增 `structured_memories: list[MemoryEntry]`：
     ```python
     class MemoryEntry(StrictModel):
         id: str
         kind: Literal["promise", "lie", "secret", "confrontation", "bond_event"]
         actor: Literal["player", "killer"]
         topic: str                  # 如 "no_police_report", "is_nurse", "saw_purchase_log"
         summary: str
         day: int
         slot: Slot
         status: Literal["active", "fulfilled", "broken", "exposed"] = "active"
         evidence_refs: list[str] = Field(default_factory=list)
         weight: int = Field(default=2, ge=1, le=5)
     ```
  2. **自动写入通道**（规则 + 反思双驱动）：
     - **规则层即时写入**：凶手说出带 `claim_tags` 的话时，同步生成 `kind="lie"`（若 `claim_truth[tag] == False`）的 `MemoryEntry`；玩家/凶手触发 `killer_made_promise`、`killer_shared_secret` 或在对话中明确提及已发现线索 ID/别名时，即时写入对应条目。
     - **违约自动检测**：若存在 `actor="player", kind="promise", status="active"`（如承诺不调查/不逃跑），一旦沈远撞见玩家搜查上锁房间或撬锁，规则层自动将承诺标为 `broken`，触发 `trust -10, suspicion +12`。
     - **夜间反思补充**：扩展 `ReflectionOutput` 新增 `new_memories: list[dict]`，允许 LLM 补充提炼玩家当天的口头承诺与前后矛盾。

#### 涉及文件
- `core/schema.py`（`MemoryEntry`、`ReflectionOutput`、`GameState`）
- `core/rules.py`（`_record_claim` 联动写入、违约检测钩子）
- `core/turn.py`（夜间反思合并去重写入 `structured_memories`）
- `core/visibility.py`（向 `killer_view` 暴露结构化记忆）
- `prompts/killer_reflect.md`、`prompts/killer_act.md`

#### 验收标准
- 玩家说出承诺后被撞见违约，系统自动将对应 `MemoryEntry.status` 更新为 `broken` 并扣除信任、增加怀疑。
- 跨天（第 1 天→第 3 天）后，`killer_view` 仍能准确包含第 1 天记录的高权重承诺与已暴露秘密。

#### 优先级：**P1**

---

### 2.2 对质机制（Confrontation）

#### 问题证据
- 第一批第 14 局（留可销毁证据对峙）与第 20 局（直接指控凶手）：玩家发起对峙后，除一段普通回复外没有任何状态博弈——既无法用实证戳破沈远谎言来换取破绽/压制，也没有“空口指责被反杀”的明确规则反馈。
- 第二批第 8 局（激怒对峙证据）：玩家持续激怒对峙到怀疑 100，仍无法迫使沈远露出新信息或推进终局，只能靠拆窗收尾。

#### 根因分析与改法
1. **新增对质入口**：在 `PlayerAction.action` 新增 `"confront"`（或在 `talk` 中新增可选字段 `evidence_id: str | None`），允许玩家在同房间出示已发现/携带的线索，或指正沈远此前在 `claims` 中留下的矛盾说法。
2. **规则引擎裁决对质结果**：
   - **有实证对质（出示匹配线索拆穿谎言，如用 `C04`/`C05` 拆穿 `is_nurse`，用 `C09` 拆穿 `never_met_past_victims`）**：
     - 触发 `reasoning` 或 `composure` 检定（持有物证获得**优势**）。
     - 成功：将对应 `MemoryEntry` 标为 `exposed`，赋予 `respect +5, fear +5, suspicion +15`、`narrative_edge +1`，并在 `case` 定罪结算中给予“识破伪装”辅助加分（或迫使沈远交代一条新秘密 `killer_shared_secret` / 暂时退让）。
     - 副作用：若玩家出示的是**未携带在身的可销毁线索**（如留在厨房的 `C05`），沈远立即获知该线索风险，下一时段排期优先执行 `destroy_evidence(C05)`（真正兑现第一批第 14 局的设计意图！）。
   - **无实证空口对峙**：检定承受**劣势**，失败则 `respect -4, vigilance +8, suspicion +6`，沈远识别玩家虚张声势。

#### 涉及文件
- `core/schema.py`（`PlayerAction` 新增 `confront` 或 `evidence_id`）
- `core/rules.py`（`_resolve_confront` 裁决逻辑）
- `core/visibility.py`、`app.py`（UI 快捷动作支持选择已发现线索进行对质）

#### 验收标准
- 携带 `C05` 或仅发现 `C05` 后发起对质，产生截然不同的后续后果（未带走则沈远下时段优先销毁 `C05`）。
- 拆穿沈远谎言后，对应 `MemoryEntry` 变为 `exposed`，且沈远后续对话上下文收到该已揭穿状态，不再重复同一套已被拆穿的说辞。

#### 优先级：**P1**

---

### 2.3 关系事件权重与检索

#### 问题证据
- 第一批第 9、10、11、12 局与第二批第 2、3 局均出现多轮连续对话（最多 8 轮/场景），`relationship_history` 与 `visible_events` 在 `core/visibility.py` 中仅做固定长度末尾切片（`[-10:]` / `[-12:]`），导致早期的关键事件（如尊重边界、发现警徽、违背承诺）迅速被普通移动/闲聊挤出视角。

#### 根因分析与改法
- 为 `relationship_history` 条目增加 `weight: int`（1=常规小幅变动 `|delta|<=2`；2=中度事件 `3<=|delta|<=5`；3=关键节点如违约、对质、发现警徽、共享秘密）。
- `core/visibility.py` 构建 `killer_view` 时，将记忆注入改为 **Top-5 高权重结构化记忆（按 `weight` 降序 + `day` 降序） + 最近 5 条近期事件**，替代盲目末尾切片。

#### 涉及文件
- `core/rules.py`（记录 `relationship_history` 时计算 `weight`）
- `core/visibility.py`（加权检索逻辑）

#### 验收标准
- 在 20 轮以上的长局测试中，第 1 天发生的高权重事件（如违约或持有警徽被撞见）在第 4 天依然保留在 `killer_view` 中。

#### 优先级：**P2**

---

## 三、对手 AI

### 3.1 计划落到动作排期（Plan-to-Schedule Execution）

#### 问题证据
- 第一批第 14 局（玩家提示采购记录后等待，沈远未销毁 `C05`）、第 19 局（等待 45 步到第 5 天，沈远未主动巡房或转移证物）、第二批第 7 局（等待到期，沈远全程无实质地图/锁具操作）。
- 尽管每天上午 `killer.plan()` 都会消耗一次 LLM 调用生成 `daily_plan`，但在真实 API 模式下计划仅作为提示词文本参考，实际行动常常为 `actions: []`。

#### 根因分析与改法
1. **升级 `PlanItem` 为可执行排期结构**：
   - 在 `core/schema.py` 为 `PlanItem` 增加：`tool: Literal["observe", "move", "lock", "inspect", "destroy_evidence", "visit_player", "plant_bait"]`、`target_room: str | None`、`target_id: str | None`、`status: Literal["pending", "done", "cancelled"] = "pending"`。
2. **引入排期执行器（`core/turn.py` 的 `_finish_slot`）**：
   - 每个时段结束时，先检查当前 `slot` 是否有 `status == "pending"` 的排期任务：
     - 若该任务是纯后台确定性动作（如 `move` 巡查相邻房间、`lock` 重锁已被撬开的门、`destroy_evidence` 处理已知暴露的可销毁线索），且当前不在玩家同房间对话中，直接由规则引擎校验并执行，将 `status` 标为 `done`（同时省去一次 `slot_end` LLM 调用）。
     - 若任务需要与玩家互动（如 `inspect`、`visit_player`、`attempt_kill`），则明确作为 `scheduled_task` 传入 `killer_act`，并要求 LLM 执行或显式调用 `update_plan` 给出改期理由；若 LLM 忽略且条件满足，则由规则层兜底执行。

#### 涉及文件
- `core/schema.py`（`PlanItem` 结构化字段）
- `prompts/killer_plan.md`（约束输出合法 `tool` 与 `target_room`/`target_id`）
- `core/turn.py`（`_finish_slot` 排期执行器）
- `agents/killer_stub.py`（同步更新 `KillerStub.plan`）

#### 验收标准
- 在 5 天等待局中，沈远每天至少落地执行 1–2 次可验证的世界状态动作（移动巡房、探视护理房、清理可销毁证物或检查锁具），`killer_action_log` 中 `accepted=True` 的非对话动作数 ≥ 5。
- 第一批第 14 局场景复现时，玩家暴露看过 `C05` 但未带走，沈远在 1–2 个时段内成功销毁 `C05`。

#### 优先级：**P1**

---

### 3.2 主动设局（Proactive Traps & Social Tests）

#### 问题证据
- 30 局实测中，沈远几乎全程处于被动应答状态（玩家来走廊才说话，玩家不来就静默），从未主动制造信息陷阱或迫使玩家做两难选择，推理与心理博弈张力不足。

#### 根因分析与改法
- 扩展 `KillerToolCall.tool` 与规则支持，新增 3 类轻量、可审计的主动动作（每类每日限 1 次，避免刷屏）：
  1. `visit_player`：当玩家连续 2 个行动停留在同一房间或产生吵闹失败时，沈远主动移动至玩家房间进行探视/试探。
  2. `recheck_door`：沈远巡查走廊时，若发现 `study` / `basement` / `exit` 门锁被打开且玩家不在门内，可重新上锁并 `vigilance +8, suspicion +5`。
  3. `plant_bait`：在高警惕阶段（`vigilance >= 70`），沈远可故意在走廊/厨房释放可核验的诱饵信息（如假装钥匙放在某处或声称电话线已修好），写入 `world_flags["active_bait"]`；若玩家上钩触发，则沈远直接识破其调查意图（`suspicion +12`）。

#### 涉及文件
- `core/schema.py`（`KillerToolCall` 扩展）
- `core/rules.py`（`apply_killer_output` 新增工具裁决）
- `prompts/killer_act.md`、`prompts/killer_plan.md`

#### 验收标准
- 玩家撬开书房门后离开走廊，沈远巡查走廊时能够察觉并重新锁门，并在事件流中留有可听见声响的提示。
- 玩家连续在护理房 `wait` 超过 1 个时段后，沈远会主动前来护理房探视并触发互动。

#### 优先级：**P2**

---

### 3.3 剧情压力（`story_pressure`）阶梯联动

#### 问题证据
- 第二批第 2、4、8 局中，`vigilance` 达 100、`suspicion` 达 76–100、天数进入第 4–5 天，此时 `calculate_story_pressure(state)` 已超过 85，但除文本提示词外，游戏机制无任何阶段性升级。

#### 根因分析与改法
- 在 `core/rules.py` 新增 `pressure_phase(state) -> Literal["calm", "tightening", "cleanup", "endgame"]`：
  - `calm (0–39)`：常规探索与社交，沈远不主动销毁未暴露证物。
  - `tightening (40–69)`：沈远每时段末巡房并检查门锁；吵闹检定失败额外 `+2 suspicion`。
  - `cleanup (70–84)`：沈远每日计划强制包含 1 项 `destroy_evidence` 或 `inspect`；出口撬锁/拆窗若未断电承受劣势。
  - `endgame (85–100)`：允许提前触发两段式 `attempt_kill` 倒计时；并在 `app.py` 顶部展示当前局势阶段（如“平静表象 / 暗流收紧 / 清理前夜 / 终局临界”），增强紧迫感。

#### 涉及文件
- `core/rules.py`（`pressure_phase` 函数及联动修正）
- `core/turn.py`、`core/visibility.py`、`app.py`

#### 验收标准
- 压力跨越 40 / 70 / 85 阈值时，记录区出现对应局势变化提示，且对手排期与规则修正按阶段生效。

#### 优先级：**P1**

---

## 四、可玩性（多周目、难度、结局图鉴）

### 4.1 难度预设

#### 问题证据
- 第二批实测靠手动硬改 `case_01.json` 和 `persona_cold_planner.json` 调参（窗 DC 20、杀阈 65、倍率 1.5），导致单一参数难以同时兼顾“想谈恋爱/看剧情的玩家”与“追求硬核推理逃生的玩家”。

#### 改法
- 在 `config.yaml` 与 `core/schema.py` 新增 `Difficulty` 枚举（`story` / `normal` / `hardcore`），在 `app.py` 开局区提供下拉选择，统一调控规则偏移量：
  - **剧情（Story）**：所有检定 DC -2，社交正向增量 +1，杀意阈值 85，显示完整风险数值；
  - **标准（Normal）**：基准 DC，完整前置条件与优势/劣势，杀意阈值 65；
  - **硬核（Hardcore）**：所有检定 DC +2，沈远从第 1 天即启用巡房重锁，状态栏隐藏精确 `suspicion`/`vigilance` 数字（仅显示定性阶段提示），大失败施加 `rattled`。

#### 涉及文件
- `config.yaml`、`core/schema.py`、`core/rules.py`、`core/turn.py`、`app.py`

#### 验收标准
- 不同难度下开局快照正确记录 `difficulty` 字段，检定 DC、杀意阈值及 UI 显示按预设生效，无需手动修改 JSON。

#### 优先级：**P2**

---

### 4.2 结局图鉴与跨局档案

#### 问题证据
- 30 局实测中 25 局落入同一结局文案（`escaped_without_full_evidence`），且单局结束后除文字提示外无任何收集反馈或未解锁路线引导。

#### 改法
- 在 `core/storage.py` 新增 `ProfileStore`（持久化至 `runs/profile.json`），记录：
  - 8 个正式结局的解锁状态与首次达成时间：`escaped_with_evidence`（铁证如山）、`escaped_partial_evidence`（孤证难鸣）、`escaped_without_full_evidence`（惊魂逃生）、`escaped_wrong_accusation`（迷雾误判）、`escaped_by_deal`（危险交易）、`escaped_by_bond`（灰墙之外的约定）、`dead`（永留灰墙）、`timeout`（第五日的沉默）。
  - 统计指标：累计局数、最快定罪天数、已拆穿谎言数、最高关系值记录。
- 在 `app.py` 新增 `gr.Tab("结局图鉴")`，展示解锁进度（如 `3/8`）、已解锁结局回放摘要，以及未解锁结局的模糊提示（如“提示：在未被识破的前提下赢得他的信任并谈成条件”）。

#### 涉及文件
- `core/storage.py`（`ProfileStore`）
- `core/turn.py`（终局结算时自动写入 `profile.json`）
- `app.py`（新增结局图鉴 Tab）

#### 验收标准
- 任意结局结算后重启网页，`runs/profile.json` 持久保留该结局记录，图鉴 UI 正确点亮并更新解锁数。

#### 优先级：**P2**

---

### 4.3 多周目激励（探员特质与快照分支）

#### 改法
- **探员背景/特质（开局 3 选 1）**：在 `GameState` 开局时允许选择 1 项特质调整 `player_skills`（如“痕检出身”`observation +1, dexterity +1`、“审讯专家”`persuasion +1, composure +1`、“潜行老手”`stealth +2`），二周目（解锁任意 1 个结局后）额外开放“熟知案卷”特质（开局自带 1 条旧案背景提示）。
- **快照分支重玩**：利用 `core/storage.py` 已保存的 `snapshots/*.json`，在 `app.py` 提供“从本局关键节点回溯”按钮（例如回到第 2 天上午或逃脱前），方便玩家探索不同结局而不必每次重打前 2 天。

#### 涉及文件
- `core/schema.py`、`core/rules.py`、`core/storage.py`、`app.py`

#### 验收标准
- 选择不同特质开局时 `player_skills` 正确生效并体现在检定修正值中；从历史快照恢复后可生成新 `game_id` 分支继续游玩，不覆盖原存档。

#### 优先级：**P2**

---

## 五、成本控制（LLM 降本与兜底）

### 5.1 消除无效 LLM 调用 & Narrator 混合分流

#### 问题证据
- 第一批 20 局消耗 **1,141,221 tokens（545 次调用，均次 ~2,094 tokens）**；其中第 19 局（纯 `wait` 45 次）消耗 **150,409 tokens**，第 20 局（激怒+等待 45 次）消耗 **147,076 tokens**。
- 第二批 10 局消耗 **1,398,405 tokens（615 次调用，均次 ~2,274 tokens）**；其中第 8 局高达 **232,708 tokens**，第 4 局 **198,736 tokens**，第 2 局 **192,388 tokens**。

#### 根因分析与改法
- **代码根因**：① `core/turn.py:184` 对**每一次玩家动作**都调用 `narrator.narrate()`（包括 `wait`、`move`、`take`、`hide` 及重复失败的 `interact`）；② 同房间内每次 `wait` 都触发 `killer.act()`；③ 每个时段末无论是否有对话需求都调用 `killer.act(..., "slot_end")`。
- **改法**：
  1. **Narrator 混合模式（默认 `hybrid`）**：
     - `move`、`take`、`hide`、`wait`、普通 `search` 无新发现、重复 `interact` 失败 → **直接走本地结构化模板**（0 token 消耗），不再调 LLM。
     - 仅在以下高叙事价值节点调用 LLM Narrator：首次进入新房间、发现关键线索、对质成功、逃脱成功、触发冲突/死亡/结局。
  2. **Wait 冷却与合并**：
     - 连续 `wait` 时，仅在本时段首次 `wait` 或触发沈远主动探视时调用 1 次 `killer_act`，其余 `wait` 走本地静态环境描写；同时支持 `wait_slot`（直接等到本时段结束），避免 45 次逐次等待。
  3. **Slot-end 确定性排期免调 LLM**：
     - 如 3.1 所述，若 `slot_end` 的排期任务为非对话的后台动作（`move`/`lock`/`destroy_evidence`），直接由规则排期器执行，无需调用 LLM。

#### 涉及文件
- `config.yaml`（新增 `llm.narrator_mode: "hybrid"`、`llm.skip_repeat_wait_killer: true`）
- `core/turn.py`（`submit_action` 中 Narrator 与 `wait` 路由分流、`_finish_slot` 排期分流）
- `agents/narrator.py`（丰富本地模板库，提升离线旁白可读性）

#### 验收标准
- 复现第一批第 19 局（纯等待 45 次到第 5 天）：总 API 调用次数从 ~60–100 次降至 **≤ 15 次**，单局 token 消耗降至 **≤ 25,000 tokens**（降幅 > 80%）。
- 常规完整证据链通关局（约 20–25 次行动）：总 token 控制在 **35,000–55,000 tokens**（对比第一批第 3 局 96,017 / 第二批第 5 局 109,421，降幅 ≥ 45%）。

#### 优先级：**P0**

---

### 5.2 Prompt 瘦身与前缀缓存（Prefix Caching）

#### 问题证据
- 两批共 1,160 次真实 API 调用，平均单次调用高达 **2,189 tokens**（总计 2,539,626 tokens / 1,160 次），单次上下文过于臃肿。

#### 根因分析与改法
- **代码根因**：`agents/llm.py:47-53` 在 `prefer_json_schema: false`（DeepSeek 配置）时，每次都将完整的 Pydantic `schema.model_json_schema()` 拼接到 `system_prompt`；同时 `killer_view` 每次在 `user_prompt` 中重复序列化整段 `persona` JSON、10 条 `relationship_history`、12 条 `visible_events`。
- **改法**：
  1. **静态/动态分离以命中 Provider Prefix Cache**：将 `persona` 静态设定与紧凑版 JSON 输出格式说明固化在 `system_prompt` 前半段（整局字节级不变），提高 DeepSeek 等厂商的自动前缀缓存命中率。
  2. **精简 `user_prompt` 序列化格式**：用紧凑 Markdown/YAML 键值替代 `dict` 的 Python `repr()`（`agents/killer_stub.py:217` 当前直接 `f"{view}"`，包含大量引号和冗余字段名），并移除 `persona` 重复字段。
  3. **压缩 Schema 注入**：在 `agents/llm.py` 用精简字段表替代 `model_json_schema()`（保留字段名、类型、枚举值，去掉 `$defs` 与冗余元信息），预计单次 prompt token 降低 30%–40%。
  4. **本地响应缓存**：对相同 `(call_type, state_hash, normalized_input)` 的重复请求（如玩家连续发送完全相同的试探话术或重复触发同一失败提示）启用进程内 LRU 缓存。

#### 涉及文件
- `agents/llm.py`（紧凑 Schema 提示、LRU 缓存）
- `agents/killer_stub.py`（`persona` 移入 `system_prompt`、紧凑格式化 `view`）
- `core/visibility.py`（裁剪 `killer_view` 与 `narrator_view` 冗余字段）

#### 验收标准
- `llm_calls.jsonl` 记录的平均 `prompt_tokens` 较改造前下降 **≥ 30%**；同一局内 `system_prompt_chars` 保持恒定（便于命中前缀缓存）。

#### 优先级：**P1**

---

### 5.3 预算熔断与分级 Stub 兜底策略

#### 问题证据
- 第二批单局最高消耗达到 232,708 tokens（第 8 局），且目前 `LLMGateway` 只有在请求抛异常或 JSON 校验失败后才回退 `stub`，缺乏单局成本上限保护；若 API 抖动或玩家反复重试，会产生不可控账单。

#### 改法
- 在 `config.yaml` 新增预算配置：
  ```yaml
  llm:
    budget:
      soft_token_limit_per_game: 40000   # 超过后自动将 narrator / slot_end / plan 降级为 stub，仅保留 talk 与关键冲突
      hard_token_limit_per_game: 80000   # 超过后本局全量无缝降级为 stub，确保不中断游玩
      max_consecutive_failures: 3        # 连续 API 失败 3 次进入 60 秒熔断冷却，避免每步卡死 60 秒超时
  ```
- 在 `LLMGateway` 维护 `game_token_usage: dict[str, int]` 与熔断器状态；触发软/硬降级时在 `llm_calls.jsonl` 记录 `reason: "budget_soft_downgrade"` / `"circuit_open"`，并在 UI 给出低干扰提示（离线/节能模式）。
- 同步补强 `KillerStub`（`agents/killer_stub.py`）：使其兼容新的结构化记忆、对质响应和 3 档压力行为，确保降级后依然逻辑连贯、不破坏结局可达性。

#### 涉及文件
- `config.yaml`
- `agents/llm.py`（Token 累计器、软/硬预算控制、熔断器）
- `agents/killer_stub.py`（补强降级体验）

#### 验收标准
- 单元测试模拟单局累计消耗超过 `soft_token_limit_per_game` 时，`narrator` 与 `killer_plan` 自动走 `stub`，而 `talk` 仍正常调 LLM；超过 `hard_token_limit_per_game` 后本局后续 0 API 调用且游戏可正常完结。
- 模拟 API 连续超时 3 次后，第 4 次调用在 <10ms 内直接回退 `stub`（不再阻塞等待 60s 超时）。

#### 优先级：**P0（与 5.1 协同落地）**

---

## 附：待收尾的历史 P1 细节（来自 `游戏bug修复清单.md`）

在推进上述方案时，建议顺手清理修复版代码中残余的 2 处 P1 遗留项：
1. **简繁混排残余**：`core/rules.py`（如“試著/不支援/透過”）、`core/turn.py`（“观察著”）、`data/case_01.json`（“活著/放著/钉著/接著”）仍存在少量繁体字，建议统一跑一次简繁归一化检查并加入 `tests/test_bugfixes.py` 回归断言。
2. **评测脚本对齐**：在 `eval/run_eval.py` 中新增覆盖 5 类结局（含错误指认、死亡、社交放行）和单局 token 上限断言的自动化回归集，每次调参后先用 `stub` 跑通逻辑边界，再用小批量真实 API 验证。
