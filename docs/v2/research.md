# V2 开源源码调研与实现边界

V1 的 Chatwoot、Zammad 和 LangGraph 固定提交、关键流程与许可证见[既有调研](../research.md)。V2 加查模型网关的流资源边界和追踪记录的消耗字段。固定代码位置均于 2026-12-08 通过 GitHub API 和原始文件核验。

| 源 | 实际阅读 | 对本项目的启发 |
| --- | --- | --- |
| LiteLLM `f2da294` | 查看 `max_parallel_requests_limit`、`enter_deployment_slot`、`hold_slot_until_closed`，并追踪槽位在响应仍流式读取时的持有、关闭和释放规则 | 并发配额覆盖整个模型响应生命周期。ServicePilot 在自有 Provider 适配器与任务执行中明确流终止、取消和有限重试，规模暂定为本地单进程。 [固定源码](https://github.com/BerriAI/litellm/blob/f2da2943b1187eef8654ed128baad7c9bf693feb/litellm/router_rust/invoke/slots.py#L45-L134) |
| Langfuse `8fe9c0a` | 阅读观测记录转换中 `usage_details`、`cost_details` 的空值处理及提供方字段的独立投影 | 区分提供方已回传 Token、内部估算的预算计数和实际费用。缺数据保持为空，统计按真实终态分母计算。 [固定源码](https://github.com/langfuse/langfuse/blob/8fe9c0afccd06463645a9f63cc36702693e09a6c/packages/shared/src/server/repositories/observations_converters.ts#L176-L285) |
| Chatwoot、Zammad、LangGraph | 复用已读的工单锁定、责任归属、可还原历史及中断后持久化思路 | 新一轮落实为独立客服草稿、主管审批、业务快照和 MySQL 租约。 [V1 源码记录](../research.md) |

两个上游的根许可证都区分了开放核心和独立授权的企业目录。ServicePilot 独立实现业务流程、类型化工具、出网策略、事件持久化与页面，未移植上游源码或素材。基础框架和依赖见锁文件与[第三方许可](../../THIRD_PARTY_NOTICES.md)。[LiteLLM 许可](https://github.com/BerriAI/litellm/blob/f2da2943b1187eef8654ed128baad7c9bf693feb/LICENSE) · [Langfuse 许可](https://github.com/langfuse/langfuse/blob/8fe9c0afccd06463645a9f63cc36702693e09a6c/LICENSE)

## 项目许可建议

若希望降低学生、个人和小团队复用门槛，MIT 是短文本许可选项。若希望同时明确贡献者专利授权、变更标记与 NOTICE 规则，可考虑 Apache 2.0。先由项目所有者决定，再发布选择后的 LICENSE 和贡献说明。[MIT 文本](https://opensource.org/license/mit) · [Apache 2.0 文本](https://www.apache.org/licenses/LICENSE-2.0)
