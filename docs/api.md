# API 约定

演示服务提供 [OpenAPI 界面](http://127.0.0.1:8123/docs) 和 [OpenAPI JSON](http://127.0.0.1:8123/openapi.json)。接口使用 JSON 和同源 Cookie。时间字段以 UTC ISO 8601 返回。金额字段 `amount_cents` 按最小货币单位保存，币种另传。

| 方法 | 路径 | 请求或返回 |
| --- | --- | --- |
| GET | `/api/health` | 数据库就绪状态与方言 |
| POST | `/api/login` | `email`、`password`。设置 HttpOnly Cookie 并返回人员视图 |
| GET | `/api/me` | 当前人员、角色、工作区 |
| POST | `/api/logout` | 吊销服务端会话，清除 Cookie，返回 204 |
| GET | `/api/customers` | 当前工作区的客户，用于创建工单 |
| GET | `/api/kb` | 当前工作区的知识文档 |
| GET | `/api/tickets` | 当前工作区最近更新的 200 条工单摘要 |
| POST | `/api/tickets` | `customer_id`、`title`、`body`、可选 `priority`。返回 201 和详情 |
| GET | `/api/tickets/{id}` | 会话、业务上下文、运行历史、记录和审核 |
| POST | `/api/tickets/{id}/transition` | `status`，返回工单详情 |
| POST | `/api/tickets/{id}/runs` | `question`，可选请求头 `Idempotency-Key`。返回 SSE |
| POST | `/api/approvals/{id}/decision` | `decision` 为 `approve` 或 `reject`，`reason` 必填，限审批员 |

## 执行流和重试

请求使用 `POST` 提交 JSON，浏览器读取 `fetch` 的响应流。服务端保存运行及关联状态后发送事件。流按顺序输出：

| 事件 | 数据 |
| --- | --- |
| `run_started` | 工单 ID、运行 ID、`rules` 或 `model` |
| `tool` | 已保存的工具步骤，含输入、输出、状态、失败摘要及执行耗时 |
| `delta` | 答复文本的分片 |
| `completed` | 工单 ID、运行 ID 与运行结果，读工具失败时状态可为 `failed` |

答复分片来自已保存的文本。只读工具失败时工单会留痕并进入人工处理状态。未收到最后一帧时，可以重新打开工单。使用相同身份、同键和相同问题重试，将重放已有运行。同键但问题或发起人不同会返回 409。

## 状态与异常

- `open` 可以转人工或结单。`needs_human` 可以重新打开或结单。`resolved` 可以重新打开。
- `pending_approval` 需要审批决策。已通过的示例动作会结单。拒绝或证据版本过期会转人工。
- 相同结果和理由的审批重试会读取已保存结果。冲突决策返回 409。若目标版本过期，响应详情中审批状态是 `stale`，续费字段不会被本次审批覆盖。
- 401 表示无有效会话，403 表示人员没有审批权限。目标不存在或在另一工作区时返回 404。422 表示输入校验失败。数据库不可用时返回 503。

## 命令行最短复现

```bash
cookie_jar=$(mktemp)
base='http://127.0.0.1:8123'
curl -fsS -c "$cookie_jar" -H 'Content-Type: application/json' \
  -d '{"email":"reviewer@servicepilot.demo","password":"PilotDemo!2026"}' "$base/api/login"
curl -fsS -b "$cookie_jar" "$base/api/tickets"
curl -fsS -b "$cookie_jar" -X POST "$base/api/logout"
rm -f "$cookie_jar"
```
