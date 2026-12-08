import { ArrowLeft, ArrowRight, BookOpen, Box, ChevronDown, Clock3, Filter, History, Inbox, MessageCircle, MessageSquare, Plus, Search, Send, ShieldCheck, Sparkles, Tag, UserRound, X } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import type { Customer } from "../api";
import { type Draft, type Evidence, type Member, type Page, type Run, type Session, type Ticket, type TicketDetail, searchParams, terminalRuns, useResource, useRunEvents, write } from "./api";
import { ApprovalView, Propose } from "./review";
import { BusinessTrack, RunDetails } from "./runs";
import { Alert, Avatar, dateTime, Dialog, Empty, Json, Loading, money, Status } from "./ui";

const states: [string,string][] = [["","全部工单"],["open","处理中"],["pending_approval","待审批"],["waiting_staff","待人工"],["waiting_customer","待客户"],["reply_sent","已回复"],["confirmed","客户已确认"],["archived","已归档"]];
const priorities = [["","所有优先级"],["high","高优先"],["normal","普通"],["low","低优先"]];

function CreateTicket({ onClose, onDone }: { onClose: () => void; onDone: (item: TicketDetail) => void }) {
  const customers = useResource<Page<Customer>>("/v2/business/customers?page=1&page_size=100");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = Object.fromEntries(new FormData(event.currentTarget));
    setBusy(true); setError(null);
    try {
      onDone(await write<TicketDetail>("/v2/tickets", { ...form, customer_id: Number(form.customer_id) }));
      onClose();
    } catch (problem) { setError(problem); }
    finally { setBusy(false); }
  }
  return <Dialog title="新建工单" onClose={() => { if (!busy) onClose(); }}><form className="sp-form" onSubmit={create}>
    <label>客户<select name="customer_id" defaultValue="" required><option value="" disabled>选择已有客户</option>{customers.data?.items.map(item => <option key={item.id} value={item.id}>{item.name} · {item.email}</option>)}</select></label>
    {!customers.busy && !customers.data?.items.length && <a href="#customers" onClick={onClose}>登记新客户</a>}
    <Alert value={customers.error} />
    <label>主题<input name="title" maxLength={160} required autoFocus /></label>
    <label>客户问题<textarea name="body" rows={4} maxLength={6000} required /></label>
    <label>优先级<select name="priority" defaultValue="normal">{priorities.slice(1).map(([id, name]) => <option key={id} value={id}>{name}</option>)}</select></label>
    <Alert value={error} /><footer><button className="sp-button" type="button" disabled={busy} onClick={onClose}>取消</button><button className="sp-button sp-primary" disabled={busy}>创建工单</button></footer>
  </form></Dialog>;
}

