# IP 参考干声（CosyVoice）

放 **自有或已授权** 的 3–15 秒单人干声 WAV（建议 16kHz mono），例如 `yanshu-ref.wav`。

- 用于 `TTS_PROVIDER=cosyvoice` 的音色条件，**不是**克隆明星/网红。  
- 无此文件时 CosyVoice 不可用；若配置了 `TTS_FALLBACK=edge` 会降级。  
- 可用 `python scripts/seed_voice_ref.py` 从 edge 生成临时种子（仍偏合成腔，正式上架请换成授权录制或自制音色资产）。  
