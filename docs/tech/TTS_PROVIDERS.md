# TTS Provider（可插拔）

> 版本 0.8.0+。第一性原理：**VIP 只管编排与合规**；重模型跑在独立进程，缺 GPU 时降级 edge。

## 为什么拆

edge-tts 调语速/音高去不掉「AI 念稿」。ComfyUI / 短剧常用 **参考干声 + instruct**（CosyVoice 等）。  
VIP **不内嵌** CosyVoice/torch，只认 HTTP 契约，便于以后换 Azure / IndexTTS 等。

## 注册表

| id | 说明 | 依赖 |
|----|------|------|
| `edge` | 默认；目录合成音 + 段级 rate/pitch | `edge-tts` |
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