export function Workbench({ session, selection }: { session: Session; selection?: number }) {
  const [filter, setFilter] = useState({ q: "", status: "", priority: "", assignee_id: "", label: "" });
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [advanced, setAdvanced] = useState(false);
  const [create, setCreate] = useState(false);
  const members = useResource<Member[] | Page<Member>>("/v2/members");
  const source = useResource<Page<Ticket>>(`/v2/tickets?${searchParams({ ...filter, page, page_size: 20 })}`);
  const rows = source.data?.items ?? [];
  const ticketId = selection ?? rows.find(item => item.pending_approval)?.id ?? rows[0]?.id;
  const detail = useResource<TicketDetail>(ticketId ? `/v2/tickets/${ticketId}` : null);
  const allMembers = Array.isArray(members.data) ? members.data : members.data?.items ?? [];
  function updateFilter(field: keyof typeof filter, value: string) {
    setPage(1);
    setFilter(current => ({ ...current, [field]: value }));
  }
  function refetch() { detail.refresh(); source.refresh(); }
  useEffect(() => {
    const onFocus = () => {
      if (document.visibilityState !== "visible") return;
      detail.refresh();
      source.refresh();
    };
    window.addEventListener("focus", onFocus);
    return () => window.removeEventListener("focus", onFocus);
  }, [detail.refresh, source.refresh]);
  useEffect(() => {
    const listen = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k" && !document.querySelector("dialog[open]")) {
        const field = document.getElementById("sp-ticket-search");
        if (field) { event.preventDefault(); field.focus(); }
      }
    };
    window.addEventListener("keydown", listen);
    return () => window.removeEventListener("keydown", listen);
  }, []);
  return <div className={`sp-workbench ${selection ? "sp-is-selected" : ""}`}>
    <section className="sp-queue" aria-label="工单队列">
      <header className="sp-queue-top"><div><h1><Inbox size={19} />工单收件箱</h1>{source.data && <span className="sp-kv">{source.data.total} 张工单</span>}</div><button type="button" className="sp-button sp-primary" onClick={() => setCreate(true)}><Plus size={16} />新建</button></header>
      <form className="sp-queue-search" onSubmit={event => { event.preventDefault(); updateFilter("q", q.trim()); }}>
        <label><Search size={15} /><input id="sp-ticket-search" aria-label="搜索工单" placeholder="搜索编号、主题或客户" value={q} onChange={event => setQ(event.target.value)} /><kbd>⌘ K</kbd></label>
        <button className="sp-button" type="submit">搜索</button>
        {filter.q && <button type="button" className="sp-icon-button" aria-label="清除搜索" onClick={() => { setQ(""); updateFilter("q",""); }}><X size={15} /></button>}
      </form>
      <div className="sp-queue-filter"><select aria-label="筛选工单状态" className="sp-field" value={filter.status} onChange={event => updateFilter("status",event.target.value)}>{states.map(([value,name]) => <option key={value} value={value}>{name}</option>)}</select><button type="button" className="sp-button" aria-expanded={advanced} onClick={() => setAdvanced(value => !value)}><Filter size={14} />筛选</button></div>
      {advanced && <form className="sp-form sp-facets" onSubmit={event => { event.preventDefault(); updateFilter("label", String(new FormData(event.currentTarget).get("label")).trim()); }}>
        <label>优先级<select value={filter.priority} onChange={event => updateFilter("priority",event.target.value)}>{priorities.map(([value,name]) => <option key={value} value={value}>{name}</option>)}</select></label>
        <label>负责人<select value={filter.assignee_id} onChange={event => updateFilter("assignee_id",event.target.value)}><option value="">所有人</option>{allMembers.map(member => <option value={member.id} key={member.id}>{member.name}</option>)}</select></label>
        <label>标签<input name="label" defaultValue={filter.label} /></label><button className="sp-button" type="submit">应用标签</button>
      </form>}
      <div className="sp-scroll sp-list">
        <Alert value={source.error} />
        {Boolean(source.error) && <div className="sp-queue-retry"><button className="sp-button" onClick={source.refresh}>重试加载</button></div>}
        {source.busy && !source.data ? <Loading /> : !source.error && !rows.length ? <Empty text="没有匹配的工单" caption="可更改搜索或筛选条件。" /> : rows.map(item => <a href={`#tickets/${item.id}`} onClick={() => { if (item.id === ticketId) detail.refresh(); }} data-active={item.id === ticketId} key={item.id} aria-current={item.id === ticketId ? "page" : undefined}><div><small>{item.code}</small><b>{item.title}</b><em>{item.customer.name}</em></div><div className="sp-queue-states"><Status value={item.status} />{item.pending_approval && <span className="sp-review-signal"><ShieldCheck size={12} />待独立审批</span>}</div></a>)}
      </div>
      {source.data && source.data.total > source.data.page_size && <div className="sp-pager"><button className="sp-button" disabled={page <= 1} onClick={() => setPage(value => value - 1)}>上一页</button><span>第 {page} 页</span><button className="sp-button" disabled={page * source.data.page_size >= source.data.total} onClick={() => setPage(value => value + 1)}>下一页</button></div>}
    </section>
    <section className="sp-case" aria-label="工单处理">
      <Alert value={detail.error} />
      {detail.data ? <TicketWorkspace key={detail.data.id} ticket={detail.data} session={session} members={allMembers} setTicket={detail.setData} reload={refetch} /> : ticketId && detail.busy ? <Loading /> : <Empty text="选择一张工单" caption="查看对话、执行轨迹和处理结果。" />}
    </section>
    {create && <CreateTicket onClose={() => setCreate(false)} onDone={item => { location.hash = `tickets/${item.id}`; source.refresh(); }} />}
  </div>;
}

