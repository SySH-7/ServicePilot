import { ArrowRight, BadgeCheck, RefreshCw, Shield, ShieldCheck } from "lucide-react";
import { useRef, useState, type FormEvent } from "react";
import { type Approval, type Page, type Session, type TicketDetail, searchParams, useResource, write } from "./api";
import { Alert, dateTime, Dialog, Empty, Json, Loading, money, PanelHead, Status, statusName } from "./ui";

const actions: Record<string, string> = { pause_renewal: "暂停自动续费", resume_renewal: "恢复自动续费", refund_order: "合成退款" };
const fields: Record<string, string> = { auto_renew: "自动续费", amount_cents: "订单金额", refunded_cents: "累计退款", refundable_cents: "可退款余额", remaining_cents: "可退款余额", state: "状态", status: "状态", refund_count: "退款次数", version: "数据版本" };

export function operationName(approval: Approval) {
  return approval.title ?? actions[approval.operation ?? approval.action ?? ""] ?? "业务操作";
}
function formatted(key: string, value: unknown, currency: string) {
  if (typeof value === "boolean") return value ? "开启" : "关闭";
  if (typeof value === "string" && ["state", "status"].includes(key)) return statusName(value);
  if (typeof value === "number" && key.endsWith("_cents")) return money(value, currency);
  if (value == null) return "—";
  return typeof value === "object" ? JSON.stringify(value) : String(value);
}
type ReviewAction = "approve" | "reject" | "withdraw" | "submit";
const label: Record<ReviewAction, string> = { approve: "批准操作", reject: "拒绝操作", withdraw: "撤回提案", submit: "提交独立审批" };

