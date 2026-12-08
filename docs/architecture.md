# 架构与数据模型

## 系统架构

```mermaid
flowchart LR
  Staff["客服 / 主管"] --> UI["React 工作台<br/>队列 · 会话 · 执行详情"]
  UI <-->|同源 HTTP / SSE| API["FastAPI<br/>鉴权 · 校验 · 响应"]
  subgraph Monolith["ServicePilot 模块化单体"]
    API --> Cases["工单与审批服务"]
    API --> Runtime["Agent 运行服务"]
    Runtime --> Tools["知识、账户、订单、订阅读工具"]
    Runtime --> Cases
  end
  API --> SQL[("MySQL 8.4<br/>会话与租户关系")]
  Tools --> SQL
  Cases --> SQL
  Runtime --> SQL
```

浏览器负责输入、状态反馈和渲染。API 从会话确定人员身份、角色与工作区，再按工作区访问工单。运行模块组织读工具、引用和建议动作。审批服务持有唯一业务写入口，锁定行后复核目标与快照。MySQL 保存会话、当前状态和历史。

## 数据库 ER 图

```mermaid
erDiagram
  WORKSPACES ||--o{ STAFF : employees
  STAFF ||--o{ LOGIN_SESSIONS : authenticates
  WORKSPACES ||--o{ CUSTOMERS : owns
  WORKSPACES ||--o{ DOCUMENTS : scopes
  WORKSPACES ||--o{ TICKETS : scopes
  CUSTOMERS ||--o| SUBSCRIPTIONS : subscribes
  CUSTOMERS ||--o{ ORDERS : places
  CUSTOMERS ||--o{ TICKETS : raises
  TICKETS ||--o{ MESSAGES : contains
  TICKETS ||--o{ RUNS : executes
  STAFF ||--o{ RUNS : requests
  RUNS o|--o{ MESSAGES : produces
  RUNS ||--o{ TOOL_STEPS : records
  RUNS ||--o{ EVIDENCE : cites
  DOCUMENTS ||--o{ EVIDENCE : snapshots
  RUNS ||--o| APPROVALS : proposes
  TICKETS ||--o{ APPROVALS : tracks
  SUBSCRIPTIONS ||--o{ APPROVALS : targets
  STAFF o|--o{ APPROVALS : decides
  TICKETS ||--o{ AUDIT_EVENTS : records
  STAFF o|--o{ AUDIT_EVENTS : acts
```

| 数据 | 约束与用途 |
| --- | --- |
| `tickets` | 工作区内编号唯一。复合索引面向工作区下的状态队列与更新时间 |
| `runs` | 同工单的幂等键唯一。服务端据此识别重复执行请求 |
| `tool_steps` | 同次运行步号唯一。输入、输出、异常摘要和实际耗时单独保存 |
| `evidence` | 同次运行、同文档唯一。保存引用时的标题、段落和原文摘要 |
| `approvals` | 一次运行最多生成一条审批，目标订阅带预期版本和变更前后快照 |
| `subscriptions` | 客户和订阅的关联唯一，续费字段与版本在审批事务更新 |
| `audit_events` | 按工单读取相关历史，关联人员，可记录状态和业务字段变化 |
| `login_sessions` | 保存会话令牌摘要和过期时间 |

## 核心业务流程

```mermaid
flowchart TD
  Login["登录，确认角色和工作区"] --> Ticket["打开或创建工单"]
  Ticket --> Ask["录入客户问题"]
  Ask --> Plan["确定所需工具"]
  Plan --> Query["从当前工单上下文查询"]
  Query --> Save["落咨询、答复、工具、证据与审批建议"]
  Save --> SSE["通过 SSE 展示执行结果"]
  SSE --> Need{"有受控业务建议？"}
  Need -->|无| Human["客服继续处理或结单"]
  Need -->|有| Review["主管审阅证据和预览"]
  Review -->|拒绝| Reject["保存理由和审计并转人工"]
  Review -->|通过| Lock["锁工单、审批和目标订阅"]
  Lock --> Version{"订阅版本匹配？"}
  Version -->|否| Stale["记录失效，需重新调查"]
  Version -->|是| Write["同一事务更新订阅、审批、工单和审计"]
  Write --> Refresh["工作台回读数据库结果"]
  Stale --> Refresh
  Reject --> Refresh
```

审批锁遵循固定次序。重复决策读取已有结果，冲突决策返回错误。事务在响应前完成。数据库和 SSE 的边界使页面断线后仍能打开工单查询结果。
