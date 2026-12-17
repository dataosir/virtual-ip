# F01 · 产出管线

## 1. 目标

一键将 IP + 文稿变为导出包，并写入 Episode 元数据（status=`produced`）。

## 2. 范围

**In**：加载、权利闸门、口播标识、TTS、export、SQLite 记录。  
**Out**：异步队列（P4）、自动上传。

## 3. 主流程

见架构数据流；入口 `app/services/pipeline.py` → CLI `produce` / `POST /api/produce`。

## 4. 验收

- [x] 样例文稿 mock TTS 产出音频与清单  
- [x] 未授权文稿抛 `PipelineError`  
- [x] 重产出同集重置 status=`produced`
