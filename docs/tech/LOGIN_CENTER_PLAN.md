# 统一登录中心与跨工程信任 / 心跳防刷规划

> 状态：规划稿（本轮已先落地迁移期轻量鉴权；统一登录中心后续实现）  
> 适用范围：virtual-ip 与后续共享登录态的其他内部工程  
> 关联实现：`app/auth.py`、`app/main.py`（`/api/auth/*`、鉴权中间件）

## 1. 目标与非目标

### 目标

- 统一账号登录（支持密码/验证码/企业 SSO/MFA 扩展），一次登录，多工程互信。
- 其他工程**本地可验证**登录结果（短时效令牌 + 公钥验签），避免每个请求回源登录中心。
- 登录中心掌握会话生命周期：续期、登出、封禁、异地/异常风控、互踢。
- 通过**心跳 + 使用信号**识别和拦截被刷：高频接口、异常并发、多设备并发、脚本刷量。
- 与音频合成计费打通：登录中心提供稳定 `subject`（用户/租户）与风控等级，计费服务按 `subject` 扣减/限额。
- 全链路带 `traceId`，登录、心跳、风控、扣费可审计追踪。

### 非目标（首期）

- 不自建短信/邮件通道（可接企业已有通道）。
- 不在 virtual-ip 内实现复杂权限后台（资源权限仍由各业务工程按 `subject`/租户判断）。
- 不做第三方 OAuth 开放平台；仅服务内部工程。

## 2. 当前过渡期实现（已落地）

统一登录中心落地前，virtual-ip 先用共享令牌保证接口不裸露：

- 配置 `API_AUTH_TOKEN` 后自动开启鉴权；`API_AUTH_REQUIRED=1` 且未配令牌时**失败关闭**（受保护接口返回 503）。
- 支持两种凭证：
  - 服务/脚本：`X-API-Key: <token>` 或 `Authorization: Bearer <token>`。
  - 浏览器：`POST /api/auth/login` 校验令牌后下发 `HttpOnly + SameSite=Lax` 的 HMAC 签名会话 Cookie（默认 7 天，可配 `API_AUTH_COOKIE_TTL_SECONDS`）。
- 受保护范围：`/api/*`（`/api/health`、`/api/auth/status|login|logout` 公开）以及启用的 `/docs`、`/redoc`、`/openapi.json`。
- Cookie 认证的写请求校验 `Origin/Referer` 与 `Host` 一致，防 CSRF；登录失败按客户端 IP 限速（5 分钟 10 次）。
- 未认证访问 `/api/health` 只返回 `status/version`；认证后才返回能力/任务摘要，且不暴露内部地址、参考音频路径，也不做远程探活。
- `ENABLE_DOCS=0` 可关闭 Swagger/OpenAPI。

**局限**：所有调用方共享一个令牌，没有用户身份、租户、设备维度、会话吊销、心跳与精细限流；因此必须由统一登录中心替换。

## 3. 总体架构

```text
┌─────────────┐   1. 登录/续期/登出   ┌──────────────────────────┐
│  浏览器/客户端 │ ◀──────────────────▶ │      Auth Center         │
└──────┬──────┘                        │ 登录、MFA、会话、风控     │
       │ 2. Authorization Code + PKCE  │ JWKS、introspect、吊销    │
       ▼                               │ 心跳、限额信号、审计       │
┌──────────────────┐  3. 换取短令牌     └──────────┬───────────────┘
│ 业务工程 A/B/C    │ ◀───────────────────────────┘
│ (virtual-ip 等)  │  4. 本地验签 JWT（JWKS 缓存）
│ AuthVerifier     ├──5. 聚合心跳/使用摘要──▶ Auth Center
│ BillingClient    ├──6. 预约/结算──────────▶ Billing Service
└──────────────────┘
```

- **登录中心**：唯一发证方；维护会话、刷新令牌、公钥集、风险状态、心跳与吊销表。
- **业务工程**：只做资源服务。通过统一 SDK/中间件本地验签访问令牌，按需调用中心的心跳/内省接口；不共享对称密钥。
- **计费服务**（可与中心同进程或独立服务）：按 `subject` 管理额度/账本；业务工程在昂贵操作前预约、成功后结算（详见 `AUDIO_BILLING_PLAN.md`）。

## 4. 登录与跨工程信任流程

推荐采用标准 **OIDC Authorization Code + PKCE**，每个业务工程在登录中心注册 `client_id` 与回调地址白名单。

1. 用户访问工程 A，未登录 → 跳转登录中心 `/authorize?client_id=virtual-ip&redirect_uri=...&state=...&code_challenge=...`。
2. 登录中心完成登录（可 MFA）→ 重定向回工程 A，携带一次性 `code` 与 `state`。
3. 工程 A 后端用 `code + code_verifier` 调 `/oauth/token` 换取：
   - `access_token`：JWT，短时效（建议 10–15 分钟），含 `iss/sub/aud/tenant/sid/jti/scope/risk_level/iat/exp`。
   - `refresh_token`：不透明随机串，绑定设备指纹与会话；仅存中心，浏览器侧放 `HttpOnly; Secure; SameSite=Lax` Cookie（父子域名同站可共享 SSO Cookie；跨站则各工程各自持有 refresh token 或走静默续期）。
