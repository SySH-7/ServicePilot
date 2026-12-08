# ServicePilot

面向软件企业客服和主管的用户服务工作台。客服收到咨询后，Agent 查询账户、订单、订阅和知识库。主管可以展开证据、核对变更预览，再决定是否暂停合成订阅的自动续费。

单体 API 使用 Python、FastAPI、SQLAlchemy、Alembic 和 MySQL。React 界面通过 SSE 接收执行步骤与答复，并回读已经入库的工单详情。

## 本地演示

需要 Python 3.11–3.14、uv、Node.js 22.13 或更新版本、pnpm 11，以及 MySQL 8.4。如果本机已有官方 macOS MySQL 二进制，可直接启动项目专用实例。

```bash
./scripts/bootstrap.sh --demo
./scripts/serve.sh
```

打开 [工作台](http://127.0.0.1:8123/) 或 [接口文档](http://127.0.0.1:8123/docs)。登录界面有演示账户入口。客服和主管的密码均为 `PilotDemo!2026`。

| 身份 | 邮箱 | 权限 |
| --- | --- | --- |
| 客服 | `agent@servicepilot.demo` | 查工单、录入问题、执行只读查询、流转工单 |
| 主管 | `reviewer@servicepilot.demo` | 客服权限与审批决策 |

首次验收从待审批工单开始，展开 Agent 工具详情和引用，对比续费变更前后。随后新建工单提交新的咨询，观察运行过程和刷新后的会话。演示种子可以重复导入，避免覆盖已有工单的审批结果。

自备 MySQL 的配置、开发服务和部署边界见[运行与部署](docs/deployment.md)。

## 文档

| 交付 | 位置 |
| --- | --- |
| 课程需求与范围 | [SPEC](SPEC.md) · [协作约定](AGENTS.md) |
| 架构、ER 与业务流程 | [架构与数据模型](docs/architecture.md) |
| HTTP 与 SSE | [接口文档](docs/api.md) |
| 测试与证据 | [验收报告](docs/verification.md) · [过程记录](docs/process/engineering.md) · [工具与配置](docs/process/tooling.md) |
| 开源与产品取舍 | [源码调研与复用边界](docs/research.md) · [第三方说明](THIRD_PARTY_NOTICES.md) |
| 课程答辩 | [答辩演示文稿](docs/defense/ServicePilot-答辩.pptx) · [讲稿与演示提纲](docs/defense.md) |
| 求职与学习 | [简历、学习路线和技术面试](docs/career.md) |

默认模式离线运行。所有客户、文档、订单与订阅均是合成样本。演示实例绑定本机地址。
