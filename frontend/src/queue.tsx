import { Check, ClipboardList, Plus, Search, X } from "lucide-react";
import { useEffect, useRef } from "react";
import { type Status, type Ticket } from "./api";
import { Busy, Feedback, relativeDay, stateNames, StatusMark } from "./presentation";

export type Filter = Status | "all";
type QueueProps = {
  tickets: Ticket[];
  visible: Ticket[];
  filter: Filter;
  query: string;
  selected?: number;
  busy: boolean;
  error: string;
  onRetry: () => void;
  onFilter: (filter: Filter) => void;
  onQuery: (query: string) => void;
  onSelect: (id: number) => void;
  onCreate: () => void;
};
const quickFilters: { key: Filter; label: string }[] = [
  { key: "all", label: "全部" },
  { key: "pending_approval", label: stateNames.pending_approval },
  { key: "needs_human", label: stateNames.needs_human },
];

export function Queue(props: QueueProps) {
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {
    function search(event: KeyboardEvent) {
      if (event.key === "k" && (event.metaKey || event.ctrlKey) && !document.querySelector("dialog[open]") && input.current?.offsetParent) {
        event.preventDefault();
        input.current.focus();
      }
    }
    window.addEventListener("keydown", search);
    return () => window.removeEventListener("keydown", search);
  }, []);

  return (
    <aside className="queue" aria-label="工单队列">
      <div className="queue-top">
        <div className="queue-title">
          <h2>工单队列 <span className="count">{props.tickets.length}</span></h2>
          <button type="button" className="icon-button queue-create" onClick={props.onCreate} aria-label="新建工单" title="新建工单"><Plus size={19} /></button>
        </div>
        <label className="queue-search">
          <Search size={16} />
          <span className="sr-only">搜索工单</span>
          <input ref={input} value={props.query} onChange={(event) => props.onQuery(event.target.value)} placeholder="搜索工单或客户" />
          {props.query ? <button type="button" className="icon-button tiny" aria-label="清除搜索" onClick={() => props.onQuery("")}><X size={14} /></button> : <kbd aria-hidden="true">⌘ K</kbd>}
        </label>
        <div className="queue-filters" aria-label="按状态筛选">
          {quickFilters.map(({ key, label }) => (
            <button type="button" key={key} className={props.filter === key ? "selected" : ""} aria-pressed={props.filter === key} onClick={() => props.onFilter(key)}>
              {label}{key !== "all" && <span>{props.tickets.filter((ticket) => ticket.status === key).length}</span>}
            </button>
          ))}
        </div>
      </div>
      <div className="queue-sort"><span>最近更新</span><span>{props.visible.length} 张工单</span></div>
      <div className="queue-list">
        {props.busy && <div className="panel-state"><Busy label="正在加载工单" /></div>}
        {!props.busy && props.error && <div className="panel-state"><Feedback message={props.error} /><button type="button" className="button" onClick={props.onRetry}>重试</button></div>}
        {!props.busy && !props.error && !props.visible.length && <div className="panel-state"><ClipboardList size={22} /><strong>{props.tickets.length ? "没有匹配的工单" : "还没有工单"}</strong><p>{props.tickets.length ? "调整搜索词或状态筛选。" : "新建工单后可以开始处理。"}</p></div>}
        {props.visible.map((ticket) => (
          <button type="button" key={ticket.id} className={`ticket-row${props.selected === ticket.id ? " selected" : ""}`} aria-current={props.selected === ticket.id ? "true" : undefined} onClick={() => props.onSelect(ticket.id)}>
            <span className="ticket-row-top"><span className="mono">{ticket.code}</span><time dateTime={ticket.updated_at}>{relativeDay(ticket.updated_at)}</time></span>
            <strong>{ticket.title}</strong>
            <span className="ticket-row-bottom"><span className="customer-name">{ticket.customer.name}</span><StatusMark status={ticket.status} /></span>
          </button>
        ))}
      </div>
      <div className="queue-footer"><Check size={13} />按最近更新时间排列</div>
    </aside>
  );
}
