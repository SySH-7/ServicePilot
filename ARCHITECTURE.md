# ServicePilot V2 架构

```mermaid
flowchart LR
  Portal[客户门户] --> Public[独立客户会话和公开消息投影]
  Staff[客服和主管] --> StaffAPI[工作台 API 和人员会话]
  Public --> Ticket[工单与客户消息]
  StaffAPI --> Ticket
  StaffAPI --> Queue[MySQL 持久任务与事件]
  StaffAPI --> Operations[审批与执行]
  StaffAPI --> Catalog[版本知识与业务资料]
  Queue --> Worker[受控后台执行器]
  Worker --> Gateway[出网网关和 Provider]
  Worker --> Tools[类型化只读工具与提案草稿]
  Tools --> Ticket
  Tools --> Catalog
  Queue --> SSE[实时 SSE 与游标重放]
  SSE --> Staff
  Operations --> Ticket
  Operations --> DB[(MySQL 主库)]
  Catalog --> DB
  Ticket --> DB
  Queue --> DB
```

## 关系模型

```mermaid
erDiagram
  WORKSPACES ||--o{ STAFF : has
  STAFF ||--o{ LOGIN_SESSIONS : signs_in
  WORKSPACES ||--o{ CUSTOMERS : owns
  CUSTOMERS ||--o| CUSTOMER_CREDENTIALS : authenticates
  CUSTOMERS ||--o{ CUSTOMER_LOGIN_SESSIONS : signs_in
  CUSTOMERS ||--o{ ORDERS : purchases
  CUSTOMERS ||--o| SUBSCRIPTIONS : subscribes
  CUSTOMERS ||--o{ TICKETS : raises
  TICKETS ||--o{ MESSAGES : contains
  TICKETS ||--o{ REPLY_DRAFTS : reviews
  TICKETS ||--o{ RUNTIME_RUNS : executes
  RUNTIME_RUNS ||--o{ RUNTIME_EVENTS : emits
  WORKSPACES ||--o{ MODEL_CONFIGS : configures
  MODEL_CONFIGS o|--o{ RUNTIME_RUNS : powers
  TICKETS ||--o{ OPERATION_PROPOSALS : proposes
  OPERATION_PROPOSALS ||--o| OPERATION_EXECUTIONS : executes
  SUBSCRIPTIONS o|--o{ OPERATION_PROPOSALS : targets
  ORDERS o|--o{ OPERATION_PROPOSALS : targets
  OPERATION_EXECUTIONS ||--o| REFUNDS : produces
  ORDERS ||--o{ REFUNDS : accumulates
  WORKSPACES ||--o{ KNOWLEDGE_ARTICLES : publishes
  KNOWLEDGE_ARTICLES ||--o{ KNOWLEDGE_VERSIONS : versions
  TICKETS ||--o{ AUDIT_EVENTS : records
  WORKSPACES ||--o{ WORKSPACE_EVENTS : records
```

证据快照与历史草稿嵌在运行事件、回复草稿和操作提案中，包含文档版本、文字和位置。旧版 `runs`、`approvals`、`evidence` 保留历史记录。关联的 V1 待审操作迁为失效，重新收集当下条件后才能提交新的 V2 提案。

## 核心流程

```mermaid
flowchart TD
  Request["客户消息更新会话版本"] --> Analyze["客服启动 Agent 运行"]
  Analyze --> Tool["模型与只读工具反复交互"]
  Tool --> Clarify["需要补充时，客服审核后发送澄清"]
  Clarify --> Request
  Tool --> Draft["形成回复或操作草稿"]
  Draft --> Submit["客服审核并提交操作"]
  Submit --> Review["独立审批"]
  Review -->|批准且目标版本有效| Execute["事务内执行业务、写审计和客户通知"]
  Review -->|拒绝或失效| Staff["人工继续处理"]
  Execute --> Reply["客服正式回复"]
  Draft --> Reply
  Staff --> Reply
  Reply --> Confirm["客户确认解决"]
  Confirm --> Archive["客服归档，统计与审计可查"]
  Confirm -->|继续反馈| Request
```

## 事务边界

模型调用前将工作上下文读入内存，并结束读事务。Worker 对每笔任务使用租约，事件按短事务提交，SSE 能回放和等待新事件。客户补充使旧的业务依据失效，最终落草稿前再次核对会话版本。运行不会未经许可直接发送正式回复或者执行业务变更。

审批以工单、提案、业务目标为锁顺序。数据库记录包含幂等键、期望版本、前后值和执行结果。客户确认属于工单生命周期，业务批准和执行属于其他状态。

详见 [框架取舍](docs/v2/adr/001-runtime-and-business-boundaries.md)。
