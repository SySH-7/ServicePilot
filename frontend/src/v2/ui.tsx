import { AlertCircle, ChevronRight, CircleHelp, LoaderCircle, Workflow, X } from "lucide-react";
import { useEffect, useRef, type ReactNode } from "react";
import { errorMessage } from "../api";

const dateFormatter = new Intl.DateTimeFormat("zh-CN", { dateStyle: "short", timeStyle: "short" });

export function dateTime(value?: string | null) {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.valueOf()) ? value : dateFormatter.format(date);
}

export function money(cents: number, currency = "CNY") {
  return new Intl.NumberFormat("zh-CN", { style: "currency", currency }).format(cents / 100);
}

const statusText: Record<string, string> = {
  open: "处理中", pending_approval: "待审批", needs_human: "待人工", resolved: "已解决",
  waiting_customer: "待客户", waiting_staff: "待人工", reply_sent: "已回复", confirmed: "客户已确认",
  archived: "已归档", succeeded: "已完成", running: "运行中", queued: "排队中", failed: "失败",
  cancelled: "已取消", timed_out: "超时", pending: "待审核", approved: "已批准", rejected: "已拒绝",
  stale: "已失效", withdrawn: "已撤回", executed: "已执行", draft: "草稿", maker_review: "待客服核对", published: "已发布",
  high: "高优先", normal: "普通", low: "低优先", paid: "已支付", refunded: "已退款",
  partially_refunded: "部分退款", active: "有效", payment_pending: "待支付", payment_failed: "支付失败", rules: "离线规则", model: "模型", manual: "人工接管",
};

export function statusName(status: string) {
  return statusText[status] ?? status;
}

export function Status({ value }: { value: string }) {
  return <span className="sp-status" data-status={value}><i />{statusName(value)}</span>;
}

export function Brand() {
  return <div className="sp-brand"><span className="sp-brand-mark"><Workflow size={21} strokeWidth={2.45} /></span><b>ServicePilot</b></div>;
}

export function Avatar({ text }: { text: string }) {
  const suffix = text.match(/[\u3400-\u9fff]/g)?.slice(-2).join("") ?? text.slice(0, 2).toUpperCase();
  return <span className="sp-avatar" aria-hidden="true">{suffix || "SP"}</span>;
}

export function Alert({ value }: { value: unknown }) {
  if (!value) return null;
  return <div className="sp-alert" role="alert"><AlertCircle size={16} /><span>{typeof value === "string" ? value : errorMessage(value)}</span></div>;
}

export function Loading({ label = "正在加载…" }: { label?: string }) {
  return <p className="sp-loading" role="status"><LoaderCircle size={17} />{label}</p>;
}

export function Empty({ text, caption }: { text: string; caption?: string }) {
  return <div className="sp-empty"><CircleHelp size={22} /><b>{text}</b>{caption && <span>{caption}</span>}</div>;
}

export function PanelHead({ title, description, action }: { title: string; description?: string; action?: ReactNode }) {
  return <header className="sp-panel-head"><div><h1>{title}</h1>{description && <p>{description}</p>}</div>{action}</header>;
}

export function Dialog({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const node = dialog.current;
    const focus = document.activeElement;
    node?.showModal();
    return () => {
      node?.close();
      if (focus instanceof HTMLElement && focus.isConnected) focus.focus();
    };
  }, []);
  return <dialog ref={dialog} className="sp-dialog" aria-label={title} onCancel={event => { event.preventDefault(); onClose(); }}>
    <header><h2>{title}</h2><button type="button" className="sp-icon-button" aria-label="关闭" onClick={onClose}><X size={19} /></button></header>{children}
  </dialog>;
}

export function Go({ label, onClick }: { label: string; onClick: () => void }) {
  return <button className="sp-link" type="button" onClick={onClick}>{label}<ChevronRight size={14} /></button>;
}

export function Json({ value }: { value: unknown }) {
  return <pre className="sp-json">{JSON.stringify(value, null, 2) ?? "—"}</pre>;
}
