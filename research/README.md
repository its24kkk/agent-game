# 《灰牆之後》研究資料索引

[最新版論文](five/graded_paper.md) · [課堂簡報](five/灰牆之後_8分鐘.pptx) · [逐字稿](five/presentation_script.md) · [論文及離線分析包](five/wall_paper_review.zip)

|研究內容|對應資料|
|---|---|
|預覽追問分類|[原始彙總](results.txt)、[逐局驗證與閾值分析](five/offline_review/log.txt)、[分析程式](five/offline_review/check.py)|
|記憶與開門規則|[配對枚舉](ablation.py)、[九組結算結果](ablation.txt)|
|改述測試|[合成句對](five/offline_review/pairs.txt)、[模型分數](five/offline_review/scores.txt)、[精確率與召回率圖](five/offline_review/pr.png)|
|單輪與多輪模型實驗|本目錄的 live、multi、cue 及 retry 系列日誌，另見 [多輪彙總](multi.csv)|
|五日對局|[早期批次](five/api)、[自主玩家](five/players)、[分級裁判](five/graded)、[狀態同步](five/sync)|
|承諾子目標|[完整及中斷紀錄](five/steps)，請將 partial 片段與終局分開統計|

研究批次包含測試、重試與示範，樣本納入條件以論文為準。歷史 ZIP 保留當時版本。離線分析的兩份評閱表尚未由真人填寫。

部分程式沿用原本的並列目錄配置，需將 research 與 agent-game 放在同一上層資料夾，詳見 [五日實驗說明](five/README.md)。預覽分類需另備本機原始紀錄。此處不提供私人存檔或 API 金鑰。線上批次會產生費用，檢閱既有結果無須重跑。