export function ApprovalView({ approval, session, changed }: { approval: Approval; session: Session; changed: (item: Approval) => void }) {
  const [action, setAction] = useState<ReviewAction | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const before = approval.before ?? {};
  const after = approval.after ?? {};
  const currency = typeof before.currency === "string" ? before.currency : "CNY";
  const target = approval.operation === "refund_order" ? String(before.code ?? `订单 #${before.id ?? "—"}`) : `${String(before.plan ?? "订阅")} #${String(before.id ?? "—")}`;
  const ticketCode = approval.ticket?.code ?? approval.ticket_code ?? `工单 #${approval.ticket_id}`;
  const reviewOwner = approval.requested_by ?? approval.requester_id ?? approval.requested_by_id ?? approval.initiated_by_id;
  const mine = Number(reviewOwner) === session.id;
  const execution = approval.execution as { status?: string; result?: unknown; created_at?: string } | null;
  const diffs = [...new Set([...Object.keys(before), ...Object.keys(after)])].filter(key => JSON.stringify(before[key]) !== JSON.stringify(after[key])).sort((first, second) => Number(first === "version") - Number(second === "version"));
  const review = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!action) return;
    const reason = String(new FormData(event.currentTarget).get("reason")).trim();
    if (!reason) return;
    setError(null);
    setBusy(true);
    try {
      const amount = new FormData(event.currentTarget).get("refund_amount");
      const proposal = amount ? { parameters: { order_id: approval.before.id, amount_cents: Math.round(Number(amount) * 100) } } : {};
      changed(await write<Approval>(`/v2/approvals/${approval.id}/${action === "submit" ? "submit" : "decision"}`, action === "submit" ? { reason, ...proposal } : { decision: action, reason }));
      setAction(null);
    } catch (problem) { setError(problem); }
    finally { setBusy(false); }
  };
  return <div className="sp-review">
    <header><div><small className="sp-kv">操作 #{approval.id}</small><h3>{operationName(approval)}</h3></div><Status value={approval.status === "draft" ? "maker_review" : approval.status} /></header>
    {approval.risk || approval.risk_level ? <span className="sp-risk"><Shield size={13} />{({ high: "高风险", medium: "中风险", low: "低风险" } as Record<string, string>)[approval.risk ?? approval.risk_level ?? ""] ?? (approval.risk ?? approval.risk_level)}</span> : null}
    <p>{approval.reason}</p>
    {diffs.length > 0 && <div className="sp-diff" role="table" aria-label="业务变更对比">
      <div className="sp-diff-head" role="row"><span role="columnheader">字段</span><span role="columnheader">变更前</span><span /><span role="columnheader">变更后</span></div>
      {diffs.map(key => <div key={key} role="row"><b role="cell">{fields[key] ?? key}</b><span role="cell">{formatted(key, before[key], currency)}</span><ArrowRight size={12} /><strong role="cell">{formatted(key, after[key], currency)}</strong></div>)}
    </div>}
    {approval.decision_reason && <div className="sp-help">审批理由 · {approval.decision_reason}</div>}
    {approval.evidence?.map((item, index) => <details className="sp-disclosure" key={item.document_id ?? index}><summary>{item.title ?? "引用依据"}</summary><p>{item.excerpt ?? item.body}</p></details>)}
    {execution?.status && <details className="sp-disclosure" open={execution.status === "failed"}><summary><BadgeCheck size={16} />事务执行 <Status value={execution.status} /></summary><Json value={execution.result} /></details>}
    {approval.status === "draft" && <div className="sp-review-actions">{mine ? <><button type="button" className="sp-button" onClick={() => setAction("withdraw")}>撤回草稿</button><button type="button" className="sp-button sp-primary" onClick={() => setAction("submit")}><ShieldCheck size={14} />提交审批</button></> : <small>等待发起人核对并提交</small>}</div>}
    {approval.status === "pending" && <div className="sp-review-actions">
      {mine ? <><small>需由其他审核人决定</small><button type="button" className="sp-button" onClick={() => setAction("withdraw")}>撤回</button></> : session.role === "reviewer" ? <>
        <button type="button" className="sp-button sp-danger" onClick={() => setAction("reject")}>拒绝</button><button type="button" className="sp-button sp-primary" onClick={() => setAction("approve")}><ShieldCheck size={14} />批准</button>
      </> : <small>等待有权限的审核人</small>}
    </div>}
    {action && <Dialog title={label[action]} onClose={() => { if (!busy) { setAction(null); setError(null); } }}><form className="sp-form" onSubmit={review}>
      <p className="sp-kv">{ticketCode} · {target}</p>
      <p><b>{operationName(approval)}</b> · {diffs.map(key => `${fields[key] ?? key} ${formatted(key, before[key], currency)} → ${formatted(key, after[key], currency)}`).join("、")}</p>
      {action === "submit" && approval.operation === "refund_order" && <label>调整合成退款金额（{currency}）<input name="refund_amount" type="number" min=".01" step=".01" max={Number(before.refundable_cents) / 100} defaultValue={(Number(after.refunded_cents) - Number(before.refunded_cents)) / 100} /></label>}
      <label>理由<textarea name="reason" required autoFocus rows={3} minLength={2} maxLength={400} defaultValue={action === "submit" ? approval.reason : ""} /></label><Alert value={error} />
      <footer><button type="button" className="sp-button" disabled={busy} onClick={() => { setAction(null); setError(null); }}>取消</button><button className={`sp-button ${action === "approve" || action === "submit" ? "sp-primary" : "sp-danger"}`} disabled={busy}>{label[action]}</button></footer>
    </form></Dialog>}
  </div>;
}

