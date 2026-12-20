# 灰墙之后｜AI 推理乙游智能体

《灰墙之后》是一款以开放式行动、部分可观察信息、自主对手和关系演变为核心的互动推理 RPG。玩家扮演追查旧案的悬赏刑警，被困在郊外住宅中，需要在最多五天内找到离开的办法，并尽可能收集足以指认凶手的证据。

当前版本优先落实离线游戏旅程，不接入真实 LLM API。核心原则：**玩家可以自由提出行动；角色模型只能提出建议；规则引擎负责裁决世界状态；案件真相表保持只读。**

## 当前玩法

- 最长五天 / 120 小时；每天上午、下午、晚上三个时段，每时段最多三次主要行动，最多 45 次。
- 同一场景连续对话最多八轮，第一轮计一次主要行动，后续轮次不重复扣行动，但每轮推进五分钟游戏时间。
- 玩家可以选择常用快捷动作，也可以直接输入自然语言描述行动。
- 有风险的场景行动使用 D20 检定，记录骰点、能力修正、DC 和结果。
- 离开住宅有多种已实现路径；玩家也可以组合场景材料尝试非预设方案，结果可能成功或失败。
- 关系拆分为好感、信任、尊重、恐惧；警惕与怀疑独立记录。
- 动态剧情压力由时间、时段、警惕和怀疑计算，影响凶手视角与冲突规则。
- 成功离开与完成定罪分开结算。可以逃脱但证据不足，也可能逃脱后作出错误指认。

## 本地运行

建议 Python 3.11 或 3.12。

```bash
python -m venv .venv
```

Windows PowerShell：

```powershell
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

macOS / Linux：

```bash
source .venv/bin/activate
pip install -r requirements.txt
```

默认 `config.yaml` 使用 `provider: stub`，不需要 API Key，也不会产生模型费用。

```bash
python tools/validate_case.py
pytest -q
python cli.py
```

启动网页界面：

```bash
python app.py
```

## CLI 常用操作

```text
do 我想走到走廊看看沈远在做什么
talk 你为什么一直回避那两宗旧案？
search
interact study_window 我拆开窗户上的木条
use K_STUDY study
escape
accuse 沈远
```

`do` 是自由行动入口。快捷动作只是常用提示，不是封闭菜单。与沈远连续交谈时，八轮以内算作一次主要行动；执行其他行动后，对话会话关闭。

## 自动评估与回放

```bash
python eval/run_eval.py --mode all --runs 5 --ablation --runs-dir runs_eval
python eval/metrics.py --runs-dir runs_eval
python eval/replay.py runs_eval/<game_id>
```

评估脚本会使用五天完整期限的等待脚本；历史三天版本生成的旧样本仅作为历史记录，不代表当前五天版本结果。

## 文档

- `ORIGINAL_PLAN.md`：原始 22 页 PDF 的文字转录，保留原始方案，不随当前版本改写。
- `IMPLEMENTATION_PLAN.md`：根据当前实际代码更新的实施计划、模块映射与完成状态。
- `GAMEPLAY_DESIGN.md`：五天旅程、行动经济、连续对话、动态压力和开放式探索规则。
- `TECH_STACK.md`：当前技术栈与架构决策。
- `PROJECT_STATUS.md`：本轮实现、测试结果与已知限制。

## 当前边界

离线 Stub 可以验证时间、行动额度、对话会话、规则、检定、关系、信息隔离和多条逃脱路径，但不能真正理解所有隐喻、复杂谈判或临场创意。模型网关保留 OpenAI-compatible adapter，但当前不启用真实 API。模型接入后也不能直接改写真相或状态。
