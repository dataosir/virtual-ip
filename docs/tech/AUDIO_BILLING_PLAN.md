# 音频合成计费与额度规划

> 状态：规划稿（尚未接入代码；先明确计费口径、冻结/结算流程与防刷衔接）  
> 关联：`docs/tech/LOGIN_CENTER_PLAN.md`、`app/services/jobs.py`、`app/store/job_store.py`

## 1. 目标

- 对音频合成（TTS）按可解释的单位计量，能覆盖不同供应商成本差异（edge / Qwen / CosyVoice 等）。
- 支持**预约（冻结）→ 结算/释放**，避免失败任务多扣费、并发超扣费。
- 支持个人/团队额度、套餐/充值、每日限额与限流；为后续商业化留出扩展空间。
- 与统一登录中心的 `sub/tenant/session/risk_level` 对齐，形成“登录信任 → 计费授权 → 心跳风控”的闭环。
- 账本可审计、可对账、幂等，全链路带 `trace_id`。

## 2. 计费对象与计量口径

### 2.1 计费对象

| 操作 | 是否计费 | 说明 |
|------|----------|------|
| 正式合成整集/整章（`/api/produce`、`/api/jobs/produce*`、批量、整本导入入队） | 是 | 按实际朗读文本计费；重试不重复计费 |
| 合成前短片试听（`/api/preview`） | 限额内免费/低价 | 建议按 `sub` 限频（如 20 次/小时），超出拒绝或接入小额计费 |
| 音色设计/声音复刻（Qwen voice enroll） | 单独计费 | 供应商按次收费，需授权校验（`consent=true`）并记录独立用量事件 |
| 合并 MP3 / 打包 zip / 列表查询 | 否 | 仅消耗本地资源，可做速率限制防止带宽滥用 |
| 上传/拆章预览 | 否 | 限制文件大小与频率 |

### 2.2 计价单位

建议内部统一使用**点数（credits）**，金额仅在充值/账单展示层换算：

```text
费用(credits) = ceil(计费字符数 / 1000) × 供应商单价(每千字) × 音色/质量系数 × 渠道系数
```

- **计费字符数**：取实际送入 TTS 的正文文本（`spoken` 去除停顿标记、AI 口播开场按配置是否计入；标点/空白是否计入需在定价规则中固定）。必须与合成时实际切分后的文本同源，避免“按原稿估、按口播扣”不一致。
- **计价维度**：
  - `provider`：`edge`（默认可低/免费）、`qwen`（按字符+音色）、`cosyvoice`（GPU 时长折算，可按字符估算 + 分钟兜底）。
  - `model` / `voice_id`：系统音色 vs 复刻音色可设系数。
  - `priority`（后续）：普通/加急队列不同系数。
- **取整**：按任务总字符数向上取整到 1 千字；避免按句多次取整。
- 单价全部配置化（`pricing_rules` 表或配置中心），不写死在代码；变更需留生效时间与审计。

## 3. 账户、额度与账本

### 3.1 账户模型

- `billing_accounts`：以 `tenant_id`（团队/企业）为主账户，`sub`（用户）为子账户或成员；支持：`available_credits`、`frozen_credits`、`daily_limit`、`status`（active/frozen）。
- 账户创建：首次使用自动建账（赠送初始额度或 0）；管理员可充值/调整。
- 额度来源：充值、套餐周期发放、管理员调整、退款；每个来源写一条账本流水，附 `idempotency_key`。

### 3.2 账本（append-only）

`billing_ledger` 只追加不更新，记录：

```text
id, account_id, tenant_id, sub, entry_type, amount_credits,
balance_after_available, balance_after_frozen,
ref_type, ref_id, idempotency_key, trace_id, reason, created_at
```

- `entry_type`：`grant`（发放/充值）、`reserve`（冻结）、`release`（释放）、`settle`（结算，可能补扣或退差）、`adjust`（管理员调整）、`refund`。
- `idempotency_key` 唯一约束：预约用 `reserve:{job_id}`，结算用 `settle:{job_id}`，释放用 `release:{job_id}`，防止重试/重放重复扣费。
- 余额变更与流水写在同一 SQLite 事务（或数据库事务）内，使用条件更新防止并发超扣：

