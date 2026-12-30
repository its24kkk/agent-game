# 灰牆之後　五日實驗版

本目錄是遊戲的實驗外掛與批次執行器。保留原版遊戲目錄，將 five 放在「灰牆研究」下，讓「灰牆研究」與 agent-game 並列。使用已安裝原遊戲依賴的 Python。原專案的金鑰與原玩家存檔均不隨包提供。

## 從現成結果開始

- scores.csv 每列一局，speech.csv 每列一個有台詞的回應。recall.csv 保存隔日問答，candidates.csv 為自動提取的原始候選。cue_audit.csv 可核對低調反抗組的承諾及移動事件。
- api 目錄是合成對局。case、love、fight、quiet 依序為推理、攻略、正面對峙與低調反抗。檔名末兩碼分別表示分層記憶和 GM，1 為開啟。原生 status 與實驗 reason 分開，開放終局以 verdicts 中 accepted 為準。
- calls 依序保存類別、是否未回退、token 記錄。log 是經回合包裝器的角色提案和結算，部分夜間直接呼叫不經包裝器，詳細事件請查 events。每次 API 呼叫不一定對應一列 log。資料不包含完整網路明文。
- 在此目錄執行 python3 summary.py 及 python3 audit.py 可離線重算。python3 sanity.py 驗證原引擎攻擊分支、私有事件過濾和開門追蹤。python3 run.py 與 python3 counter.py 預設為離線演練，輸出至 test。
- 加上 --live 才執行付費對局。兩個程式應依序執行，不能同時操作同一個計數檔。api/requests 會保存已使用的 HTTP 請求數。既有同名檔會跳過，含未完成快照。如需獨立新實驗，請另建沒有 api 目錄的研究副本並自行確認費用。腳本沿用遊戲的 .env，主機限定 api.deepseek.com。模型具有隨機性。
- version.py 是主實驗模組，counter_version.py 將可申請反擊的時點提前。install 包裝現有引擎，傳入 new、gm 與空的 log；open_end 接受引擎、當前狀態及玩家目標，回傳帶事件引用的裁決。批次程式負責終止分支，沒有改動原遊戲 UI 或官方結局檔。
- 履約不能只看 done。候選只處理四類目標，可能將否定、假設、原先已成立的狀態記成履約。請同時查玩家條件、角色原話和後續狀態。GM 的事件序號驗證也不能保證其推論成立。

event_commitment.py 是試後獨立的口令事件核對器。summary.py 重建分組計數，分組僅含主實驗的 12 局，另列 quiet 補測。methods.md 保存本輪論文新增正文。engine.sha256 可核對執行時的引擎版本。所有回退均計入演化歷史。

## 自主玩家實驗

players.py 是首批遊戲，blind.py 為移除動作示例的補測與候選姓名修正版。players/requests 為共用請求記錄，請勿並行執行兩個批次。players/audit.csv 為逐組審查，choices.csv 為原始玩家決策，verdicts.csv 為裁決。redo 表示重跑，blind 表示無動作描述。部分軌跡未結算，不能當作已完成。先看 player_methods.md。離線統計依序使用 player_stats.py、report.py 和 reconcile.py；請以 audit.csv 的人工終局審查為準。報表針對此次資料，重新實驗需要重新審查。既有檔案會跳過，不代表可從中途接續。所有實驗僅使用合成測試資料。實驗包解壓後 agent-game 與 research 並列，請在 research/five 使用同一 Python 環境。
