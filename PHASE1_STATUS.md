# 第一階段｜GM 行動解讀與確認

開發分支：`feature/gm-turn-rework`。對應 `GAMEPLAY_SPEC_V2.md`、Issues #1–#3 與 #5 的部分內容。

## 已實作
- `core/intent.py`：結構化行動提案、公開場景資料、固定狀態摘要綁定、部分勾選、逐步確認執行及前置條件重新驗證。
- `agents/narrator.py` + `prompts/narrator_intent.md`：真實模型的獨立 GM 解讀任務；離線備用解析器對不確定的輸入保守澄清。預覽不調用兇手或修改 GameState；模型調用日誌仍可保留。
- `app.py`：單一自由輸入、確認卡、步驟選擇及回合預估；顯示旁白與拒絕理由、移除歷史骰點重複、進入安全區後顯示既有指認欄。
- `core/turn.py`：明確裁決結果；未解析的 legacy 自由意圖不再消耗行動，且不通知兇手；旁白紀錄加入可見事件。

## 驗證
`LLM_PROVIDER=stub /opt/anaconda3/bin/python -m pytest -q -p no:cacheprovider`

不應以離線及模擬輸出驗證宣稱真實 LLM 已通過完整遊玩。前端回調經自動測試；實際 Chrome 中的端到端試玩仍需重啟服務後完成。

## 下一階段
- 第三次主要行動開始的對話延續、獨立提交流水號及快照、完整資訊隔離、固定時段跳時解釋。
- 旁白離線解析仍有限，真實模型的複雜語意及多步提案品質待驗證；不確定時要求補充，不自動創造結果。
- 複雜場所局部搜索仍依既有房間搜索規則。尚無完整案件檔案與證據遞交，現階段保留既有逃出後的指認。
- 網頁流程改動不等於完整 UI 重構，延遲與重複提交的端到端壓測待後續完成。

## 本機試玩
保留原服務，開另一個 Terminal 執行 `LLM_PROVIDER=stub GRADIO_SERVER_PORT=7861 /opt/anaconda3/bin/python app.py`，網址 `http://127.0.0.1:7861/`。確認離線流程後再使用實際模型配置試玩；實際 API 會耗用配額。