4. 工程 A 设置自身会话 Cookie（可存 access_token 的引用或直接存短 JWT；推荐浏览器只拿 `HttpOnly` Cookie，由工程后端验签）。
5. 访问工程 B：
   - 若同一父域 SSO Cookie 可用：B 走静默 `/authorize?prompt=none` 获取 B 的 code/token；
   - 否则跳转中心完成一次 SSO 确认后回跳 B。由此实现“中心登录一次，其他工程信任登录结果”。

### 本地验签规则（所有工程一致）

- 算法固定为 `EdDSA`（Ed25519）或 `RS256`，禁止 `none`/HS* 混用；公钥从 `/.well-known/jwks.json` 获取并缓存，按 `kid` 选钥，支持轮换与双钥灰度。
- 必验：签名、`iss`、`aud`（包含本工程 client_id）、`exp`、`iat`/`nbf`（允许 ≤60s 时钟偏差）、`jti`、`sid`、`sub`、`tenant`、`scope`。
- 本地缓存公钥与短时吊销快照（如 30–60 秒 TTL）；高风险接口可强制实时心跳/内省。
- 吊销/封禁：中心维护 `revoked_sid/jti` 列表；工程通过心跳响应或短 TTL 吊销快照获知，必要时对敏感操作实时调用 `/auth/introspect`。
- 业务工程只信任中心签发的令牌；禁止工程之间互发/透传登录 Cookie 或共享对称密钥。

## 5. 心跳与防刷设计

### 5.1 为什么需要心跳

JWT 本地验签免除了每请求回源，但会带来“令牌未过期但会话已被封禁/登出/异地登录/超额”的窗口。心跳用于：

1. **会话活性**：滑动空闲超时（如 30 分钟）与绝对超时（如 12 小时/7 天）。
2. **状态同步**：拉取会话状态（active / revoked / risk_challenge / quota_exceeded）与吊销快照。
3. **防刷聚合信号**：按会话汇总各工程的请求量、昂贵操作次数、失败率、设备/IP 变化，供风控判定。
4. **计费协同**：同步剩余额度/冻结态与 `risk_level`，决定是否放行高成本任务。

### 5.2 心跳协议

- **谁发**：优先由业务工程后端发起（不暴露中心地址给前端，避免绕过与跨域问题）；浏览器前端也可仅在需要刷新静默会话时经 BFF 触发。
- **粒度**：按活跃会话聚合，不是每个 HTTP 请求都发。默认 60 秒一次；仅在会话有活动时发送，空闲会话停止心跳直至自然过期。
- **请求**：

```http
POST /auth/session/heartbeat
Authorization: Bearer <service-token 或 mTLS>
Content-Type: application/json

{
  "sid": "sess_xxx",
  "sub": "user_123",
  "tenant": "team_a",
  "access_jti": "jti_xxx",
  "client_id": "virtual-ip",
  "trace_id": "req-trace-id",
  "window_sec": 60,
  "signals": {
    "requests": 42,
    "expensive_ops": {"produce_jobs": 3, "preview": 8, "exports": 2},
    "errors": 1,
    "unique_ips": 1,
    "client_version": "web-1.4.0",
    "device_id": "dev_optional_hash"
  },
  "ts": 1760000000,
  "nonce": "random"
}
```

- **响应**：

```json
{
  "session_status": "active",
  "risk_level": "L0",
  "next_heartbeat_sec": 60,
  "access_ttl_sec": 600,
  "renew_allowed": true,
  "revoked_jti": [],
  "quota": {"remaining_chars": 50000, "limit_per_min": 20000},
  "server_ts": 1760000001,
  "trace_id": "req-trace-id"
}
```

- **失败策略**：
  - 心跳超时/5xx：进入宽限期（建议 2 个心跳周期），期间按已有令牌验签放行普通读请求，暂停或拒绝高成本写操作；宽限期后要求重新登录/重新心跳。
  - 明确返回 `revoked/risk_challenge`：立即拒绝后续请求并清理本地会话，引导重新认证/二次验证。
  - 心跳请求必须防重放：`nonce + ts` 短期窗口、服务身份 mTLS 或服务令牌；`trace_id` 贯通日志。

### 5.3 防被刷分层

| 层级 | 手段 |
|------|------|
| 登录前 | 登录限速、验证码/MFA、异常 IP 风险评分、撞库检测 |
| 登录时 | 一次性 code + PKCE、state/nonce 校验、设备绑定、并发会话上限（如 3 台） |
| 会话中 | 短 access TTL + refresh 轮转（检测重放后整会话吊销）、心跳活性、异地/换设备触发 step-up |
| 接口层 | 按 `sub/tenant/ip/session` 多维令牌桶；昂贵接口单独桶；并发任务数上限；预览接口限频 |
| 计费层 | 预约/冻结额度，超额返回 402/429；结算对账；异常用量告警 |
| 响应策略 | 命中风控可降级为只读、要求二次验证、临时封禁；返回统一错误码并带 `trace_id` |

