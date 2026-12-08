# 开源源码与产品界面调研

## 调研过程

- 2026-12-08 18:58–18:59（北京时间）。查看 Chatwoot、Zammad、LangGraph 的公开仓库及最新提交，核对三者均有当天提交。通过 GitHub API 固定研究快照，并逐个定位状态、分派、执行恢复和许可证文件。产品界面初筛采用厂商帮助中心、产品工作流文档。18:59 已向前端开发方提供公开资料和“三栏保留上下文、执行详情渐进展开”的设计反馈。
- 2026-12-08 19:00（北京时间）。逐个读取固定快照的原始源码。同一资料中分别记录观察、工程推导及范围限制。将锁内重校验、持久化审批和审计字段的源码对应关系同步给后端开发方。
- 2026-12-08 19:01–19:03（北京时间）。外链解析器未返回三张官方界面图，改用 Playwright 直接渲染公开网页，按图片替代文本定位元素后截图。检查了 Linear Triage 列表与建议块、Intercom 完整收件箱与详情侧栏、Vercel Runtime Logs 总览。Vercel 文档没有匹配 `img[alt*=details]` 的详情图，详情交互以官方文字说明为据。

## 为什么做这个项目

软件企业的支持人员需要在知识库、会话和账户后台之间来回切换。要回答“我买的套餐为什么还没生效”，需要核对账户、订单与订阅，再按政策解释或交接给人工。第二个问题是自动化执行的可追溯性。看见一段回复后，还要能查到依据、工具结果、谁批准了什么，以及批准后数据有没有实际变更。

MVP 的价值验证对象是本地合成业务的完整闭环。它关注一次具体会话能否找到证据、解释业务状态、形成结构化审批、如实持久化执行结果和工单流转。当前资料来自公开产品设计与源码，未开展企业访谈，不能据此推算故障频率、客户满意度或节省时间。

## 固定快照与源码观察

仓库热度仅用于筛选调研对象。2026-12-08 在 GitHub API 读到三个仓库均于当日提交，分别约有 4.12 万、0.62 万、4.60 万星。以下链接固定到当次阅读提交。

### Chatwoot · 会话交接、账户边界与状态并发