```sql
UPDATE billing_accounts
SET available_credits = available_credits - :amount,
    frozen_credits = frozen_credits + :amount
WHERE account_id = :id AND status = 'active' AND available_credits >= :amount;
```

### 3.3 预约/结算状态机

```text
job queued ──reserve(estimated)──▶ reserved
   │ 最终成功                         │ 最终失败/取消
   ▼                                 ▼
settle(actual, 多退少补)            release(全额解冻)
   │                                 │
   └──────── settled                 └──────── released
（重试过程中保持 reserved，不重复预约/扣费）
```

1. **入队前**：根据文稿字符数计算预估费用（建议预留安全系数或按上限），校验账户状态与 `available_credits`，执行 `reserve`；失败返回 `402 Payment Required`（余额不足）或 `429`（超日限额/限流）。
2. **任务执行**：实际朗读文本确定后记录 `actual_chars` 与 `provider/model/voice` 到任务字段/用量事件。
3. **最终成功**：按实际费用 `settle`：多退少补；更新冻结为 0/差额；写流水。
4. **最终失败 / 超过最大重试 / 用户取消 / 服务崩溃校正**：`release` 全额释放冻结；不扣费。重试仅消耗计算资源，不重复计费。
5. **服务重启残留**：`fail_stale_running` 校正任务失败时，如存在未结算预约需执行释放（后台巡检补偿）。

## 4. 数据表草案

- `billing_accounts(account_id PK, tenant_id, sub, available_credits, frozen_credits, daily_limit, status, updated_at)`
- `billing_reservations(job_id PK, account_id, estimated_credits, reserved_credits, actual_credits, status [reserved|settled|released], provider, voice_id, chars_estimated, chars_actual, created_at, settled_at)`
- `billing_ledger(id PK, account_id, entry_type, amount_credits, ... , idempotency_key UNIQUE, trace_id, created_at)`
- `pricing_rules(id, provider, model, voice_tier, unit_credits_per_1k_chars, effective_from, effective_to, active)`
- `usage_events(id, job_id, sub, tenant_id, provider, model, voice_id, chars, audio_seconds, status, trace_id, created_at)`（对账与成本分析；可异步落库）
- `billing_daily_usage(account_id, date, reserved_credits, settled_credits, job_count)`（限额快速校验）

首期可与 `episodes.db` 同库 SQLite（单进程 worker）落地，后续迁移到独立计费服务/数据库。

## 5. 定价参考框架（数值均可配置，不代表供应商实际报价）

| provider | 计价说明 | 内部单价示例（credits/千字） | 备注 |
|----------|----------|------------------------------|------|
| mock | 测试不计费 | 0 | 仅测试环境 |
| edge | 公开合成音，成本低/无直接 API 费用 | 1 | 主要免费/基础套餐 |
| qwen | 第三方按量计费 | 5–15 | 按模型/复刻音色系数调整 |
| cosyvoice | 自托管 GPU 成本 | 3–10 + GPU 分钟兜底 | 按并发/时长配置 |

- 充值换算：`1 元 = N credits`（可配置）；套餐给折扣系数；展示层同时给出预计字符数/费用。
- `preview`：免费但限频；语音设计/复刻：按次独立定价（如 200 credits/次）。

## 6. 与现有代码的集成点

