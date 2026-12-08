import { ArrowRight, ShieldCheck, X } from "lucide-react";
import { useEffect, useLayoutEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { errorMessage, post, request, type Approval, type Customer, type Decision, type Detail, type NewTicket, type Priority } from "./api";
import { Busy, Feedback, PlanName } from "./presentation";

function Modal({ id, title, children, onClose }: { id: string; title: string; children: ReactNode; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    const node = dialog.current;
    if (!node) return;
    const initiator = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    node.showModal();
    node.querySelector<HTMLElement>("[data-initial-focus]")?.focus();
    return () => {
      node.close();
      if (initiator?.isConnected) initiator.focus({ preventScroll: true });
      else document.getElementById("inspector-heading")?.focus({ preventScroll: true });
    };
  }, []);
  return (
    <dialog ref={dialog} aria-labelledby={id} className="modal" onCancel={(event) => { event.preventDefault(); onClose(); }}>
      <div className="modal-heading">
        <h2 id={id}>{title}</h2>
        <button type="button" className="icon-button" aria-label="关闭窗口" onClick={onClose}><X size={19} /></button>
      </div>
      {children}
    </dialog>
  );
}

export function CreateTicket({ onClose, onCreated }: { onClose: () => void; onCreated: (detail: Detail) => void }) {
  const [customers, setCustomers] = useState<Customer[] | null>(null);
  const [error, setError] = useState("");
  const [loadingError, setLoadingError] = useState("");
  const [busy, setBusy] = useState(false);

  async function loadCustomers(signal?: AbortSignal) {
    setLoadingError("");
    try {
      setCustomers(await request<Customer[]>("/customers", { signal }));
    } catch (problem) {
      if (!signal?.aborted) setLoadingError(errorMessage(problem));
    }
  }

  useEffect(() => {
    const guard = new AbortController();
    void loadCustomers(guard.signal);
    return () => guard.abort();
  }, []);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const body: NewTicket = {
      customer_id: Number(data.get("customerId")),
      title: String(data.get("title")).trim(),
      body: String(data.get("body")).trim(),
      priority: data.get("priority") as Priority,
    };
    setError("");
    setBusy(true);
    try {
      onCreated(await post<Detail>("/tickets", body));
    } catch (problem) {
      setError(errorMessage(problem));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal id="new-ticket-title" title="新建工单" onClose={() => { if (!busy) onClose(); }}>
      <form className="modal-form" onSubmit={submit}>
        <label>客户
          <select name="customerId" required defaultValue="" disabled={!customers?.length}>
            <option value="" disabled>{customers ? "选择一位客户" : "正在读取客户…"}</option>
            {customers?.map((customer) => <option value={customer.id} key={customer.id}>{customer.name} · {customer.email}</option>)}
          </select>
        </label>
        {loadingError && <><Feedback message={loadingError} /><button className="button" type="button" onClick={() => void loadCustomers()}>重试加载客户</button></>}
        {customers?.length === 0 && <Feedback message="没有可关联的客户。" />}
        <label>主题<input name="title" placeholder="简要描述客户的问题" maxLength={160} minLength={2} required data-initial-focus /></label>
        <label>优先级<select name="priority" defaultValue="normal"><option value="normal">普通</option><option value="high">高</option><option value="low">低</option></select></label>
        <label>客户消息<textarea name="body" placeholder="描述问题、错误提示或希望处理的事项" rows={4} maxLength={3000} minLength={2} required /></label>
        {error && <Feedback message={error} />}
        <div className="modal-actions">
          <button type="button" className="button" onClick={onClose} disabled={busy}>取消</button>
          <button type="submit" className="button primary" disabled={busy || !customers?.length}>{busy ? <Busy label="正在创建" /> : <>创建工单<ArrowRight size={15} /></>}</button>
        </div>
      </form>
    </Modal>
  );
}

export function DecideApproval({ approval, decision, customer, onClose, onDecided }: { approval: Approval; decision: Decision; customer: Customer; onClose: () => void; onDecided: (detail: Detail) => void }) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const approving = decision === "approve";
  const subscriptionId = typeof approval.before.id === "number" ? approval.before.id : null;
  const plan = typeof approval.before.plan === "string" ? approval.before.plan : customer.plan;

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const reason = String(new FormData(event.currentTarget).get("reason")).trim();
    setError("");
    setBusy(true);
    try {
      onDecided(await post<Detail>(`/approvals/${approval.id}/decision`, { decision, reason }));
    } catch (problem) {
      setError(errorMessage(problem));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal id="approval-title" title={approving ? "批准并执行" : "驳回操作"} onClose={() => { if (!busy) onClose(); }}>
      <form className="modal-form" onSubmit={submit}>
        <p className="dialog-note"><ShieldCheck size={17} />{approving ? "批准后立即执行，审批理由将写入工单活动。" : "此提议将关闭，工单转人工处理。"}</p>
        <dl className="decision-target">
          <div><dt>客户</dt><dd>{customer.name}{customer.company && <> · {customer.company}</>}</dd></div>
          <div><dt>订阅</dt><dd><PlanName plan={plan} />{subscriptionId && <span className="mono"> #{subscriptionId}</span>}</dd></div>
          {approving && approval.action === "pause_renewal" && <div><dt>自动续费</dt><dd>{approval.before.auto_renew === true ? "开启" : "关闭"} <ArrowRight size={14} /> <strong>{approval.after.auto_renew === false ? "关闭" : "开启"}</strong></dd></div>}
        </dl>
        <label>审批理由<textarea name="reason" required minLength={2} maxLength={400} rows={4} placeholder="写下审批依据" data-initial-focus /></label>
        {error && <Feedback message={error} />}
        <div className="modal-actions">
          <button type="button" className="button" disabled={busy} onClick={onClose}>取消</button>
          <button type="submit" className={approving ? "button primary" : "button danger"} disabled={busy}>{busy ? <Busy label="正在处理" /> : approving ? "确认批准并执行" : "确认驳回"}</button>
        </div>
      </form>
    </Modal>
  );
}
