# 3 分钟上手 · virtual-ip

> 给**不写代码也能摸清**的用法说明。技术细节见 `docs/tech/`。

---

## 这是什么

**virtual-ip** 帮你把「虚拟人设 + 合规文稿」做成一集**朗读音频包**，方便上传网易云播客。

它会帮你：

1. 检查文稿有没有权利问题（未授权网文直接拦下）  
2. 加上 AI 朗读标识  
3. 合成语音（默认免费 edge-tts）  
4. 生成上传清单  

它**不会**：自动登录网易云替你上传。

---

## 功能入口长什么样

| 入口 | 你怎么用 | 适合谁 |
|------|----------|--------|
| **双击一键启动** | Mac `一键启动.command` / Win `start.bat` | 不会 Docker；详见 [SIMPLE_START.md](SIMPLE_START.md) |
| **Docker 一键跑** | `make docker-up` → http://127.0.0.1:8091/ | 有 Docker 时更干净；详见 [DOCKER.md](DOCKER.md) |
| **网页引导台** | `./start.sh` 或 `make dev` → http://127.0.0.1:8091/ | 想点按钮出样例、当场试听 |
| **命令行** | `make first` / `make guide` | 最快；脚本化 |
| **接口文档** | http://127.0.0.1:8091/docs | 对接系统 / 调试 API |
| **KB 试听台** | enterprise-kb `make dev` → `/vip-studio.html`（需 `VIP_ENABLED`） | 选集试听、勾清单、受控产出 |
| **导出文件夹** | `data/exports/<IP>/<集号>/` | 听音频、看上传清单 |

当前**没有**复杂后台菜单；主路径就是「产出 → 听 → 按清单上传」。

---

## 3 分钟：产出第一条音频

在仓库根目录执行：

```bash
make install    # 第一次才需要
make first      # 产出样例「砚书 / 雨停之后」
```

看到类似输出即成功：

```text
OK ip=demo-reader episode=ep01 status=produced
  audio:  .../data/exports/demo-reader/ep01/episode.mp3
  guide:  .../data/exports/demo-reader/ep01/netease-upload.md
```

### 怎么听

- **文件**：用系统播放器打开上面的 `episode.mp3`（有的环境是 `.wav` 占位，仅测试用）  
- **网页**：`make dev`，打开首页点「试听」或「一键产出样例音频」

### 怎么上架（人工）

打开同目录 `netease-upload.md`，按步骤在网易云创作者中心上传。简介里要带 AI 标识。

---

## 业务日常（最短路径）

```text
把已切好的章节（.md / .txt）准备好
    → make dev 打开工厂页：上传 → 看任务 → 试听/下载
    → 把音频手工传到网易云等平台
```

**不切章**：一书请先自己拆成多文件；一文件一集。  
**命名**：音频与源文件同名（如 `ch03-夜雨.mp3`）。  
**声音**：用页面可选合成音色 + 停顿/轻气口即可，**不需要你的声纹**；要更自然请本机安装 `ffmpeg`。

常用命令：

```bash
make guide          # 终端打印本指南摘要
make first          # 样例第 1 集
make list           # 看已产出列表
make dev            # 工厂页（上传/任务/下载）+ API
```

目录批量（已切好的文稿）：

```bash
.venv/bin/python -m app.cli produce-batch \
  --ip demo-reader --dir your-chapters/ \
  --rights-kind original --rights-source 自撰
```

已有音频默认跳过（续跑）；`--force` 强制重做。

试听后标记状态（可选）：

```bash
.venv/bin/python -m app.cli status \
  --ip demo-reader --episode ep01 --to previewed
```

上架后回写链接：

```bash
.venv/bin/python -m app.cli status \
  --ip demo-reader --episode ep01 --to ready_to_upload

.venv/bin/python -m app.cli status \
  --ip demo-reader --episode ep01 --to uploaded \
  --platform-url 'https://music.163.com/#/dj?id=你的节目'
```

---

## 做自己的第一集（仍用演示 IP「砚书」）

1. 复制 `sample-content/ep01-gongban-duanwen.md` 成例如 `sample-content/ep02-my.md`  
2. 改 `episode_id`、`title`、正文  
3. **权利**只能写：`original`（自撰）/ `public_domain`（公版）/ `licensed`（已授权）  
4. 产出：

```bash
.venv/bin/python -m app.cli produce \
  --ip demo-reader \
  --manuscript sample-content/ep02-my.md
```

可选停顿：正文里写 `{{pause:600}}`（毫秒）。精确静音建议安装 `ffmpeg`。

---

## 常见问题

| 问题 | 处理 |
|------|------|
| 没声音 / 很慢 | 首次用 edge-tts 需联网；或 `--tts mock` 只验证流程 |
| 提示权利不允许 | 不要用未授权网文；改 `rights.kind` |
| 网页打不开 | 先 `make install` 再 `make dev`，端口 `8091` |
| 想换声音 | edge：改 `voice_id` / `TTS_VOICE` |
| 更像真人念 | `make seed-voice`，另机起 CosyVoice，`.env` 设 `TTS_PROVIDER=cosyvoice` + `TTS_FALLBACK=edge` + `COSYVOICE_URL`（见 `docs/tech/TTS_PROVIDERS.md`） |

---

## 还想深入

- 产品定位：[../prd/00-product-overview.md](../prd/00-product-overview.md)  
- 完整工作流：[../prd/02-user-workflow.md](../prd/02-user-workflow.md)  
- 接口列表：[../tech/API.md](../tech/API.md)  
