import { Activity, AlertTriangle, ArrowRight, Ban, BookOpen, CirclePlay, Clock3, Database, FileCheck2, MessageCircleQuestion, RotateCcw, Send, ShieldCheck } from "lucide-react";
import { useRef, useState } from "react";
import { type Page, type Run, type RunEvent, type TicketDetail, searchParams, terminalRuns, useResource, useRunEvents, write } from "./api";
import { Alert, dateTime, Empty, Json, Loading, PanelHead, Status } from "./ui";
import { operationName } from "./review";

const tools: Record<string, string> = { search_knowledge: "检索知识库", get_account: "核验账户", get_order: "查询订单", get_orders: "查询订单", list_orders: "查询订单", request_clarification: "请求澄清", handoff_to_staff: "转交客服", get_subscription: "查询订阅", propose_operation: "生成业务提案" };
const eventLabels: Record<string, string> = { "run.queued": "运行排队", "run.started": "启动运行", "run.fallback": "规则降级", "model.started": "模型请求", "model.completed": "模型响应", "model.failed": "模型失败", "response.delta": "生成内容", "clarification.requested": "请求澄清", "approval.requested": "发起审批", "run.completed": "运行完成", "run.failed": "运行失败", "run.cancelled": "运行取消", "run.timed_out": "运行超时", "run.mode": "确定执行模式", "run.cancel_requested": "收到取消请求", "operation.proposed": "建立提案草稿", "tool.started": "调用工具", "tool.completed": "工具完成", "tool.failed": "工具失败" };

export function BusinessTrack({ ticket, run, events, select }: { ticket: TicketDetail; run?: Run; events: RunEvent[]; select: (tab: "conversation" | "evidence" | "execution") => void }) {
  const toolEvents = events.filter(item => item.name === "tool.completed");
  const flags = events.some(item => item.name === "tool.failed");
  const evidence = toolEvents.some(item => {
    if (item.data.name !== "search_knowledge") return false;
    const result = item.data.result as { matches?: unknown[] } | undefined;
    return Boolean(result?.matches?.length);
  });
  const approvals = ticket.approvals ?? [];
  const approval = approvals.find(item => item.status === "pending") ?? approvals[0];
  const execution = approval?.execution as { status?: string } | null;
  const replies = ticket.messages.filter(message => message.kind === "reply" || message.kind === "notice");
  const total = new Set(events.filter(item => item.name.startsWith("tool.")).map(item => item.data.tool_call_id ?? item.data.name)).size;
  const tiles = [
    { label: "客户请求", icon: MessageCircleQuestion, note: ticket.customer.name, state: "done", tab: "conversation" },
    ...(run && (total || !terminalRuns.includes(run.status)) ? [{ label: "信息核验", icon: Database, note: total ? `${total} 次工具调用` : "正在准备", state: flags ? "error" : terminalRuns.includes(run.status) ? "done" : "live", tab: "execution" }] : []),
    ...(evidence || ticket.drafts?.some(item => item.evidence?.length) ? [{ label: "知识证据", icon: BookOpen, note: "查看来源", state: "done", tab: "evidence" }] : []),
    ...(approval ? [{ label: approval.status === "draft" ? "业务提案" : "审批闸门", icon: ShieldCheck, note: operationName(approval), state: ["pending", "draft"].includes(approval.status) ? "pending" : approval.status === "approved" ? "done" : "error", tab: "evidence" }] : []),
    ...(execution ? [{ label: "事务执行", icon: Badge, note: execution.status === "succeeded" || execution.status === "executed" ? "已执行" : execution.status ?? "查看结果", state: execution.status === "failed" ? "error" : "done", tab: "evidence" }] : []),
    ...(replies.length ? [{ label: "正式回复", icon: Send, note: `${replies.length} 条可见消息`, state: "done", tab: "conversation" }] : []),
    ...(["confirmed", "archived"].includes(ticket.status) ? [{ label: "客户确认", icon: FileCheck2, note: ticket.status === "archived" ? "已归档" : "已确认解决", state: "done", tab: "conversation" }] : []),
  ] as const;
  return <section className="sp-track" aria-label="业务处理轨道">
    <header><h2><Activity size={16} />业务处理轨道</h2>{run && <span>RUN / {String(run.id).padStart(5,"0")}</span>}</header>
    <ol data-sparse={tiles.length <= 3}>{tiles.map(tile => <li data-state={tile.state} key={tile.label}><button type="button" onClick={() => select(tile.tab === "conversation" || tile.tab === "execution" ? tile.tab : "evidence")}><span><tile.icon size={17} /></span><b>{tile.label}</b><small>{tile.note}</small></button></li>)}</ol>
  </section>;
}
const Badge = FileCheck2;