- [会话模型](https://github.com/chatwoot/chatwoot/blob/12d8dd4d16bcd6d07826e8a8aa803397505a99e7/app/models/conversation.rb#L92-L148) 用独立的状态、优先级字段，并将会话关联到账户、收件箱、联系人和处理人。[消息模型](https://github.com/chatwoot/chatwoot/blob/12d8dd4d16bcd6d07826e8a8aa803397505a99e7/app/models/message.rb#L135-L157) 单独持久化会话消息，关联发送人，此后执行消息更新和索引回调。
- [手动分派服务](https://github.com/chatwoot/chatwoot/blob/12d8dd4d16bcd6d07826e8a8aa803397505a99e7/app/services/conversations/assignment_service.rb#L16-L55) 在会话行锁内写分派，必要时一起更新状态。查找人工处理者时，从当前账户的用户集合取记录。业务动作的权限范围可验证到数据库查询。
- [自动分派服务](https://github.com/chatwoot/chatwoot/blob/12d8dd4d16bcd6d07826e8a8aa803397505a99e7/app/services/auto_assignment/agent_assignment_service.rb#L11-L75) 获取锁后，用最新行判断是否仍需分派。如果已有并发请求完成相同的状态变更，则清除当前对象中的重复脏状态，减少重复状态事件与活动记录。候选范围来自在线人员与允许分派人员的交集。其 [RSpec 用例](https://github.com/chatwoot/chatwoot/blob/12d8dd4d16bcd6d07826e8a8aa803397505a99e7/spec/services/auto_assignment/agent_assignment_service_spec.rb) 可用于理解服务边界。
- 工程取舍。ServicePilot 的核心写操作要按当前业务对象范围授权，进入事务后重新检查状态，状态和审计一并提交。完整分派容量、Redis 在线状态和多渠道收件箱超出本次课程 MVP。

### Zammad · 工单历史与状态分类

- [`HasHistory` concern](https://github.com/zammad/zammad/blob/7d8628b5fc203dd661cdb18f13166684bbf11f35/app/models/concerns/has_history.rb#L7-L112) 从实际保存的字段变化生成历史，过滤无关属性，并为关系字段保留标识和值。[`history_log`](https://github.com/zammad/zammad/blob/7d8628b5fc203dd661cdb18f13166684bbf11f35/app/models/concerns/has_history.rb#L159-L185) 补充操作者、对象、操作类别和来源。[`History.list`](https://github.com/zammad/zammad/blob/7d8628b5fc203dd661cdb18f13166684bbf11f35/app/models/history.rb#L149-L205) 从主体及其相关记录中组织可读历史。
- [工单合并](https://github.com/zammad/zammad/blob/7d8628b5fc203dd661cdb18f13166684bbf11f35/app/models/ticket.rb#L361-L408) 将合并相关事件记入源、目标两张工单的历史。[状态模型](https://github.com/zammad/zammad/blob/7d8628b5fc203dd661cdb18f13166684bbf11f35/app/models/ticket/state.rb#L9-L51) 把具体状态与更广义的状态类型关联，使多个具体状态可归入同一业务分类。
- 工程取舍。ServicePilot 聚焦执行和工单相关的显式业务记录。审批结论、动作状态和用户可见的会话消息承载不同业务事实。通用 ORM 历史表和可配置工单状态类型留待出现跨领域需求后再评估。

### LangGraph · 暂停、恢复和副作用边界

- [`interrupt` 及 `Command`](https://github.com/langchain-ai/langgraph/blob/92eb24ce4dce2f6826dc12168765113ccf69bb9a/libs/langgraph/langgraph/types.py#L906-L1006) 允许节点遇到人工输入时暂停。收到恢复参数后节点从开头重跑，依靠已保存的恢复值交回人工决策。[实现](https://github.com/langchain-ai/langgraph/blob/92eb24ce4dce2f6826dc12168765113ccf69bb9a/libs/langgraph/langgraph/types.py#L1084-L1119) 通过任务上下文和中断索引取已存在的恢复值，否则抛出中断。
- [`BaseCheckpointSaver`](https://github.com/langchain-ai/langgraph/blob/92eb24ce4dce2f6826dc12168765113ccf69bb9a/libs/checkpoint/langgraph/checkpoint/base/__init__.py#L263-L340) 区分检查点与中间写入，[`PregelLoop`](https://github.com/langchain-ai/langgraph/blob/92eb24ce4dce2f6826dc12168765113ccf69bb9a/libs/langgraph/langgraph/pregel/_loop.py#L684-L778) 在步骤边界处理已完成任务及检查点。编排器可以保存执行进度，业务接口仍需约束重复提交和实际副作用。
- 工程取舍。暂缓引入通用图运行时。ServicePilot 的单阶段审批用关系数据库持久化，批准后执行前重查状态。读工具及证据留下独立的执行时间线。重复请求和断线恢复以持久数据为准。未来若引入跨天、多步骤人工流程，再验证检查点方案、任务重放与外部接口幂等契约。

## 代码与许可证边界

| 参考 | 上游许可 | 项目采用方式 |
| --- | --- | --- |
| Chatwoot | [根许可证](https://github.com/chatwoot/chatwoot/blob/12d8dd4d16bcd6d07826e8a8aa803397505a99e7/LICENSE) 说明核心采用 MIT Expat，`enterprise/` 有单独许可，第三方组件保留原许可 | 研究账户内分派和行锁语义。未将上游代码及资源纳入项目。 |
| Zammad | [GNU AGPL v3](https://github.com/zammad/zammad/blob/7d8628b5fc203dd661cdb18f13166684bbf11f35/LICENSE)。第 13 节规定修改版网络交互的对应源码提供要求 | 研究工单动作历史的主体、操作者与变化。未将上游代码及资源纳入项目。 |
| LangGraph | [MIT](https://github.com/langchain-ai/langgraph/blob/92eb24ce4dce2f6826dc12168765113ccf69bb9a/LICENSE) | 研究持久暂停与重放。未将 LangGraph 用作本版运行组件，未复制相关源码。 |
| Linear、Intercom、Vercel | 官方公开界面资料，图像均为对应厂商资源 | 引用公开页面作为设计研究，产品工作台使用自己的视觉资产和实现。 |

本仓库自主实现账户、订阅和订单的业务边界、工具调度、审批执行、工单状态及工作台交互。依赖采用既有框架、组件和各自的原始许可，实际版本以项目依赖清单与锁文件为准。若将来复制或改写 MIT 源码，保留其版权、许可文本和固定版本出处。若将来确需采用 AGPL 组件，先确定采用形态并逐项核查适用义务。

## 产品差异化

| 参照对象的考察范围 | 可吸收做法 | ServicePilot 的本次范围 |
| --- | --- | --- |
| Chatwoot 会话分派 | 收件箱中工作对象有明确处理人及状态，交接可进入历史 | 合成 SaaS 账户、订单和订阅围绕同一会话调查，随后可生成受控业务请求 |
| Zammad 工单历史 | 工单保留操作者、变化与来源 | 将工具证据、审批和业务操作的数据变化关联到支持流程 |
| LangGraph 执行恢复 | 在明确边界暂停并保存可恢复状态 | 可在本地用 FastAPI 和 MySQL 追踪一次审批和写入事务，适合复现校验、并发与失败路径 |
| Linear、Intercom、Vercel 工作界面 | 保留上下文、突出状态、逐层展开 | 会话、工具调用证据、业务上下文和人工审批都围绕当前工单 |

比较基于固定源码的局部阅读和公开界面，不能据此断言其他产品缺少某能力，也未比较吞吐、价格或准确率。

## 商业产品的视觉与交互参考

2026-12-08 使用 Playwright 和本机 Chromium 打开三家官方页面，均返回 HTTP 200。滚动至官方图示后，截取对应 DOM 元素并逐张查看。截图仅用于本地调研，未导入代码仓库和产品资源。

| 官方材料 | 图中观察 | 工作台借鉴 |
| --- | --- | --- |
| [Linear Triage](https://linear.app/docs/triage)、[客户体验实践](https://linear.app/now/cx-in-linear) | 列表每行标题优先，来源和更新时间次之，右侧保留标识。同一建议区块按 Suggestions、Duplicate of、Related to 放置不同性质的信息。关联 issue 标识放在标题前，信息能在紧凑布局中顺次扫描 | 通过简短标题和可识别的证据编号组织 Agent 发现，保留人工处理角色对下一步的决定权 |
| [Intercom Shared Inbox](https://www.intercom.com/helpdesk/inbox) | 收件箱筛选与已选择会话分别占栏，中心给消息时间线和回复输入。Details 使用小标题、标签与值的对齐行和折叠区块组织处理人、会话属性、用户数据、近期会话和公司资料 | 当前会话与客户上下文并排呈现。适合抽出客户、账户、订单、订阅事实区域，默认展示关键字段，次级信息按需展开 |
| [Vercel Runtime Logs](https://vercel.com/docs/logs/runtime#view-runtime-logs) | 主区以紧凑对齐列组织时间、HTTP 状态、请求与消息。侧栏承载过滤条件，实时开关和搜索与记录分离。文档进一步说明可点击行打开细节 | 工具时间线首层展示工具、结果和时间等摘要，展开后查输入输出。成功、失败、等待审批使用图标与明确文字 |

外部参考限于公开厂商截图及文档说明。未用付费账号登录这些产品进行对照测试。ServicePilot 保持独立的品牌、排版和状态表达。是否满足本项目的操作路径和响应式要求，以单独的 ServicePilot 浏览器交互记录为准。

## 答辩可用的技术参考文献

1. Yao, S., Zhao, J., Yu, D., 等. *ReAct: Synergizing Reasoning and Acting in Language Models*. ICLR, 2023. 说明外部动作如何给模型提供上下文。本项目借鉴获取事实后再组织答案的思路，默认规则规划器没有复现论文实验。 [arXiv 2210.03629](https://arxiv.org/abs/2210.03629)
2. Lewis, P., Perez, E., Piktus, A., 等. *Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks*. NeurIPS, 2020. 为从外部知识检索材料再生成的做法提供参考。本项目优先做可访问的证据引用。稠密检索和论文模型训练超出 MVP 范围。 [NeurIPS 论文页](https://papers.neurips.cc/paper/2020/hash/6b493230205f780e1bc26945df7481e5-Abstract.html)
3. Oracle. *MySQL 8.4 Reference Manual, 17.7.2.4 Locking Reads*. 说明读后写的竞争条件和 `FOR UPDATE` 的事务约束，用于解释为何在事务内锁定目标后再次验证。 [MySQL 8.4 官方手册](https://dev.mysql.com/doc/refman/8.4/en/innodb-locking-reads.html)
4. Fielding, R., Nottingham, M., Reschke, J., 编. *HTTP Semantics*. IETF RFC 9110，2022 年 6 月. §9.2.2 给出重复相同请求的预期效果这一语义，可用于解释业务审批重试为何需要持久化去重和明确的冲突响应。 [RFC 9110 §9.2.2](https://www.rfc-editor.org/rfc/rfc9110.html#section-9.2.2)
5. Chatwoot Inc., Zammad GmbH, LangChain Inc. 本文「固定快照与源码观察」列出的仓库代码及许可证。适合作为工单历史、账户分派、暂停恢复的工程实现对照。

## 长期迭代方向

1. 先用合成异常语料建立固定结果集，分别检查工具选择、证据引用和审批前后的业务状态。固定数据版本，留存可复跑脚本和失败轨迹。
2. 增加知识检索评估。收集未命中、同义词和歧义例，在相同数据集上比较规则召回、关键词和向量检索，比较后再决定存储与召回架构。
3. 增加服务流程配置和事件投递。面向消息队列或外部 SaaS 的操作需明确重复投递、超时与幂等策略，再评估事务 Outbox、重放和失败处理。
4. 开放模型与工具接口前，用固定工具合同、租户范围规则、预算和追踪字段约束接入。再测本地模型和经授权的供应商对业务语料的可靠性。
5. 接入真实业务前补足租户授权测试、敏感字段脱敏、审计保留策略、备份恢复演练。合成数据的操作结果仅用于课程验证。
