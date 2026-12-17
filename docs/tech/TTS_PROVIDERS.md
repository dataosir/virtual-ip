# TTS Provider（可插拔）

> 版本 0.8.0+。第一性原理：**VIP 只管编排与合规**；重模型跑在独立进程，缺 GPU 时降级 edge。

## 为什么拆

edge-tts 调语速/音高去不掉「AI 念稿」。ComfyUI / 短剧常用 **参考干声 + instruct**（CosyVoice 等）。  
VIP **不内嵌** CosyVoice/torch，只认 HTTP 契约，便于以后换 Azure / IndexTTS 等。

## 注册表

| id | 说明 | 依赖 |
|----|------|------|
| `edge` | 默认；目录合成音 + 段级 rate/pitch | `edge-tts` |
| `qwen` | 阿里云百炼 Qwen-TTS（系统音色 / 定制音色） | `DASHSCOPE_API_KEY` |
| `cosyvoice` | 自托管 sidecar `POST /inference_instruct2` | GPU 机上的 CosyVoice FastAPI |
| `mock` | 静音占位 | 单测 |

代码：`app/services/tts_providers/`（`base` 契约 + 各引擎）。新增引擎：实现 `synthesize` / `available`，在 `__init__.py` 注册一行。

## CosyVoice 最小切片

### Apple Silicon（本机 M 系列）— 不推荐

本机 MPS 上 CosyVoice **过慢且占内存（约 10G+）**，工厂主路径已定 **edge**。  
本机请勿 `make setup-cosyvoice`；需要更自然听感时，把 sidecar 放在 **远程 GPU**，只填 `COSYVOICE_URL`。

### 通用 / NVIDIA（远程 sidecar）

另仓起官方 FastAPI（勿把权重塞进 VIP）：

```bash
python runtime/python/fastapi/server.py \
  --model_dir pretrained_models/Fun-CosyVoice3-0.5B \
  --port 50000
```

### 参考干声与 VIP 配置

自有参考干声（3–15s、单人、无 BGM；自制或已授权；**禁止明星/未授权真人**）：

```text
assets/voices/yanshu-ref.wav   # make seed-voice 可生成临时种子
```

```env
TTS_PROVIDER=cosyvoice
TTS_FALLBACK=edge
COSYVOICE_URL=http://127.0.0.1:50000
COSYVOICE_REF_WAV=assets/voices/yanshu-ref.wav
# COSYVOICE_INSTRUCT=像一位熟悉的老朋友……
```

sidecar 挂了会自动走 `TTS_FALLBACK=edge`。

### 契约（对齐官方）

`POST {COSYVOICE_URL}/inference_instruct2`  
multipart：`tts_text` · `instruct_text` · `prompt_wav`  
响应：raw int16 PCM（或 WAV）；VIP 封 WAV/转 MP3 后与停顿/气口拼接。

### IP YAML

```yaml
voice_id: zh-CN-YunxiNeural          # edge 降级用
voice_ref: assets/voices/yanshu-ref.wav
tts_instruct: 像一位熟悉的老朋友……
prosody:
  preset: warm_friend
```

优先级：`IP.tts_instruct` → 预设 `instruct` → `COSYVOICE_INSTRUCT`。

## 健康检查

`GET /api/health` → `tts_providers` · `tts.active` · `tts.fallback` · `tts.cosyvoice.configured/reachable`。

## 非目标（本切片）

- 不在 VIP `requirements` 装 torch / CosyVoice  
- 不克隆真人声纹；`voice_scheme: clone_other` 仍禁用  
- 不接 ComfyUI 节点图（可另机跑，VIP 只认 HTTP）  

## 阿里云百炼 Qwen-TTS（qwen）

官方接口：`POST {base}/services/aigc/multimodal-generation/generation`，Bearer `DASHSCOPE_API_KEY`。  
默认模型 `qwen3-tts-flash`，非流式返回 `output.audio.url`（24h OSS 链接，provider 会立刻下载落盘为 `.wav`，再由编排层按需转 MP3/拼接）。

```env
TTS_PROVIDER=qwen
TTS_FALLBACK=edge
DASHSCOPE_API_KEY=sk-xxx        # 或 QWEN_TTS_API_KEY
QWEN_TTS_MODEL=qwen3-tts-flash
QWEN_TTS_VOICE=Cherry           # 可选 Cherry/Serena/Ethan/Chelsie/Momo/Vivian/Moon/Maia/Elias/Neil/Seren...
QWEN_TTS_LANGUAGE=Chinese       # 多语混合可设 Auto
QWEN_TTS_TIMEOUT_SEC=60
# 业务空间专属域名（可选）：
# QWEN_TTS_BASE_URL=https://{WorkspaceId}.cn-beijing.maas.aliyuncs.com/api/v1
```