建议风险等级：

- `L0`：正常，全部放行。
- `L1`：轻度异常（请求突增/新设备）→ 收紧速率、要求短时二次验证。
- `L2`：明显异常（多 IP 并发/脚本特征）→ 禁止高成本操作、限流、强制重新登录。
- `L3`：确认滥用 → 立即吊销会话/封禁账号，通知计费冻结。

## 6. 中心核心接口与数据模型

### 接口清单

| 方法 | 路径 | 说明 |
|------|------|------|
| `GET` | `/.well-known/openid-configuration` | OIDC 发现 |
| `GET` | `/.well-known/jwks.json` | 验签公钥集（含 `kid`） |
| `GET` | `/authorize` | 登录/同意/静默续期 |
| `POST` | `/oauth/token` | code 换 token、refresh 轮转 |
| `POST` | `/auth/introspect` | 实时内省（高敏感/兜底） |
| `POST` | `/auth/session/heartbeat` | 心跳与风控/额度同步 |
| `POST` | `/auth/logout` | 删除中心会话并加入吊销集 |
| `POST` | `/auth/revoke` | 管理员/风控吊销会话 |
| `GET` | `/auth/session` | 查询当前会话/设备列表 |

### 核心表

- `users(id, status, tenant_id, mfa_state, created_at, ...)`
- `clients(client_id, name, redirect_uris, scopes, secret_hash, status)`
- `sessions(sid, user_id, tenant_id, device_hash, ip_first, ip_last, created_at, last_seen_at, idle_expire_at, absolute_expire_at, status, risk_level, revoked_reason)`
- `refresh_tokens(token_hash, sid, rotated_from, expires_at, used_at, status)`
- `signing_keys(kid, alg, public_key, private_key_ref, status, not_before, not_after)`（私钥放 KMS/密钥服务，不入库明文）
- `heartbeats(sid, client_id, ts, window_sec, signals_json, trace_id)`
- `revocations(sid/jti, reason, expires_at)`
- `audit_logs(actor, action, target, trace_id, ip, result, created_at)`

## 7. 与 virtual-ip 的集成方案

1. 抽象鉴权接口：`app/auth.py` 拆为 `AuthVerifier`（策略：`local` | `center` | `hybrid`）+ 现有 `local` 实现保持 CLI/脚本可用。
2. 中间件：`hybrid` 模式下优先验中心 JWT（本地 JWKS），服务账号继续用 `X-API-Key`（映射为 `sub=service:...` 并限制 scope）。
3. 路由授权：
   - `GET` 类普通接口：有效会话 + 心跳未过期即可。
   - 昂贵写接口（`/api/produce`、`/api/jobs/produce*`、`/api/uploads`、`/api/books/import`、`/api/preview`、`/api/audio/merged.mp3`）：要求 `risk_level <= L1`、心跳新鲜、计费预约成功。
   - 管理类：`scope=admin` 或指定角色。
4. 心跳：virtual-ip 后端按会话聚合本进程窗口信号（可先内存 + 定时刷中心；多实例需汇总或由网关聚合），每 60 秒上报；响应更新本地会话风控缓存与吊销集。
5. 现有前端 `auth.js`：过渡期用 token 登录；中心接入后改为跳转 `/authorize` + 回调落 Cookie，页面无需感知 token。
6. 环境变量规划：`AUTH_MODE=local|center|hybrid`、`AUTH_CENTER_URL`、`AUTH_CLIENT_ID`、`AUTH_CLIENT_SECRET_REF`、`AUTH_AUDIENCE`、`AUTH_JWKS_CACHE_TTL`、`AUTH_HEARTBEAT_INTERVAL`、`AUTH_REQUIRED_SCOPES`。密钥只放密钥管理/环境注入，不入库不入日志。

## 8. 迁移与验收

### 阶段

- **P0（已完成）**：迁移期共享令牌 + Cookie + CSRF + 安全头 + 路径/上传加固。
- **P1**：登录中心 MVP（账号/密码+MFA、OIDC code+PKCE、JWKS、会话表、登出/吊销）；virtual-ip 支持 `AUTH_MODE=hybrid` 双栈验证。
- **P2**：心跳、风险等级、限流、设备/并发会话管理；敏感接口强制心跳新鲜；接入计费预约。
- **P3**：下线浏览器 token 输入与共享静态令牌（保留服务账号密钥轮换机制）；全链路压测与演练。

### 验收要点

- 伪造/过期/错 `aud`/错签名/`alg=none` 令牌全部拒绝。
- 中心吊销会话后，敏感操作在 ≤1 个心跳周期（或实时内省）内被拒绝；普通请求不超过约定期限。
- 同一账号多 IP/多设备突发刷量触发限流与 step-up；计费额度冻结生效。
- 心跳中心不可用时的宽限与降级行为符合预期，不导致全站误杀或无限放行。
- 审计日志可按 `trace_id/sid/sub` 串起登录、心跳、风控、业务操作与计费流水。
- 登录中心密钥轮换支持双 key 平滑切换，回滚方案可一键切回 `AUTH_MODE=local`。
