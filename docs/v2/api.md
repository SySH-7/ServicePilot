# ServicePilot V2 接口与安全边界

可运行接口定义以 FastAPI 的 [OpenAPI](http://127.0.0.1:8130/docs) 为准。工单、账户和模型的租户范围都来自服务端会话。通用分页返回 `items,total,page,page_size`，单项接口直接返回视图。包含口令或 Key 的请求校验错误省略原始输入。

## 工单、人员与客户门户

| 操作 | HTTP |
| --- | --- |
| 员工登录与注销 | `POST /api/login` · `GET /api/me` · `POST /api/logout` |
| 客户注册、登录和注销 | `POST /api/portal/register` · `POST /api/portal/login` · `GET /api/portal/me` · `POST /api/portal/logout` |
| 客户工单与追问 | `GET/POST /api/portal/tickets` · `GET /api/portal/tickets/{id}` · `POST /api/portal/tickets/{id}/messages` |
| 客户确认 | `POST /api/portal/tickets/{id}/confirm` |
| 客服队列 | `GET /api/v2/tickets` 结合 `q,status,priority,assignee_id,label,page,page_size` |
| 客服创建或更新 | `POST /api/v2/tickets` · `GET/PATCH /api/v2/tickets/{id}` |
| 审核正式回复及内部备注 | `POST /api/v2/tickets/{id}/messages` |
| 新建人工业务提案 | `POST /api/v2/tickets/{id}/operations` · `Idempotency-Key` |
| 队列、提交审核和决定 | `GET /api/v2/approvals` · `POST /api/v2/approvals/{id}/submit` · `POST /api/v2/approvals/{id}/decision` |

客户只接收本人公共消息投影。员工及客户分别使用会话 Cookie。告知客户的执行通知由已提交的业务结果生成。客服仍需正式发送答复，客户确认后才可以归档。审批失败或作废不会改变续费、退款余额或客户会话数据。

## Agent 运行与模型

| 操作 | HTTP |
| --- | --- |
| 请求运行 | `POST /api/v2/tickets/{id}/runs` · `Idempotency-Key` |
| 列表、记录与历史 | `GET /api/v2/runs` · `GET /api/v2/runs/{id}` · `GET /api/v2/runs/{id}/timeline` |
| SSE 回放、恢复与追加 | `GET /api/v2/runs/{id}/events` |
| 取消和带键的重试 | `POST /api/v2/runs/{id}/cancel` · `POST /api/v2/runs/{id}/retry` |
| 模型配置与独立管理权 | `GET/POST /api/v2/models` · `GET/PUT /api/v2/models/{id}` |
| 能力测试及启停 | `POST /api/v2/models/{id}/test` · `/activate` · `/deactivate` |

模型连接测试可能产生调用，须经管理员授权。运行先入队，启动后以 SSE 发送实际工具开始、结果、失败、草稿和提交等事件。流事件的 `id` 可用于 `Last-Event-ID` 或 URL 游标。客户端重新连接时读取同一运行。服务端保存有限历史输入及运行证据，展示工具参数和结果以及实际/估算消耗。

## 运营和租户管理

- `GET/POST /api/v2/knowledge`，`GET/PUT /api/v2/knowledge/{id}`，`POST /api/v2/knowledge/{id}/status`。编辑建立新版本时可以带 `expected_revision`。当前发布的旧版在新稿审批期间继续参与搜索，归档后下线。
- `GET/POST /api/v2/business/customers`，`GET /api/v2/business/customers/{id}`，`POST .../{id}/orders`，`PUT .../{id}/subscription`。订阅入口创建初始记录，后续变更通过审批。
- `GET /api/v2/admin/workspace`，`POST /api/v2/admin/workspaces`，`GET/POST /api/v2/admin/members`。
- `GET /api/v2/admin/overview` 为实际行聚合，超时口径为创建超过 24 小时且开放或待客服。运行成功率按全部结束状态计算。无样本保留空值。
- `GET /api/v2/admin/audit?q=...` 可查本租户内工单与工作区审计，附来源、时间、角色和结果。

历史 V1 仍有同租户只读 GET 壳供迁移核对。生产应用未挂载旧写接口。
