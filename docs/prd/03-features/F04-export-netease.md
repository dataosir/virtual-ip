# F04 · 导出与多渠道分发清单

## 1. 目标

每集导出目录自洽：音频、meta、口播全文、上传清单；上传步骤人工完成并可回写状态。

## 2. 导出目录约定

```text
data/exports/<ip_id>/<episode_id>/
  <源文稿stem>.mp3|wav   # 按文件名命名
  meta.json              # 含 distribution.channels
  spoken-script.txt
  upload-guide.md        # 多渠道清单（主）
  netease-upload.md      # 同内容，兼容旧引用
  status.json
```

## 3. 上传策略

- **默认**：按 `upload-guide.md` 手工上架（网易云 + 小宇宙章节）；简介必须含 AI 标识。  
- **回写**：`status uploaded` + `platform_url`（须为 http(s) 链接）。  
- **非目标**：爬虫登录创作者中心；半自动仅在有官方 API 时另议。

## 4. 验收

- [x] `make smoke` 检查音频与清单存在  
- [x] `GET …/upload-guide` 可读  
- [x] 多渠道字段（网易云 / 小宇宙）— P5 最小切片  