说明：

- **音色**：IP YAML / 页面若仍填 edge 音色（如 `zh-CN-XiaoxiaoNeural`），provider 自动回退到 `QWEN_TTS_VOICE`；填 Qwen 音色名（如 `Serena`）则生效。切到 `qwen` 后工厂页音色下拉自动显示 Qwen 音色。
- **参数**：`qwen3-tts-flash` 不支持 rate/pitch 调参（韵律预设里的语速/音高会被忽略）；停顿/气口仍由 VIP 编排层切段插入，正常工作。
- **长文本**：单请求上限 600 字符，provider 内按句读切块（580 字符）后拼接 WAV；通常 VIP 已按句切段，很少触发。
- **失败降级**：429/5xx/网络错误自动重试 3 次；仍失败则走 `TTS_FALLBACK`（建议 `edge`）。
- **健康检查**：`GET /api/health` → `tts.qwen.api_key_configured / model / voice`（不打印 Key，不主动探活）。

## Qwen 音色设计 / 声音复刻

官方音色管理接口：`POST {base}/services/audio/tts/customization`，`model=voice-enrollment`，动作 `create_voice / list_voice / query_voice / delete_voice`。  
服务封装：`app/services/qwen_voices.py`；默认 `target_model=qwen-audio-3.1-tts-flash`，`prefix=vip`。

```env
QWEN_VOICE_TARGET_MODEL=qwen-audio-3.1-tts-flash
QWEN_VOICE_PREFIX=vip
QWEN_VOICE_POLL_TIMEOUT_SEC=30
QWEN_VOICE_POLL_INTERVAL_SEC=1
```

### 接口

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/api/qwen/voices/design` | 文字描述生成音色 + 试听音频 |
| POST | `/api/qwen/voices/clone` | 声音复刻（multipart；必须 `consent=true` + 音频文件或 `audio_url`） |
| GET | `/api/qwen/voices` | 列表（`prefix` / `page_index` / `page_size`） |
| GET | `/api/qwen/voices/{voice_id}` | 查询状态（`DEPLOYING` / `OK` / `UNDEPLOYED`） |
| DELETE | `/api/qwen/voices/{voice_id}` | 删除音色 |
| GET | `/api/qwen/voices/{voice_id}/preview` | 播放设计试听音频（保存在 `data/voice_previews/`） |

设计请求示例：

```json
{
  "voice_prompt": "年轻温柔的女生，语速偏慢，自然不播音腔",
  "preview_text": "大家好，这里是今天的读书时间，欢迎收听。",
  "language_hints": ["zh"],
  "sample_rate": 24000,
  "response_format": "wav",
  "wait": true
}
```

复刻请求示例（curl）：

```bash
curl -X POST http://127.0.0.1:8091/api/qwen/voices/clone \
  -F consent=true \
  -F language_hint=zh \
  -F audio=@assets/voices/yanshu-ref.wav
```

### 约束

- **合规**：仅允许复刻本人或已获明确授权的声音；接口强制 `consent=true`，禁止他人/明星声纹（与 `demo-reader.yaml` taboos 一致）。
- **模型绑定**：音色创建时绑定 `target_model`，合成必须使用同一模型。provider 会从 `voice_id` 前缀自动识别模型（如 `qwen-audio-3.1-tts-flash-vd-vip-xxx`），并路由到 `POST {base}/services/audio/tts/SpeechSynthesizer`；系统音色仍走原 multimodal 接口。
- **参考音频**：WAV(16-bit) / MP3 / M4A，≤10 MB，建议 10–20 秒单人干声、无 BGM/噪声、非歌声；至少 5 秒连续清晰朗读。
- **审核**：创建后音色需审核，`wait=true` 时轮询至 `OK` 或超时（返回 `DEPLOYING`，`ready=false`），`UNDEPLOYED` 视为审核未通过（HTTP 502）。
- **配额**：百炼账号内自定义音色（设计+复刻）上限 1000；创建免费，合成按目标模型计费。
- **错误映射**：参数校验失败 → 400；远端错误/审核未通过 → 502。
