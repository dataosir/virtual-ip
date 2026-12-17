# F06 · KB 试听台与受控写（P3）

## 1. 目标

在 enterprise-kb 浏览器内完成：选集 → 试听 → 勾上传清单 → 标记 ready/uploaded；受控触发产出。

## 2. 入口

| 位置 | 说明 |
|------|------|
| KB `/vip-studio.html` | 试听台主页面 |
| KB Header「读书 IP」 | `VIP_ENABLED` 且可编辑时显示 |
| VIP 本仓 `/` | 工厂引导台（样例一键产出） |

## 3. 设计原则（第一性）

只服务主路径：**选集 → 试听 → 勾清单 → 改状态**；受控产出为次要折叠区。  
不堆仪表盘、不暗色后台壳、不重复工厂业务逻辑。视觉与 VIP `/` 同属阅读纸面气质。

## 4. 门禁

- HTTP：`confirm=true` 才 `produce` / `status`
- MCP：同名工具同样要求 `confirm`
- 审计：`vip.produce` / `vip.status`

## 5. 验收

- [x] 代理列表 / 音频 / 清单可读  
- [x] 无 confirm 返回 400 / tool error  
- [x] 试听台勾选清单后可标 ready_to_upload  
- [x] 切换选集可取消在途请求；写操作防连点  

