# virtual-ip

原创虚拟 IP 内容管线（**读书优先** → 导出网易云播客上传包）。

- 产品决策见 `indie-build-log` Idea 12  
- 代码分层参考 `enterprise-kb-py`（config / models / services / store / API），范围刻意做小

## 能做什么（v0.1）

1. 加载 IP 圣经（`ips/*.yaml`）  
2. 校验文稿权利（`original` / `public_domain` / `licensed`；拦截 `unauthorized`）  
3. 自动加 AI 显式口播标识  
4. TTS（默认 [edge-tts](https://github.com/rany2/edge-tts)，无需 Key）  
5. 导出 `data/exports/<ip>/<episode>/`：音频 + `meta.json` + `netease-upload.md`

**不会**自动登录网易云；上传仍按清单手工完成。

## 快速开始

```bash
cd /Users/renwentao/Downloads/code/virtual-ip
make install
make test
make produce          # 产出样例第 1 集
# 打开 data/exports/demo-reader/ep01/netease-upload.md
```

API（可选）：

```bash
make dev
# http://127.0.0.1:8091/api/health
# POST /api/produce  {"ip_id":"demo-reader","manuscript_path":"sample-content/ep01-gongban-duanwen.md"}
```

CLI：

```bash
.venv/bin/python -m app.cli produce \
  --ip demo-reader \
  --manuscript sample-content/ep01-gongban-duanwen.md
```

无网络时用 mock TTS：

```bash
.venv/bin/python -m app.cli produce --ip demo-reader \
  --manuscript sample-content/ep01-gongban-duanwen.md --tts mock
```

## 文稿约定

Markdown 需 front matter：

```yaml
---
episode_id: ep01
title: 标题
category_hint: 美文读物   # 或 有声书
rights:
  kind: original          # original | public_domain | licensed
  source: 说明来源
---
正文……
```

## 架构

见 [docs/tech/ARCHITECTURE.md](docs/tech/ARCHITECTURE.md)。