1. **鉴权主体**：统一登录后从令牌取 `sub/tenant/session_id/risk_level`；过渡期共享令牌可映射为单一 `tenant=default` 或服务账号主体。
2. **入队**：`app/services/jobs.py::enqueue_produce`（或 API 层）在 `job_store.create_job` 前调用 `billing.reserve_for_job(...)`；需把 `sub/tenant_id` 写入任务表（新增列或独立预约表关联），并将预估值持久化。
3. **执行**：`_run_job` 成功后调用 `billing.settle_job(job_id, actual_chars=...)`；`_handle_job_failure` 最终 `mark_failed` 时调用 `billing.release_job(job_id)`；重试分支不触碰计费。
4. **补偿**：`fail_stale_running` / 启动巡检把长期 `reserved` 且任务已终态的记录自动结算或释放。
5. **接口**：
   - `GET /api/billing/summary`（余额、冻结、日用量、当前定价）
   - `GET /api/billing/ledger?limit=&offset=`
   - `POST /api/billing/reservations/estimate`（入队前试算，避免前端预估不一致）
   - 管理端：`POST /api/admin/billing/adjust`（需管理员 scope，带原因与审计）
6. **错误处理**：余额不足返回 `402` + `{detail, required_credits, available_credits, trace_id}`；超限返回 `429`；前端展示明确提示与充值入口（后续）。
7. **导出/试听**：配额扣减只在合成结算，打包/试听不扣 credits，但受速率限制保护。

## 7. 防刷与成本保护

- **前置限额**：单任务最大字符数、单用户并发 queued/running 任务数（如 5）、批量入队批次上限、单日字符/点数上限。
- **接口限流**：按 `sub/tenant/ip/session` 令牌桶；`/api/preview`、`/api/produce*`、`/api/books/import` 独立更严桶；登录中心心跳携带 `risk_level`，`L1+` 自动降低限额/要求二次验证。
- **异常检测**：短时间大量新任务、频繁切换 IP/设备、失败率异常、预览刷量、批量脚本特征；触发冻结预约、只读或转人工审核。
- **幂等与防重放**：入队支持客户端 `Idempotency-Key`；计费流水 `idempotency_key` 唯一；任务重试不重复扣费。
- **成本护栏**：为付费供应商设全局日预算与熔断（超额时仅允许 edge/mock 或拒绝），防止密钥泄露/刷量造成大额账单。

## 8. 对账、审计与运营

- 每日离线对账：供应商账单/用量 vs `usage_events` vs `billing_ledger` 汇总；差异生成告警工单。
- 所有管理员调账、定价变更写审计日志（操作者、原因、前后值、`trace_id`）。
- 指标：日任务数、字符数、各 provider 用量与成本、预约/结算/释放量、余额不足失败数、异常限流数、失败重试损耗。
- 数据保留与隐私：账本与用量日志长期留存；正文不入计费表（只存字符数/摘要与任务引用）。

## 9. 实施阶段

1. **Phase 0：只计量不拦**（低风险）
   - 在 `produce_episode`/任务完成时记录 `usage_events`（provider、chars、时长、job_id、trace_id），新增估算接口；不改变放行逻辑。
   - 用于校准字符统计口径与成本基线。
2. **Phase 1：额度与冻结/结算**
   - 建账户/预约/账本表，接入 `enqueue_produce` 预约与 `_run_job` 结算/释放；余额不足返回 402；管理端手动发放额度。
   - 对内部 IP 免费额度或按团队预算控制。
3. **Phase 2：登录中心与限流联动**
   - 统一 `sub/tenant` 主体；心跳携带额度/风控；细粒度限流、并发上限、每日限额；preview 限额。
4. **Phase 3：充值与账单**
   - 套餐、充值渠道、账单/发票导出、退款；成本告警与预算熔断。
5. **Phase 4：独立计费服务**
   - 多实例/高并发时从 SQLite 迁移到独立服务与事务数据库；保持现有幂等键与账本语义不变。

### 验收要点

- 同一任务重试 3 次仍最终失败：只产生一次预约与一次全额释放，账户余额不变。
- 并发入队超过余额时，条件更新保证不出现负余额。
- 成功结算按实际字符多退少补，账本可按 `job_id/trace_id` 完整追溯。
- 服务重启导致 running 残留后，预约能被巡检正确释放/结算，不挂死。
- 余额不足/日限额/风控等级生效时，昂贵操作被拦截且返回统一错误码与 `trace_id`。