export function RunDetails({ run, events, state, onUpdated }: { run: Run; events: RunEvent[]; state: string; onUpdated: (run: Run) => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const retryKey = useRef<string | undefined>(undefined);
  const liveStatus = run.status === "queued" && events.some(event => event.name === "run.started") ? "running" : run.status;
  const terminal = terminalRuns.includes(liveStatus);
  const modeEvent = [...events].reverse().find(event => event.name === "run.fallback" || event.name === "run.mode");
  const mode = modeEvent?.name === "run.fallback" ? "rules" : modeEvent?.data.mode ?? run.mode;
  const modelName = run.model_name ?? (typeof modeEvent?.data.model === "string" ? modeEvent.data.model : null);
  const usedModel = Boolean(modelName) || mode === "model" || events.some(event => event.name === "model.started");
  const toolCount = Math.max(run.tool_count, events.filter(event => event.name === "tool.started").length);
  const cancelRequested = run.cancel_requested || events.some(event => event.name === "run.cancel_requested");
  async function change(action: "cancel" | "retry") {
    setBusy(true);
    setError(null);
    if (action === "retry" && !retryKey.current) retryKey.current = crypto.randomUUID();
    try {
      const result = await write<Run>(`/v2/runs/${run.id}/${action}`, undefined, "POST", action === "retry" ? retryKey.current : undefined);
      retryKey.current = undefined;
      onUpdated(result);
    } catch (problem) { setError(problem); }
    finally { setBusy(false); }
  }
  const streamed = events.filter(item => item.name === "response.delta").map(item => String(item.data.text ?? "")).join("");
  const trace = events.filter(item => item.name !== "response.delta");
  return <div className="sp-run-detail">
    <header><div><small className="sp-kv">RUN / {String(run.id).padStart(5,"0")}</small><h3>{mode === "rules" ? "离线规则" : modelName ?? "Agent 运行"}</h3></div><Status value={liveStatus} /></header>
    <div className="sp-run-facts"><span><Clock3 size={13} />{dateTime(run.created_at)}</span><span>{toolCount} 次工具调用</span>{mode === "model" && <span>模式 · Tool Calling</span>}{mode === "rules" && modelName && <span>由 {modelName} 降级</span>}{run.retry_of_id && <span>重试自 #{run.retry_of_id}</span>}</div>
    {usedModel && <div className="sp-usage"><b>Token 用量</b>
      {run.input_tokens !== null || run.output_tokens !== null ? <span>提供方报告 · 输入 {run.input_tokens ?? "—"} / 输出 {run.output_tokens ?? "—"}</span> : <span>{terminal ? "提供方用量未知" : "等待提供方返回用量"}</span>}
      {run.usage_complete === false && <small>有请求未报告用量</small>}
      {run.estimated_tokens > 0 && run.usage_complete !== true && <small>预算估算 · {run.estimated_tokens.toLocaleString("zh-CN")} Token</small>}
    </div>}
    {!terminal && state !== "live" && <p className="sp-run-connection" role="status">{state === "reconnecting" ? "连接已中断，正在恢复执行事件…" : "正在连接执行事件…"}</p>}
    <Alert value={error ?? run.error_message} />
    {(run.output || streamed) && <div className="sp-run-response"><b>{terminal ? "运行结果" : "正在生成"}</b><p aria-live="polite">{run.output ?? streamed}</p></div>}
    <ol className="sp-event-list" aria-label="运行事件">
      {trace.map(item => {
        const tool = String(item.data.name ?? "");
        const title = tool ? `${eventLabels[item.name] ?? item.name} · ${tools[tool] ?? tool}` : eventLabels[item.name] ?? item.name;
        const problem = item.name.endsWith(".failed");
        const detail = Object.keys(item.data).length > 0;
        return <li key={item.id} data-event={item.name}><span className="sp-event-mark">{problem ? <AlertTriangle size={13} /> : <Activity size={13} />}</span>
          {detail ? <details><summary>{title}{typeof item.data.duration_ms === "number" && <small>{item.data.duration_ms} ms</small>}</summary><Json value={item.data} /></details> : <b>{title}</b>}
        </li>;
      })}
    </ol>
    {terminal && run.status === "succeeded" ? null : <footer><button type="button" className="sp-button" disabled={busy || (!terminal && cancelRequested)} onClick={() => void change(terminal ? "retry" : "cancel")}>{terminal ? <RotateCcw size={15} /> : <Ban size={15} />}{terminal ? "重新运行" : cancelRequested ? "正在取消…" : "取消运行"}</button></footer>}
  </div>;
}

export function Runs({ selection }: { selection?: number }) {
  const [status, setStatus] = useState("");
  const [page, setPage] = useState(1);
  const source = useResource<Page<Run>>(`/v2/runs?${searchParams({ status, page, page_size: 20 })}`);
  const id = selection ?? source.data?.items[0]?.id;
  const detail = useResource<Run>(id ? `/v2/runs/${id}` : null);
  function onTerminal() { detail.refresh(); source.refresh(); }
  const { events, state } = useRunEvents(id ?? null, onTerminal);
  return <div className="sp-page">
    <PanelHead title="Agent 运行中心" description="追踪每次运行的工具、模型消耗和处理结果。" />
    <div className="sp-filters"><select className="sp-field" aria-label="筛选运行状态" value={status} onChange={event => { setStatus(event.target.value); setPage(1); }}><option value="">所有状态</option><option value="running">运行中</option><option value="succeeded">已完成</option><option value="failed">失败</option><option value="cancelled">已取消</option><option value="timed_out">超时</option></select></div>
    <Alert value={source.error} />{source.busy && !source.data ? <Loading /> : !id && !source.error && !source.data?.items.length ? <section className="sp-sheet sp-primary-empty">
      <Empty text={status ? "没有符合筛选条件的运行" : "运行记录将在这里显示"} caption={status ? "可以选择其他状态重新筛选。" : "在工单中运行 Agent 后，可在这里检查模型、工具与处理结果。"} />
      {!status && <a className="sp-button" href="#tickets">打开工单收件箱 <ArrowRight size={14} /></a>}
    </section> : <div className="sp-detail-grid">
      <div className="sp-sheet"><div className="sp-list">
        {source.data?.items.length ? source.data.items.map(item => <a key={item.id} href={`#runs/${item.id}`} data-active={id === item.id}><div><small>RUN / {String(item.id).padStart(5,"0")}</small><b>{item.mode === "rules" ? "离线规则" : item.model_name ?? "Agent 运行"}</b><em>{dateTime(item.created_at)}</em></div><Status value={item.status} /></a>) : <Empty text="暂无运行记录" />}
      </div>{(source.data?.total ?? 0) > 20 && <div className="sp-pager"><button className="sp-button" disabled={page <= 1} onClick={() => setPage(value => value - 1)}>上一页</button><span>第 {page} 页</span><button className="sp-button" disabled={page * 20 >= (source.data?.total ?? 0)} onClick={() => setPage(value => value + 1)}>下一页</button></div>}</div>
      <div className="sp-sheet"><Alert value={detail.error} />{detail.data ? <><RunDetails key={detail.data.id} run={detail.data} events={events} state={state} onUpdated={item => { location.hash = `runs/${item.id}`; detail.setData(item); source.refresh(); }} /><a className="sp-link sp-related" href={`#tickets/${detail.data.ticket_id}`}>进入关联工单 <ArrowRight size={14} /></a></> : detail.busy ? <Loading /> : <Empty text="选择一条运行记录" />}</div>
    </div>}
  </div>;
}

export const runIcon = CirclePlay;
