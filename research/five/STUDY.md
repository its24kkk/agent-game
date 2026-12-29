# 自主玩家研究資料

下載同分支 research/players.zip，解壓後在 research/five 查看實驗。baseline.zip 保留較早的腳本玩家版本。壓縮包含執行時的遊戲原始碼與合成日誌，沒有環境金鑰或現有真人存檔。

- players.py 為第一輪自主玩家。blind.py 改動選項顯示並修補最終指認，resume.py 在額度恢復後重新執行缺漏組合。所有玩家都由模型自行生成行動，無效回覆重新請求，沒有以預設動作代替。
- players/audit.csv 為按人格與種子整理的主要結果。results.csv、choices.csv、verdicts.csv 保留原始場次，須按 audit.csv 場次篩選，避免把中斷及重跑合計。redo 代表重跑的主組，blind 代表沒有建議操作描述的補測，partial 檔為中斷快照。完整 JSON 包含對局狀態、模型呼叫、玩家決策、角色行動及裁判來源。requests 包括重試、連線診斷及中斷請求。
- 依次離線執行 python3 player_stats.py、python3 report.py、python3 reconcile.py、python3 finalstats.py 可重建主要統計。程式會刷新同名統計檔。這些程式以本次的檔名與資料結構為準。使用 --live 才會產生費用，必須在新研究副本中保留計數，勿同時啟動多個批次。
- player_methods.md 為本次研究的論文章節。終局審查標題不代表已發生不可逆事件，判讀請同時參考事件及裁決理由。
