import { ArrowDown, Check, Circle, CircleAlert, CircleCheck, Clock3, LoaderCircle, TriangleAlert } from "lucide-react";
import type { Priority, Status } from "./api";

export const stateNames: Record<Status, string> = {
  open: "处理中",
  pending_approval: "待审批",
  needs_human: "需人工",
  resolved: "已解决",
};

const stateIcons = {
  open: Circle,
  pending_approval: Clock3,
  needs_human: CircleAlert,
  resolved: CircleCheck,
};

export function StatusMark({ status, pill = false }: { status: Status; pill?: boolean }) {
  const Icon = stateIcons[status];
  return <span className={`status ${status}${pill ? " status-pill" : ""}`}><Icon size={pill ? 13 : 12} />{stateNames[status]}</span>;
}

export function PriorityMark({ priority }: { priority: Priority }) {
  if (priority === "high") return <span className="priority high"><TriangleAlert size={12} />高优先级</span>;
  if (priority === "low") return <span className="priority"><ArrowDown size={12} />低优先级</span>;
  return <span className="priority">普通优先级</span>;
}

const zone = { timeZone: "Asia/Shanghai" } as const;
const shortFormat = new Intl.DateTimeFormat("zh-CN", { ...zone, hour: "2-digit", minute: "2-digit", hour12: false });
const dateFormat = new Intl.DateTimeFormat("zh-CN", { ...zone, year: "numeric", month: "2-digit", day: "2-digit" });
const monthDayFormat = new Intl.DateTimeFormat("zh-CN", { ...zone, month: "numeric", day: "numeric" });

export function time(value?: string | null) {
  return value ? shortFormat.format(new Date(value)) : "";
}

export function day(value?: string | null) {
  return value ? dateFormat.format(new Date(value)) : "—";
}

export function relativeDay(value: string) {
  return day(value) === day(new Date().toISOString()) ? time(value) : monthDayFormat.format(new Date(value));
}

export function currency(cents: number, code: string) {
  return new Intl.NumberFormat("zh-CN", { style: "currency", currency: code }).format(cents / 100);
}

export function accountStatus(status: string) {
  const names: Record<string, string> = { active: "正常", restricted: "受限", failed: "失败", suspended: "受限", archived: "已归档", paused: "已暂停", paid: "已支付", succeeded: "已支付", expired: "已过期", canceled: "已取消", cancelled: "已取消", pending: "待支付" };
  return names[status] ?? status;
}

export function PlanName({ plan }: { plan: string }) {
  const names: Record<string, string> = { pro: "Pro", team: "Team", free: "Free", business: "Business", enterprise: "Enterprise" };
  return <>{names[plan] ?? plan}</>;
}

export function Busy({ label = "加载中" }: { label?: string }) {
  return <span className="busy" role="status"><LoaderCircle size={16} />{label}</span>;
}

export function Feedback({ message, positive = false }: { message: string; positive?: boolean }) {
  const Icon = positive ? Check : CircleAlert;
  return <p className={`feedback${positive ? " feedback-success" : ""}`} role={positive ? "status" : "alert"}><Icon size={16} />{message}</p>;
}
