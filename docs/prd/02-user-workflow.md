# 02 · 用户主流程

> 业务向 3 分钟说明见 [`../guides/GETTING_STARTED.md`](../guides/GETTING_STARTED.md)。  
> 入口：网页 `make dev` → `/` ；命令行 `make first` / `make guide`。

## 1. 产出一集

```bash
make first      # 推荐：样例第 1 集
make produce    # 同上（兼容）
# 或
.venv/bin/python -m app.cli produce --ip demo-reader \
  --manuscript sample-content/ep01-gongban-duanwen.md
```

| 步骤 | 系统 |
|------|------|
| 加载 IP / 文稿 | `ip_loader` / `manuscript_loader` |
| 权利校验 | 失败则停止 |
| AI 口播标识 | `labeling` |
| TTS | edge / mock |
| 写导出包 + 记库 | status=`produced` |

## 2. 预检权利（不调 TTS）

```bash
.venv/bin/python -m app.cli rights-check \
  --manuscript sample-content/ep01-gongban-duanwen.md
```

或 `POST /api/rights/check`。

## 3. 试听与状态（P1）

```bash
.venv/bin/python -m app.cli list --ip demo-reader
.venv/bin/python -m app.cli status --ip demo-reader --episode ep01 --to previewed
.venv/bin/python -m app.cli status --ip demo-reader --episode ep01 --to ready_to_upload
```

音频：`GET /api/episodes/{ip}/{ep}/audio`（浏览器或 curl）。  
Web 试听台：enterprise-kb `/vip-studio.html`（需 `VIP_ENABLED`）。

## 4. 上传网易云（人工）

1. 打开 `data/exports/<ip>/<ep>/netease-upload.md`  
2. 按清单上架（简介含 AI 标识）  
3. 回写状态：

```bash
.venv/bin/python -m app.cli status --ip demo-reader --episode ep01 \
  --to uploaded --platform-url 'https://music.163.com/#/dj?id=…'
```

## 5. API 映射

| 动作 | API / CLI |
|------|-----------|
| 健康 | `GET /api/health` |
| 产出 | `POST /api/produce` / `produce` |
| 列表 | `GET /api/episodes` / `list` |
| 详情 | `GET /api/episodes/{ip}/{ep}` / `show` |
| 试听 | `GET …/audio` |
| 清单 | `GET …/upload-guide` |
| 状态 | `PATCH …/status` / `status` |
| 权利预检 | `POST /api/rights/check` / `rights-check` |