export function Propose({ ticket, onClose, onDone }: { ticket: TicketDetail; onClose: () => void; onDone: () => void }) {
  const [operation, setOperation] = useState(ticket.subscription ? ticket.subscription.auto_renew ? "pause_renewal" : "resume_renewal" : "refund_order");
  const key = useRef<{ content: string; id: string } | undefined>(undefined);
  const [orderId, setOrderId] = useState("");
  const currency = ticket.orders.find(item => item.id === Number(orderId))?.currency;
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const parameters = operation === "refund_order" ? { order_id: Number(form.get("order_id")), amount_cents: Math.round(Number(form.get("amount")) * 100) } : {};
    setBusy(true);
    setError(null);
    try {
      const payload = { operation, parameters, reason: String(form.get("reason")).trim() };
      const content = JSON.stringify(payload);
      if (key.current?.content !== content) key.current = { content, id: crypto.randomUUID() };
      await write(`/v2/tickets/${ticket.id}/operations`, payload, "POST", key.current.id);
      onDone();
      onClose();
    } catch (problem) { setError(problem); }
    finally { setBusy(false); }
  }
  return <Dialog title="发起业务提案" onClose={() => { if (!busy) onClose(); }}>
    <form className="sp-form" onSubmit={submit}><label>处理对象<input value={ticket.customer.name} readOnly /></label>
      <label>操作类型<select value={operation} onChange={event => setOperation(event.target.value)}>
        <option value="pause_renewal">暂停自动续费</option><option value="resume_renewal">恢复自动续费</option><option value="refund_order">合成退款</option>
      </select></label>
      {operation === "refund_order" && <>
        <label>订单<select name="order_id" required value={orderId} onChange={event => setOrderId(event.target.value)}><option value="" disabled>选择订单</option>{ticket.orders.map(item => <option key={item.id} value={item.id}>{item.code} · {money(item.amount_cents,item.currency)}</option>)}</select></label>
        <label>退款金额{!currency || currency === "CNY" ? "（元）" : `（${currency}）`}<input type="number" name="amount" min="0.01" step="0.01" required /></label>
      </>}
      <label>提案理由<textarea name="reason" rows={3} minLength={2} maxLength={400} required /></label>
      <Alert value={error} /><footer><button className="sp-button" type="button" disabled={busy} onClick={onClose}>取消</button><button className="sp-button sp-primary" disabled={busy}>提交审批</button></footer>
    </form>
  </Dialog>;
}

type ReviewItem = Approval & { ticket?: { code: string; title: string } };
export function Approvals({ session }: { session: Session }) {
  const [status, setStatus] = useState("pending");
  const [page, setPage] = useState(1);
  const [id, setId] = useState<number>();
  const [detached, setDetached] = useState<ReviewItem>();
  const resource = useResource<Page<ReviewItem>>(`/v2/approvals?${searchParams({ status, page, page_size: 20 })}`);
  const rows = resource.data?.items ?? [];
  const approval = detached && detached.id === id ? detached : rows.find(item => item.id === id) ?? rows[0];
  return <div className="sp-page">
    <PanelHead title="独立审批" description="核对变更依据、风险和执行结果。" action={<button className="sp-button" type="button" disabled={resource.busy} onClick={() => { setDetached(undefined); setId(undefined); resource.refresh(); }}><RefreshCw size={14} />刷新队列</button>} />
    <div className="sp-filters" aria-label="审批筛选">
      {[["pending","待审核"],["","全部历史"],["approved","已批准"],["rejected","已拒绝"],["withdrawn","已撤回"],["stale","已失效"]].map(([value, text]) => <button className="sp-button" data-active={status === value} aria-pressed={status === value} type="button" key={text} onClick={() => { setStatus(value); setPage(1); setId(undefined); setDetached(undefined); }}>{text}</button>)}
    </div>
    <Alert value={resource.error} />{resource.busy && !resource.data ? <Loading /> : <div className="sp-detail-grid">
      <div className="sp-sheet"><div className="sp-list">
        {rows.length ? rows.map(item => <button type="button" key={item.id} data-active={approval?.id === item.id} onClick={() => { setId(item.id); setDetached(undefined); }}>
          <div><small>{item.ticket?.code ?? `工单 #${item.ticket_id}`}</small><b>{operationName(item)}</b><em>{item.ticket?.title ?? dateTime(item.created_at)}</em></div><Status value={item.status} />
        </button>) : <Empty text="没有该状态的审批" />}
      </div>{(resource.data?.total ?? 0) > 20 && <div className="sp-pager"><button className="sp-button" disabled={page <= 1} onClick={() => setPage(value => value - 1)}>上一页</button><span>第 {page} 页</span><button className="sp-button" disabled={page * 20 >= (resource.data?.total ?? 0)} onClick={() => setPage(value => value + 1)}>下一页</button></div>}
      </div>
      {approval ? <div className="sp-sheet"><ApprovalView key={approval.id} approval={approval} session={session} changed={item => { setId(item.id); setDetached({ ...approval, ...item }); resource.refresh(); }} /><a className="sp-link sp-related" href={`#tickets/${approval.ticket_id}`}>查看关联工单 <ArrowRight size={14} /></a></div> : <div className="sp-sheet"><Empty text="选择一项审批" /></div>}
    </div>}
  </div>;
}
