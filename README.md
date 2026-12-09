# ServicePilot V2

面向软件服务团队的客服和受控业务处理工作台。客户可发问、补充并确认解决。客服用知识和账户工具起草处理建议、审核后发送，主管独立审批合成退款或订阅续费更改。运行、消息、风险决定及结果均可回查。

## 在本机运行

本机具备 Python 3.11–3.14、uv、Node.js 24、pnpm 11 和 MySQL 8.4 时可启动。使用 macOS 官方 MySQL 二进制的开发机可直接运行：

```bash
./scripts/demo-v2.sh
```

打开 [ServicePilot](http://127.0.0.1:8130/) 或 [OpenAPI](http://127.0.0.1:8130/docs)。以上命令使用单独的项目演示库。账号均为合成数据，密码为 `PilotDemo!2026`。

| 角色 | 演示账号 |
| --- | --- |
| 客户 | `lin.yao@customer.demo`，工作区 `beichen` |
| 客服 | `agent@servicepilot.demo` |
| 主管与示例模型管理 | `reviewer@servicepilot.demo` |

从客户门户发起咨询，在客服队列找到该工单。若当前没有激活模型，工作台会标注规则模式。可从知识库发布政策，或者由授权主管向模型设置接入受信任的兼容服务。配置模型须有对应服务的使用授权。

## 项目文档

- [V2 需求与验收](SPEC.md) · [架构、ER 图和流程](ARCHITECTURE.md) · [路线图](ROADMAP.md)
- [本地、Docker、升级与备份](docs/v2/deployment.md) · [接口与安全边界](docs/v2/api.md)
- [验收记录、截图与保留缺口](docs/v2/verification.md) · [真实 V1 缺陷记录](docs/v2/evidence/v1-baseline.txt)
- [开源源码调研](docs/v2/research.md) · [三套界面探索](docs/v2/design.md) · [V2 过程](docs/process/v2.md)
- [实际代码学习、简历与技术追问](docs/v2/career.md)

V1 源码由 Git 提交 `22b96c8` 保留，历史课程答辩稿仍在 [docs/defense](docs/defense/)。
