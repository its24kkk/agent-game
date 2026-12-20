import os

# 測試一律用離線 stub，避免 .env 裡的 API Key 讓 pytest 真的呼叫模型（慢、花錢、結果不穩）。
os.environ["LLM_PROVIDER"] = "stub"
