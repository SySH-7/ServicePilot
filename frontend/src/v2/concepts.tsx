import { Activity, ArrowDownRight, ArrowUpRight, BookOpen, ChevronDown, ChevronRight, CircleCheck, Command, Database, GitPullRequestArrow, Inbox, MessageSquare, Search, ShieldCheck } from "lucide-react";
import { useEffect, useState } from "react";
import { request, type Detail, type Session, type Ticket } from "../api";
import { Alert, Avatar, Brand, dateTime, Empty, Loading, Status } from "./ui";

export type Concept = "graphite" | "atelier" | "mission";

export function Concepts({ concept, session }: { concept: Concept; session: Session }) {
  const [tickets, setTickets] = useState<Ticket[] | null>(null);
  const [ticket, setTicket] = useState<Detail | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [selected, select] = useState(0);
  const [query, setQuery] = useState("");
  const [insight, setInsight] = useState(false);
  useEffect(() => {
    void request<Ticket[]>("/tickets").then(items => {
      setTickets(items);
      select((items.find(item => item.status === "pending_approval") ?? items[0])?.id ?? 0);
    }).catch(setError);
  }, []);
  useEffect(() => {
    if (!selected) return;
    const controller = new AbortController();
    void request<Detail>(`/tickets/${selected}`, { signal: controller.signal }).then(setTicket).catch(error => {
      if (!controller.signal.aborted) setError(error);
    });
    return () => controller.abort();
  }, [selected]);
  const isAtelier = concept === "atelier";
  const isMission = concept === "mission";
  const visible = tickets?.filter(item => `${item.code} ${item.title} ${item.customer.name}`.toLowerCase().includes(query.toLowerCase()));
  const latestRun = ticket?.runs.at(-1);
  const approval = ticket?.approvals.at(-1);
  const list = <section className="cp-queue" aria-label="工单队列">
    <header><h2>{isMission ? "工单监测" : "工单队列"}</h2><span>{tickets?.length ?? "—"}</span></header>
    {!isAtelier && <label className="cp-search"><Search size={15} /><input aria-label="搜索当前工单" placeholder="过滤工单" value={query} onChange={event => setQuery(event.target.value)} /><kbd>⌘ K</kbd></label>}
    {visible?.map(item => <button key={item.id} className={item.id === selected ? "current" : ""} onClick={() => select(item.id)}>
      {isAtelier && <Avatar text={item.customer.name} />}
      <span><small>{item.code}</small><b>{item.title}</b><em>{item.customer.name}</em></span><Status value={item.status} />
    </button>)}
    {!visible?.length && <Empty text="暂无匹配工单" />}
  </section>;
  const messages = <section className="cp-messages" aria-label="会话">
    <h3><MessageSquare size={16} />会话 <small>{ticket?.messages.length}</small></h3>
    {ticket?.messages.map(message => <article key={message.id} data-role={message.role}><Avatar text={message.role === "customer" ? ticket.customer.name : "Agent"} /><div><header><b>{message.role === "customer" ? ticket.customer.name : message.role === "assistant" ? "ServicePilot Agent" : "客服"}</b><time>{dateTime(message.created_at)}</time></header><p>{message.body}</p></div></article>)}
  </section>;
  const decision = <section className="cp-decision" aria-label="审批详情">
    <h3><ShieldCheck size={17} />{isMission ? "审批闸门" : "变更核对"}</h3>
    {approval ? <><Status value={approval.status} /><b>{approval.title}</b><p>{approval.reason}</p><div className="cp-diff"><span>自动续费</span><strong>{String(approval.before.auto_renew) === "true" ? "开启" : "关闭"} <ChevronRight size={13} /> {String(approval.after.auto_renew) === "true" ? "开启" : "关闭"}</strong></div></> : <p>这张工单没有审批记录。</p>}
    <h3><BookOpen size={16} />知识证据</h3>
    {latestRun?.evidence.map(item => <details key={item.document_id}><summary>{item.title}<ArrowUpRight size={13} /></summary><p>{item.excerpt}</p></details>)}
  </section>;
  const track = <section className="cp-track" aria-label="业务处理轨道">
    <header><h3><Activity size={17} />业务处理轨道</h3><span>{latestRun ? `Run #${latestRun.id}` : "暂无运行"}</span></header>
    <div className="cp-nodes">
      <div><CircleCheck size={20} /><b>客户请求</b><small>{ticket?.customer.name}</small></div>
      {latestRun && <div><Database size={20} /><b>信息核验</b><small>{latestRun.steps.length} 次工具调用</small></div>}
      {!!latestRun?.evidence.length && <div><BookOpen size={20} /><b>知识证据</b><small>{latestRun.evidence.length} 条引用</small></div>}
      {approval && <div data-pending={approval.status === "pending"}><ShieldCheck size={20} /><b>操作审批</b><small>{approval.title}</small></div>}
    </div>
  </section>;

  return <main className={`sp-concept cp-${concept}`}>
    <header className="cp-top"><Brand /><div className="cp-space">{session.workspace}<ChevronDown size={13} /></div><nav aria-label="设计概念">
      <a aria-current={concept === "graphite" ? "page" : undefined} href="?concept=graphite">Graphite</a>
      <a aria-current={isAtelier ? "page" : undefined} href="?concept=atelier">Atelier</a>
      <a aria-current={isMission ? "page" : undefined} href="?concept=mission">Mission Control</a>
    </nav><Avatar text={session.name} /></header>
    <Alert value={error} />
    {!tickets ? <Loading /> : (
      <div className="cp-body">
        {concept === "graphite" && <aside className="cp-rail" aria-label="工作区"><div><Inbox size={17} />收件箱<small>{tickets.length}</small></div><div><GitPullRequestArrow size={17} />审批</div><div><BookOpen size={17} />知识资源</div><div><Activity size={17} />执行记录</div></aside>}
        {isAtelier && <section className="cp-intro"><p>客户服务工作区</p><h1>服务记录</h1><label><Search size={16} /><input aria-label="搜索当前工单" placeholder="查找记录" value={query} onChange={event => setQuery(event.target.value)} /></label></section>}
        {list}
        <div className="cp-focus">
          {ticket ? <><header className="cp-ticket-head"><div><span>{ticket.code}<ArrowDownRight size={15} /></span><h1>{ticket.title}</h1></div><Status value={ticket.status} /></header>
            {!isAtelier && track}
            {isMission ? <div className="cp-review-grid">{decision}{messages}</div> : messages}
            {isAtelier && <><button className="sp-button" onClick={() => setInsight(value => !value)} aria-expanded={insight} type="button"><Command size={15} />{insight ? "收起审批依据" : "查看审批依据"}</button>{insight && decision}</>}
          </> : <Empty text="选择一张工单" />}
        </div>
        {concept === "graphite" && ticket && decision}
      </div>
    )}
  </main>;
}
