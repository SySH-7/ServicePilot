# ServicePilot V2 界面设计与实测

## 2026-12-08 19:59:00 CST · 三套业务构图

Chrome 1440 × 900，以同一测试审核员会话连接 V1 FastAPI 和 MySQL，查看 SP-1001。三个页面反复读同一张工单，使用相同会话、运行、知识证据和变更记录。队列可切换；Atelier 的审批依据默认收起，截图时展开。三种方案在 URL 参数 `?concept=graphite|atelier|mission` 下只读运行，前提是 V1 读取兼容接口可用。

| 概念 | 使用方式 | 专业性与辨识度 | 操作与工程取舍 |
| --- | --- | --- | --- |
| Graphite | 左方深色文字导航、独立队列、中央对话、右方核验 | 石墨、冷白和靛蓝区分工作区与内容。核心上下文一屏可读 | 可在对话与审批之间快速来回。窄屏要把队列与详情重新组合 |
| Atelier | 暖白册页、上方工作台标题，客户列表以头像作为索引 | 宋体大标题和宽行距强化阅读顺序 | 长对话最易读，审批证据需展开，批量处理密度偏低 |
| Mission Control | 深色场、队列靠右、轨道满宽、审批在对话前 | 清楚呈现状态和异常，最适合运行监控 | 待审批显眼，日常客服会话承受较多深色面板的视觉重量 |

采用 Graphite 作为生产界面。文字导航、响应式双栏和证据面板同时保留，在 390px 下按任务切换。吸收 Mission Control 将执行进度前置的布局，吸收 Atelier 的长文本留白。审批中心单独显示操作风险与字段差异。下方正式回复以事实、输入、动作三层表达，不预演运行完成。

[Graphite](evidence/concept-graphite.png) · [Atelier](evidence/concept-atelier.png) · [Mission Control](evidence/concept-mission.png)

## 产品界面参考

- 观察 Linear Inbox 的优先级及详情查阅，借鉴轻分隔线和当前项定位。[Linear 官方 Inbox](https://linear.app/docs/inbox)
- 观察 Intercom Inbox 对对话、可见回复与内部笔记的独立入口，借鉴同一回复区的模式区分。[Intercom 官方 Inbox](https://www.intercom.com/help/en/articles/6258745-the-inbox-explained)
- 观察 Raycast 界面的键盘密度和搜索提示，借鉴简洁聚焦的工单筛选。[Raycast 官方媒体素材](https://www.raycast.com/press)
- 观察 Attio 记录的详情和活动区，借鉴从业务实体进入相关订阅与订单。[Attio 官方记录页](https://attio.com/help/reference/managing-your-data/records/create-and-view-records)
- 观察 Vercel 运行日志的过滤、状态和记录详情，借鉴将错误过滤和运行选中拆开。[Vercel 官方运行日志](https://vercel.com/docs/logs/runtime)
- 观察 LangSmith 的运行与上下文切换，借鉴把实际工具轨迹与工单联系。工具参数和输出可见，模型内部推理不展示。[LangSmith 官方 Trace 界面](https://docs.langchain.com/langsmith/view-traces)

使用 design-taste-frontend 2.5.1 的紧凑版式、现成产品优先、动作可读与复查原则。三案为认证后的工作应用，保留任务入口、会话和状态。没有商业站点营销画布所需的整屏 hero、照片轮播和 CTA。

## 2026-12-09 00:27 CST · 真实 API 接入

在 Vite 5176 上代理 V2 FastAPI 8130，Chrome 登录后依次打开收件箱、审批、客户、知识、执行、运营、模型配置和独立客户门户。八个页面均成功渲染。未登录时员工与客户的会话接口返回 401，页面回到对应登录表单。首屏待审列表已加载但右侧详情提示选择，原因是两个 `undefined` id 被当成匹配，修正后直接呈现第一条实际提案。实测回填的审批字段与前后布尔值一致，Escape 返回批准按钮焦点。

梳理实际 API 后补上归档和确认后的重新打开动作，并将内部备注与对外回复的未发送文本分开。核对后的 AI 提案由发起人提交独立审批，退款草稿允许修改金额；网络重试沿用同一输入对应的幂等键。
