# 分级 GM · 新版研究

下载同一分支的 research/graded.zip，解压后保留 agent-game 与 research 并列。游戏在 agent-game 下按 requirements.txt 安装依赖，使用本地环境变量 LLM_API_KEY，执行 python3 app.py。压缩包不含密钥或真人存档。在线游戏会产生 API 费用。

- 主游戏在 core/story.py 处理分级，core/turn.py 接入行动结算。使用既有游戏 API 配置，离线 stub 不主动生成分级。game.story_grading 默认为 true，可在 config.yaml 的 game 下设置为 false 停用附加评审。
- 对话、社交、对峙、自由描述和晚间符合条件的行动会触发审查。状态面板显示最近三个非日常判定。特殊归宿出现后选择“接受并结束本局”才会结算。执行下一个有效行动或夜间休息可放弃该选项。死亡、逃离及到期由引擎结算。
- research/five/steps 存有 1 个终局 JSON、12 个 partial-*.jsonl 中断片段、interrupted.csv 中断摘要、partial_steps.csv 中断步骤、summary.csv 逐局摘要、actions.csv 玩家选择、grades.csv 分级裁决。research/five/steps_report.py 离线重建表格，steps_run.py 默认只做 stub 演练。接口调用时的计数包括重试。未配置授权上限时拒绝联机。
- 实验在实际引擎上另装 version.py 的记忆与承诺记录器，省略旁白，每日三次模型玩家选择。正式游戏不强制运行该研究记录器。模型玩家收到局部观察、约定与剩余时段，没有动作示例。自主玩家不是人类被试。
- 复核可在 agent-game 执行 python3 -m pytest -q。恢复同一批次时保留 steps/requests 累计计数和已有终局文件，初次中断的片段不参与续跑。后续本地运行会生成逐时段 checkpoint；使用 --live 与环境变量 STUDY_CAP，设置至少 1200 且最多 1500 才启用三种子设计。不要同时启动多个写入同一计数文件的批次。请先确认付费授权。
- core/consequence.py 核验承诺、开锁、同行、共同离开及危机中的反击检定。GM 命名特殊归宿，玩家接受后才结算。pacts.csv 按局列出承诺和终态，milestones.csv 逐项记录条件、通过时间和双方确认来源。confirm 依赖 GM 判断语义，其他步骤依赖世界状态。
