# 口播韵律：停顿与拟真人（技术方案）

> 状态：**停顿 + 气口混音（T1）已落地（需本机 ffmpeg）**；Azure SSML / 微起伏仍为 TODO。  
> 约束：当前默认引擎 [edge-tts](https://github.com/rany2/edge-tts) **不支持自定义 SSML**（含 `<break>` / 呼吸标签），微软侧已封锁。

---

## 1. 目标

读书向数字人朗读尽量接近真人：

1. **句间 / 段间停顿** — 可读、不赶  
2. **开场 AI 标识后换气感** — 标识与正文不糊在一起  
3. **（远期）气口 / 轻喘气** — 长句后的呼吸感  
4. **（远期）微起伏** — 音高、语速、能量不完全匀速  

---

## 2. 已实现（P2.1）

| 能力 | 做法 | 开关 / 配置 |
|------|------|-------------|
| 自动句末停顿 | `。！？` 后插入 `[pause:N]` | `TTS_PAUSE_SENTENCE_MS`（默认 380） |
| 短句合并 | edge/qwen 按 `TTS_SEGMENT_CHUNK_CHARS`（560）合并短句，句内标点由引擎自然停顿；`>= TTS_SEGMENT_PAUSE_SPLIT_MS`（550）的停顿仍切段插静音 | |
| 段并发 | 初始并发 `TTS_SEGMENT_CONCURRENCY`（3），范围 `TTS_SEGMENT_CONCURRENCY_MIN`（1）~ `TTS_SEGMENT_CONCURRENCY_MAX`（8）；`TTS_ADAPTIVE_CONCURRENCY=true` 时连续快速成功逐步加一、失败减半，并跨章节记住各引擎推荐并发 | `TTS_SEGMENT_CONCURRENCY*` / `TTS_ADAPTIVE_CONCURRENCY` |
| 分段缓存 | 每段合成结果按「缓存版本 + 引擎 + 文本 + 音色/语速/音高 + instruct + 参考音指纹 + 引擎模型/语言等选项」写入 `TTS_CACHE_DIR`（默认 `data/tts_cache`）；缓存命中的片段直接复制进临时目录参与拼接，单段整篇结果同样走缓存；原子写入，按 TTL/容量清理；失败降级到备用引擎时按备用引擎单独缓存 | `TTS_CACHE_ENABLED`（默认 true）/ `TTS_CACHE_DIR` / `TTS_CACHE_MAX_MB`（2048）/ `TTS_CACHE_TTL_DAYS`（30） |
| 段间停顿 | 空行分段后插入停顿 | `TTS_PAUSE_PARAGRAPH_MS`（默认 700） |
| 披露后停顿 | `。 …… 正文` → 披露 pause | `TTS_PAUSE_DISCLOSURE_MS`（默认 550） |
| 作者手写停顿 | 文稿 `{{pause:800}}` | 任意毫秒 |
| 切段合成 | edge 按段 `Communicate`，段间 ffmpeg 静音 mp3 | 需 `ffmpeg` 在 PATH |
| 无 ffmpeg 降级 | 警告后单段合成（文本省略号近似） | 自动 |
| pitch | 传给 edge `pitch` | `TTS_PITCH`（默认 `+0Hz`） |
| 总开关 | | `TTS_PROSODY_ENABLED` |

代码锚点：

- `app/services/prosody.py` — enrich / parse / strip  
- `app/services/labeling.py` — 披露拼接后 enrich  
- `app/services/tts.py` — 切段 + ffmpeg concat  
- `meta.json` → `prosody.spoken_script_enriched`

文稿示例：

```markdown
雨停之后，巷口的石板还亮着。{{pause:600}}

有人把伞收好，有人把脚步放慢。
```

---

## 3. 明确做不到（当前引擎）

| 项 | 原因 |
|----|------|
| SSML `<break time="…"/>` | edge-tts ≥5 起自定义 SSML 被服务端拒绝 |
| 引擎原生「喘气」参数 | edge 公开接口无 breath / respiration |
| 仅靠标点达到电影级气口 | Neural 对 `，` 停顿不稳定且偏短 |

---

## 4. TODO（后续拟真人）

### T1 · 气口 / 喘气采样混音（高优先级体验）✅

- [x] 自有合成轻气口 WAV（`assets/breath-natural.wav`，程序生成吸气感包络，非真人采样）  
- [x] 句间/段间停顿（默认 ≥300ms）静音底 + 轻气口 `amix`，默认每 2 个长停顿落一次  
- [x] 配置：`TTS_BREATH_ENABLED`、`TTS_BREATH_ASSET`、`TTS_BREATH_MIN_PAUSE_MS`、`TTS_BREATH_EVERY_N`、`TTS_BREATH_VOLUME`  
- [x] 无 ffmpeg / 混音失败时退回纯静音  

### T2 · 情感引擎（旁路 edge）

- [x] `TTS_PROVIDER=cosyvoice`：HTTP sidecar + 自有 `voice_ref` + instruct（见 [`TTS_PROVIDERS.md`](TTS_PROVIDERS.md)）  
- [x] `TTS_FALLBACK=edge`：无 GPU / sidecar 挂了可降级  
- [ ] 可选 `TTS_PROVIDER=azure`（SSML / `express-as`）  
- [ ] 将 `[pause:N]` 编译为 `<break time="Nms"/>`（Azure 路径）  
- [ ] 密钥与费用进 `.env`；默认仍 edge  


### T3 · 韵律策略按 IP 配置 ✅

- [x] `ips/<id>.yaml` 增加 `prosody:`（预设 + 可单项覆盖 rate/pitch/停顿）  
- [x] 预设：`gentle_girl`（甜柔女声）、`warm_friend`（温柔陪伴）、`literary`（美文朗读）、`neutral`（自然平稳）、`bright_girl`（清亮少女）、`gentle_sister`（知性姐姐）、`night_radio`（深夜电台）、`storytelling`（故事讲述）、`suspense`（悬疑推理）、`kid_story`（儿童故事）、`news`（新闻播报）、`energetic`（活力解说）、`calm_narrator`（沉稳叙述）  
- [x] 工厂页 / API / CLI `--style` 可覆盖；`GET /api/health` → `reading_presets`  
- [x] 代码：`app/services/expressiveness.py`；demo-reader 默认 `gentle_girl` + 晓晓女声  

### T4 · 微起伏（反机械匀速） ✅（edge 上限）

- [x] 段级轻微 `rate` / `pitch` 抖动（问句抬高、感叹略快、确定性伪随机）  
- [x] 钳制在安全范围，避免戏感过重  
- [ ] 真正情感/style：需 Azure 等支持 `mstts:express-as`（见 T2）；edge 无自定义 SSML style  

### T5 · 质量门禁

- [ ] 产出后自动算停顿占比 / 最长连续语音时长，异常告警  
- [ ] 与试听台（KB P3）联动：一键对比「无韵律 / 有韵律」  

---

## 5. 运维注意

1. **生产建议安装 ffmpeg**（Homebrew: `brew install ffmpeg`），否则精确静音停顿不生效。  
2. 切段会多次请求 edge，长文耗时与失败重试面更大 — 失败重试见管线 P4。  
3. 停顿过密会「碎」：不要对每个 `，` 自动切段（当前刻意不做）。  
4. 喘气素材必须自有版权；与 IP 禁忌一致。  

---

## 6. 验收（当前）

- [x] `tests/test_prosody.py`  
- [x] `tests/test_expressiveness.py`（预设 / 微起伏 / health）  
- [x] labeling 默认产出含 `[pause:`  
- [x] `spoken-script.txt` 对人去标记；`meta.prosody` 保留 enriched  
- [ ] 本机有 ffmpeg 时 edge 产出可听出句间停顿（手工试听）  
- [x] 气口混音 — T1 已做（合成素材）  
- [x] IP 预设 + 段级微起伏 — T3/T4 已做（edge 路径）  