function evidenceKey(draftId: number, source: Evidence, index: number) {
  return `${draftId}-${source.citation ?? source.document_id ?? index}`;
}

function DraftText({ draft, onEvidence }: { draft: Draft; onEvidence: (key: string) => void }) {
  return <p>{draft.body.split(/(\[K\d+v\d+\])/g).map((part, index) => {
    const citation = part.slice(1, -1);
    const source = draft.evidence?.find(item => item.citation === citation);
    return source ? <button key={index} type="button" className="sp-inline-citation" onClick={() => onEvidence(evidenceKey(draft.id, source, index))} aria-label={`查看引用 ${citation} ${source.title ?? ""}`}>{part}</button> : part;
  })}</p>;
}

type TicketTab = "conversation" | "execution" | "evidence" | "audit";
const ticketTabs = [
  ["conversation","客户会话",MessageSquare],["execution","运行记录",Clock3],
  ["evidence","证据与审批",ShieldCheck],["audit","活动记录",History],
] as const;

function TicketWorkspace({ ticket, session, members, reload, setTicket }: { ticket: TicketDetail; session: Session; members: Member[]; reload: () => void; setTicket: (ticket: TicketDetail) => void }) {
  const [tab, setTab] = useState<TicketTab>("conversation");
  const [citation, setCitation] = useState<string | null>(null);
  const [proposal, setProposal] = useState(false);
  const [details, setDetails] = useState(false);
  const [texts, setTexts] = useState({ reply: "", note: "" });
  const [waitForCustomer, setWaitForCustomer] = useState(false);
  const [kind, setKind] = useState<"reply" | "note">("reply");
  const reply = texts[kind];
  const locked = ticket.status === "archived" || ticket.status === "confirmed";
  const [draftId, setDraftId] = useState<number | undefined>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [notice, setNotice] = useState("");
  const [runId, setRunId] = useState<number | null>(null);
  const [instructionDialog, setInstructionDialog] = useState(false);
  const startKey = useRef<{ instruction?: string; id: string } | undefined>(undefined);
  const runs = useResource<Page<Run>>(`/v2/runs?ticket_id=${ticket.id}&page_size=12`);
  const activeRunId = runId ?? runs.data?.items[0]?.id ?? null;
  const current = useResource<Run>(activeRunId ? `/v2/runs/${activeRunId}` : null);
  const run = current.data ?? runs.data?.items.find(item => item.id === activeRunId);
  function onTerminal() { reload(); runs.refresh(); current.refresh(); }
  const { events, state } = useRunEvents(activeRunId, onTerminal);
  const runActive = run ? !terminalRuns.includes(run.status) : false;
  const draft = ticket.drafts?.find(item => item.state === "pending");
  const pending = ticket.approvals?.find(item => item.status === "pending");
  const history = ticket.approvals ?? [];
  const candidate = pending ?? history[0];
  const sources = (ticket.drafts ?? []).filter(item => item.evidence?.length);
  useEffect(() => {
    if (!citation || tab !== "evidence") return;
    const node = document.getElementById(`sp-evidence-${citation}`);
    node?.scrollIntoView({ block: "nearest" });
    node?.querySelector("summary")?.focus({ preventScroll: true });
  }, [citation, tab]);

  async function mutate(path: string, data: unknown, method = "POST") {
    setBusy(true);
    setError(null);
    setNotice("");
    try {
      const result = await write<TicketDetail>(path, data, method);
      if (result?.id) setTicket(result);
      reload();
      return true;
    } catch (problem) { setError(problem); return false; }
    finally { setBusy(false); }
  }
  async function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const body = reply.trim();
    if (!body) return;
    if (await mutate(`/v2/tickets/${ticket.id}/messages`, { body, kind, ...(draftId && kind === "reply" ? { draft_id: draftId } : {}), ...(kind === "reply" && waitForCustomer ? { wait_for_customer: true } : {}) })) {
      setTexts(previous => ({ ...previous, [kind]: "" }));
      if (kind === "reply") { setDraftId(undefined); setWaitForCustomer(false); }
      setNotice(kind === "reply" ? "正式回复已发送给客户。" : "内部备注已保存。");
    }
  }
  async function start(instruction?: string) {
    setBusy(true); setError(null);
    if (!startKey.current || startKey.current.instruction !== instruction) startKey.current = { instruction, id: crypto.randomUUID() };
    try {
      const item = await write<Run>(`/v2/tickets/${ticket.id}/runs`, instruction ? { instruction } : {}, "POST", startKey.current.id);
      startKey.current = undefined;
      setRunId(item.id); setTab("execution"); setInstructionDialog(false); runs.refresh();
    } catch (problem) { setError(problem); }
    finally { setBusy(false); }
  }
  function useDraft(draft: Draft) { setKind("reply"); setDraftId(draft.id); setWaitForCustomer(draft.kind === "clarification"); setTexts(previous => ({ ...previous, reply: draft.body })); }
  async function update(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const assignee = form.get("assignee_id");
    await mutate(`/v2/tickets/${ticket.id}`, { priority: form.get("priority"), assignee_id: assignee ? Number(assignee) : null, labels: String(form.get("labels") ?? "").split(/[,，]/).map(item => item.trim()).filter(Boolean) }, "PATCH");
  }

  return <div className="sp-task">
    <header className="sp-case-head">
      <div className="sp-case-eyebrow"><a href="#tickets" className="sp-mobile-back"><ArrowLeft size={15} />收件箱</a><span className="sp-kv">{ticket.code}</span><span className="sp-dot" /><span>{ticket.customer.name}</span>{ticket.mode === "manual" && <Status value="manual" />}</div>
      <div className="sp-case-title"><h2>{ticket.title}</h2><Status value={ticket.status} />{pending && <button className="sp-review-signal" type="button" onClick={() => setTab("evidence")}><ShieldCheck size={12} />待独立审批</button>}</div>
      <div className="sp-case-tools">
        <Status value={ticket.priority} />
        {ticket.labels?.map(label => <span className="sp-label-tag" key={label}><Tag size={11} />{label}</span>)}
        <button type="button" className="sp-button" aria-expanded={details} onClick={() => setDetails(value => !value)}><UserRound size={14} />客户与分配 <ChevronDown size={12} /></button>
        <button type="button" className="sp-button" onClick={() => setProposal(true)} disabled={locked}><ShieldCheck size={14} />业务提案</button>
      </div>
    </header>
    {details && <section className="sp-case-properties"><div><h3>{ticket.customer.name}</h3><p>{ticket.customer.email}</p>
      <p><Box size={14} />{ticket.subscription ? `${ticket.subscription.plan} · 自动续费${ticket.subscription.auto_renew ? "开启" : "关闭"}` : "暂无订阅"}</p>
      {ticket.orders?.map(item => <p key={item.id}><span className="sp-kv">{item.code}</span> {money(item.amount_cents,item.currency)}</p>)}
    </div><form className="sp-form" onSubmit={update}>
      <label>负责人<select name="assignee_id" defaultValue={ticket.assignee_id ?? ""}><option value="">未分配</option>{members.map(member => <option value={member.id} key={member.id}>{member.name}</option>)}</select></label>
      <label>优先级<select name="priority" defaultValue={ticket.priority}>{priorities.slice(1).map(([value,name]) => <option value={value} key={value}>{name}</option>)}</select></label>
      <label>标签<input name="labels" defaultValue={(ticket.labels ?? []).join("，")} placeholder="用逗号分隔" /></label><button className="sp-button" disabled={busy}>保存分配</button>
    </form></section>}
    <BusinessTrack ticket={ticket} run={run} events={events} select={setTab} />
    <nav className="sp-tabs" aria-label="工单工作区">
      {ticketTabs.map(([value,name,Icon]) => <button key={value} type="button" aria-pressed={value === tab} onClick={() => setTab(value)}><Icon size={15} />{name}{value === "evidence" && pending && <i />}</button>)}
    </nav>
    <div className="sp-task-content">
      <Alert value={error} />
      {notice && <p className="sp-help sp-sent" role="status">{notice}</p>}
      {tab === "conversation" && <>
        <div className="sp-messages">
          {!ticket.messages.length && <Empty text="暂无客户消息" />}
          {ticket.messages.map(message => {
            const historicDraft = message.role === "assistant" || message.kind === "draft";
            const internal = message.kind === "note" || historicDraft;
            const sender = message.author_name ?? message.author ?? members.find(member => member.id === message.author_id)?.name ?? (message.role === "customer" ? ticket.customer.name : historicDraft ? "旧版 Agent" : internal ? "内部记录" : message.role === "system" ? "ServicePilot" : "客服");
            return <article key={message.id} data-internal={internal} data-historic={historicDraft}><Avatar text={sender} /><div><header><b>{sender}</b>{internal && <span className="sp-message-kind">{historicDraft ? "历史草稿 · 未发送" : "内部备注"}</span>}<time>{dateTime(message.created_at)}</time></header><p>{message.body}</p></div></article>;
          })}
        </div>
        {draft && <section className="sp-draft"><header><h3><Sparkles size={16} />{draft.kind === "clarification" ? "澄清草稿" : "Agent 回复草稿"}</h3><button type="button" className="sp-button" onClick={() => useDraft(draft)}>审核并编辑 <ArrowRight size={15} /></button></header><DraftText draft={draft} onEvidence={key => { setCitation(key); setTab("evidence"); }} /></section>}
        <form className="sp-form sp-composer" onSubmit={send}>
          <div className="sp-composer-modes"><button type="button" aria-pressed={kind === "reply"} onClick={() => setKind("reply")}><MessageCircle size={15} />正式回复</button><button type="button" aria-pressed={kind === "note"} onClick={() => setKind("note")}><History size={15} />内部备注</button></div>
          <label className="sp-compose-label"><span>{kind === "reply" ? "发送给客户" : "仅工作空间成员可见"}</span><textarea aria-label={kind === "reply" ? "正式回复内容" : "内部备注内容"} value={reply} required rows={4} maxLength={6000} disabled={locked} onChange={event => setTexts(previous => ({ ...previous, [kind]: event.target.value }))} placeholder={kind === "reply" ? "编辑客户可见的回复…" : "补充内部处理说明…"} /></label>
          <footer>{kind === "reply" && <label className="sp-check sp-help"><input type="checkbox" checked={waitForCustomer} onChange={event => setWaitForCustomer(event.target.checked)} disabled={locked} />等候客户补充</label>}{kind === "reply" && draftId && <span className="sp-help">草稿 #{draftId}</span>}<button disabled={busy || !reply.trim() || locked} className="sp-button sp-primary"><Send size={15} />{kind === "reply" ? "发送回复" : "保存备注"}</button></footer>
        </form>
      </>}
      {tab === "execution" && <>
        <div className="sp-filters">{runs.data?.items.map(item => <button className="sp-button" type="button" data-active={activeRunId === item.id} key={item.id} onClick={() => setRunId(item.id)}>#{item.id}<Status value={item.status} /></button>)}</div>
        <Alert value={runs.error ?? current.error} />
        {run ? <RunDetails key={run.id} run={run} events={events} state={state} onUpdated={item => { setRunId(item.id); current.setData(item); runs.refresh(); }} /> : <Empty text="暂无 Agent 运行" caption="启动后，事件会随着执行过程更新。" />}
      </>}
      {tab === "evidence" && <div className="sp-case-evidence">
        {!!sources.length && <section className="sp-sheet"><h3><BookOpen size={16} />证据快照</h3>{sources.map(source => <div key={source.id} className="sp-evidence-group">
          <small className="sp-kv">草稿 #{source.id} · {dateTime(source.created_at)}</small>
          {source.evidence?.map((item,index) => {
            const key = evidenceKey(source.id, item, index);
            return <details className="sp-disclosure" id={`sp-evidence-${key}`} data-highlight={citation === key} key={key} open={citation === key || undefined}>
              <summary>{item.citation && <span className="sp-kv">{item.citation}</span>}{item.title ?? `证据 ${index + 1}`}{item.revision && <span className="sp-kv">v{item.revision}</span>}</summary>
              {item.section && <small>{item.section}</small>}<p>{item.excerpt ?? item.body}</p>
            </details>;
          })}
        </div>)}</section>}
        {history.length ? history.map(item => <div className="sp-sheet" key={item.id}><ApprovalView approval={item} session={session} changed={reload} /></div>) : !sources.length && <Empty text="暂无证据或审批" />}
      </div>}
      {tab === "audit" && <div className="sp-audit">{ticket.audit?.length ? ticket.audit.map(item => <details className="sp-disclosure" key={item.id}><summary><span>{item.event}</span><time>{dateTime(item.created_at)}</time></summary>{item.actor && <p>{item.actor}</p>}<Json value={item.details} /></details>) : <Empty text="暂无历史活动" />}</div>}
    </div>
    <footer className="sp-case-foot">
      <div>{candidate && <button type="button" className="sp-button" onClick={() => setTab("evidence")}><ShieldCheck size={14} />{candidate.status === "pending" ? "查看待审提案" : candidate.status === "draft" ? "核对业务提案" : "查看审批结果"}</button>}
      {!runActive && !locked && ticket.mode !== "manual" && <button type="button" className="sp-button sp-primary" disabled={busy} onClick={() => void start()}><Sparkles size={15} />运行 Agent</button>}
      {runActive && <button type="button" className="sp-button" onClick={() => setTab("execution")}><Clock3 size={15} />查看实时运行</button>}
      {!runActive && !locked && ticket.mode !== "manual" && <button type="button" className="sp-icon-button" aria-label="补充运行指令" onClick={() => setInstructionDialog(true)}><ChevronDown size={16} /></button>}
      </div>
      <div>{ticket.status === "confirmed" && <button type="button" className="sp-button" disabled={busy} onClick={() => void mutate(`/v2/tickets/${ticket.id}`, { status: "archived" }, "PATCH")}>归档</button>}
      {locked && <button type="button" className="sp-button" disabled={busy} onClick={() => void mutate(`/v2/tickets/${ticket.id}`, { status: "open" }, "PATCH")}>重新打开</button>}
      {!locked && <button type="button" className="sp-button" disabled={busy} onClick={() => void mutate(`/v2/tickets/${ticket.id}`, { mode: ticket.mode === "manual" ? "agent" : "manual" }, "PATCH")}>{ticket.mode === "manual" ? "恢复 Agent 协作" : "人工接管"}</button>}</div>
    </footer>
    {proposal && <Propose ticket={ticket} onClose={() => setProposal(false)} onDone={() => { reload(); setTab("evidence"); }} />}
    {instructionDialog && <Dialog title="补充运行指令" onClose={() => { if (!busy) setInstructionDialog(false); }}><form className="sp-form" onSubmit={event => { event.preventDefault(); void start(String(new FormData(event.currentTarget).get("instruction")).trim()); }}><label>附加处理要求<textarea rows={4} name="instruction" maxLength={1000} /></label><Alert value={error} /><footer><button className="sp-button sp-primary" disabled={busy}>启动运行</button></footer></form></Dialog>}
  </div>;
}
