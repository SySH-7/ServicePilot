# V2 验收与交付边界

## V1 和 V2 实测差异

| V1 基线现象 | V2 对应路径 |
| --- | --- |
| 重复扣费查询未读取订单，答复与工单状态不一致 | 离线降级会查询订单再交人工，LLM 可以根据订单、政策和澄清动态决定 |
| 两句口语化续费表达无提案 | 两句加入保守离线回归，并保留模型驱动的动态工具路径 |
| 审核员可以自行提议并批准 | 发起人和批准人分离，AI 草稿还需独立的客服提交 |
| 只有客户提问也能直接结单 | 正式回复、客户确认、归档有顺序约束 |
| 客户改意无法作废原记录 | 公开会话变化增加版本，旧提案和稿件作废或无法提交 |
| Agent 只有本次问题 | LLM 输入受限历史公共会话，并回传结果调整工具链 |
| SSE 回放已提交结果 | 任务运行期间逐步持久化事件，断开按游标继续 |
| 等外部响应期间锁住工单 | 模型请求在业务锁外，最后回读版本验证 |
| 资料和工单仅固定队列 | 真实服务端查询、组合过滤、分页和文档版本发布 |
| 只支持一个写操作 | 统一权限及执行入口，支持暂停、恢复续费和可退款余额约束 |

[实际基线结果](evidence/v1-baseline.txt) · [V1 复现脚本](../../tests/reproduce_v1.py)

## 验证类型

- 独立 MySQL 用例验证业务权限、事务、并发和持久化。原 V1 15 个用例保存在历史测试路由实例中。
- 42 个中文夹具分别关注规则路径、上下文传递及类型化参数边界，未从样本计算真实模型准确率。
- 模型兼容协议验证使用本机测试服务及合成资料。该环境无已授权真实模型凭据。
- 浏览器验收采用三套同数据设计与工作台迭代截图，结果见 [界面设计](design.md)。

## 结果与证据

`./scripts/test-v2.sh -v --tb=short` 连接实际 MySQL 8.4，在 Alembic `b2a31099c054` 下通过 **85 项**。其中 15 项为 V1 历史兼容、42 项为语言及参数夹具、10 项为 V2 业务生命周期、4 项为资源与权限、14 项为 V2 网关和 Runtime。日志有一项 Starlette 测试传输弃用提醒。[pytest 日志](evidence/pytest.txt)

独立初始化验证从空库应用共六个迁移版本，随后 `alembic check` 无漂移。另用 V1 样例库升级，保留 7 张工单、7 条客户消息、2 条未发送旧草稿及 5 个知识文档版本。旧待审批保留为失效历史，2 条引用及原续费开关完整。[V1 样例升级记录](evidence/upgrade-v1.txt)

### 运行与事务

- 本机兼容协议测试停住上游流，客户端在释放上游之前收到早期 SSE 内容。此时独立事务成功取得工单行锁。随后按事件 ID 重连读到后续记录，刷新可读取保存结果。
- 测试包含未知工具和非法参数、工具累计退款查询、入队幂等、变更会话后的失效、并发退款、防自审、故障回滚、速率限制、超时、取消、租约过期恢复、密钥加密和脱敏、拒绝重定向及用量预算。 [运行验证记录](../process/v2-runtime.md) · [独立安全审阅](security-review.md)

### Chrome 完整业务

新客户通过移动门户注册，提交未给出订阅信息的工单。客服触发澄清草稿并送达。客户补充后再运行，Agent 根据真实订阅与知识生成草稿。由客服提交，另一身份批准，客户看到变更后正式答复并确认，客服归档。完整续费场景为 **SP-1016**。同一验收又创建新合成订单和工单 **SP-1017**，通过独立审批执行 **390 分**部分退款并查到对应退款账本。整个流程使用独立测试库。另验证配置、Tool Calling 探测、激活与密钥脱敏。两个运行中的响应由本机兼容协议夹具产生。[实际浏览器日志](evidence/browser-lifecycle.txt)

[实时工作台](evidence/browser/workbench-live.png) · [审批确认](evidence/browser/approval-dialog.png) · [续费执行结果](evidence/browser/approval-executed.png) · [客户确认](evidence/browser/portal-confirmed.png) · [归档](evidence/browser/workbench-archived.png) · [合成部分退款](evidence/browser/refund-executed.png) · [模型配置已验证](evidence/browser/settings-verified.png)

### 视觉与交互

先比较同一份真实数据的三套概念，选定 Graphite。在第一轮修正业务轨道跨度、队列待审批标示、历史草稿样式和手机门户默认阅读。第二轮覆盖运行中、已批准、空态、响应式、模型表单和客户刷新，修复了同工单读取旧回复、运行标签、未知用量显示与参数边界。评审与功能验收分开记录。[三案及选型](design.md) · [独立视觉评审](visual-review.md)

[首轮前工作台](evidence/visual/before-workbench.png) · [复审工作台](evidence/visual/workbench.png) · [移动工作台](evidence/visual/workbench-390.png) · [复审移动门户](evidence/visual/portal-mobile.png) · [审批](evidence/visual/approvals.png) · [知识库](evidence/visual/knowledge.png) · [客户与业务](evidence/visual/customers.png) · [运营页](evidence/visual/operations.png)

## 未完成或未经验证

| 项目 | 当前边界 |
| --- | --- |
| 真实模型和生产计费 | 兼容协议、Tool Calling、流、错误处理有本机验证。商业或本地推理模型的具体能力、42 条样本的真实推理质量及账单未验收。实际用量与估算预算分开，货币计费自动估算未实现。 |
| Docker 与远程 CI | Compose 和 CI YAML 可解析。当前主机无 Docker，未启动容器或触发远端流水线。 |
| 公网租户与高可用 | 本地受控部署。公网账号验证、邀请策略、多副本全局限额、SLA 和正式压测属于后续工作。 |
| 扩展 | 可维护多份兼容配置并切换，运行失败可回到规则。原生多 Provider、自动多模型故障切换、更深运营分析和高级检索留待迭代。 |

最终本地入口由 `./scripts/demo-v2.sh` 启动。Chrome 通过同源应用完成登录与 SP-1001 查看，核对模型初始停用、OpenAPI 和 MySQL 健康状态。[同源成品截图](evidence/visual/product-ready.png)
