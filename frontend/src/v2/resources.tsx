import { ArrowRight, BookOpenCheck, Building2, CircleCheck, Clock3, FilePlus2, Plus, RefreshCw, Search, ShieldCheck, UsersRound } from "lucide-react";
import { useState, type FormEvent, type ReactNode } from "react";
import type { Customer } from "../api";
import { type Member, type Order, type Page, type Session, type Subscription, useResource, write, searchParams } from "./api";
import { Alert, Avatar, dateTime, Dialog, Empty, Json, Loading, money, PanelHead, Status, statusName } from "./ui";

type Article = { id: number; title: string; category: string; tags: string[]; body: string; status: string; revision: number; published_revision: number | null; updated_at: string; versions?: Omit<Article,"versions">[] };
type CustomerDetail = { customer: Customer; subscription: Subscription | null; orders: Order[]; refunds: { id: number; order_code: string; amount_cents: number; currency: string }[] };

function SearchForm({ label, onSearch }: { label: string; onSearch: (term: string) => void }) {
  return <form className="sp-resource-search" onSubmit={event => { event.preventDefault(); onSearch(String(new FormData(event.currentTarget).get("q")).trim()); }}>
    <label><Search size={15} /><input name="q" aria-label={label} placeholder={label} /></label><button className="sp-button">搜索</button>
  </form>;
}

function Pager({ total, page, size, setPage }: { total: number; page: number; size: number; setPage: (page: number) => void }) {
  if (total <= size) return null;
  return <div className="sp-pager"><button type="button" className="sp-button" disabled={page <= 1} onClick={() => setPage(page - 1)}>上一页</button><span>第 {page} 页</span><button type="button" className="sp-button" disabled={page * size >= total} onClick={() => setPage(page + 1)}>下一页</button></div>;
}

export function Knowledge({ session }: { session: Session }) {
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const [page, setPage] = useState(1);
  const [selected, select] = useState<number>();
  const [editing, setEditing] = useState<Article | null>();
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const list = useResource<Page<Article>>(`/v2/knowledge?${searchParams({ q, status, page, page_size: 20 })}`);
  const id = selected ?? list.data?.items[0]?.id;
  const detail = useResource<Article>(id ? `/v2/knowledge/${id}` : null);
  const article = detail.data;
  const reviewer = session.role === "reviewer";
  async function change(next: "draft" | "published" | "archived") {
    if (!article) return;
    setBusy(true); setError(null); setNote("");
    try {
      detail.setData(await write<Article>(`/v2/knowledge/${article.id}/status`, { status: next }));
      list.refresh();
      setNote(next === "published" ? "当前版本已发布。" : next === "archived" ? "文档已归档。" : "文档已回到草稿状态。");
    } catch (problem) { setError(problem); }
    finally { setBusy(false); }
  }
  return <div className="sp-page"><PanelHead title="知识库" description="管理可被 Agent 检索的已发布版本。" action={reviewer && <button type="button" className="sp-button sp-primary" onClick={() => setEditing(null)}><Plus size={15} />新增文档</button>} />
    <div className="sp-filters"><SearchForm label="搜索标题或内容" onSearch={value => { setQ(value); select(undefined); setPage(1); }} /><select className="sp-field" aria-label="文档状态" value={status} onChange={event => { setStatus(event.target.value); select(undefined); setPage(1); }}><option value="">全部状态</option><option value="published">已发布</option><option value="draft">草稿</option><option value="archived">已归档</option></select></div>
    <Alert value={list.error} />
    <div className="sp-detail-grid"><section className="sp-sheet"><div className="sp-list">{list.data?.items.length ? list.data.items.map(item => <button type="button" key={item.id} data-active={item.id === id} onClick={() => { select(item.id); setNote(""); }}><div><small>{item.category || "未分类"} · REV {item.revision}</small><b>{item.title}</b><em>{item.tags?.join(" · ") || dateTime(item.updated_at)}</em></div><Status value={item.status} /></button>) : list.busy ? <Loading /> : <Empty text="暂无匹配文档" />}</div><Pager total={list.data?.total ?? 0} page={page} size={20} setPage={value => { select(undefined); setPage(value); }} /></section>
    <section className="sp-sheet"><Alert value={detail.error ?? error} />{article ? <div className="sp-resource-detail">
      <header><div><small className="sp-kv">{article.category || "未分类"} / REV {article.revision}</small><h2>{article.title}</h2></div><Status value={article.status} /></header>
      <div className="sp-narrow"><span>当前版本 {article.revision}</span><span>已发布版本 {article.published_revision ?? "—"}</span><span>{article.tags?.join(" · ")}</span></div>
      <div className="sp-document">{article.body}</div>
      {!!article.versions?.length && <details className="sp-disclosure"><summary>版本记录 ({article.versions.length})</summary>{article.versions.map(item => <details className="sp-disclosure" key={item.revision}><summary>Rev {item.revision} · {item.title}</summary><p>{item.body}</p></details>)}</details>}
      {note && <p className="sp-sent" role="status"><CircleCheck size={15} />{note}</p>}
      {reviewer && <footer><button className="sp-button" type="button" onClick={() => setEditing(article)}>编辑为新版本</button>{article.status !== "archived" && <button type="button" className="sp-button" disabled={busy} onClick={() => void change("archived")}>归档</button>}{article.status === "archived" && <button type="button" className="sp-button" disabled={busy} onClick={() => void change("draft")}>恢复草稿</button>}{article.published_revision !== article.revision && <button type="button" className="sp-button sp-primary" disabled={busy} onClick={() => void change("published")}><BookOpenCheck size={15} />发布当前版本</button>}</footer>}
    </div> : detail.busy ? <Loading /> : <Empty text="选择一篇文档" />}</section></div>
    {editing !== undefined && <Editor title={editing ? "保存知识新版本" : "新增知识草稿"} onClose={() => setEditing(undefined)} onWrite={async form => {
      const article = await write<Article>(editing ? `/v2/knowledge/${editing.id}` : "/v2/knowledge", {
        title: String(form.get("title")), category: String(form.get("category")), body: String(form.get("body")), tags: String(form.get("tags")).split(/[,，]/).map(item => item.trim()).filter(Boolean),
      }, editing ? "PUT" : "POST");
      select(article.id); list.refresh(); detail.refresh();
    }}><label>标题<input name="title" defaultValue={editing?.title} required autoFocus /></label><label>分类<input name="category" defaultValue={editing?.category ?? "帮助中心"} required /></label><label>标签<input name="tags" defaultValue={editing?.tags?.join("，")} placeholder="用逗号分隔" /></label><label>正文<textarea name="body" rows={8} defaultValue={editing?.body} required /></label></Editor>}
  </div>;
}

function Editor({ title, onClose, onWrite, children }: { title: string; onClose: () => void; onWrite: (form: FormData) => Promise<void>; children: ReactNode }) {
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    setBusy(true); setError(null);
    try { await onWrite(data); onClose(); }
    catch (problem) { setError(problem); }
    finally { setBusy(false); }
  }
  return <Dialog title={title} onClose={() => { if (!busy) onClose(); }}><form className="sp-form" onSubmit={submit}>{children}<Alert value={error} /><footer><button type="button" className="sp-button" disabled={busy} onClick={onClose}>取消</button><button className="sp-button sp-primary" disabled={busy}>{busy ? "保存中…" : "保存"}</button></footer></form></Dialog>;
}

export function Customers({ session }: { session: Session }) {
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [selected, select] = useState<number>();
  const [form, setForm] = useState<"customer" | "order" | "subscription" | null>(null);
  const list = useResource<Page<Customer>>(`/v2/business/customers?${searchParams({ q, page, page_size: 20 })}`);
  const id = selected ?? list.data?.items[0]?.id;
  const detail = useResource<CustomerDetail>(id ? `/v2/business/customers/${id}` : null);
  const manager = session.role === "reviewer";
  const data = detail.data;
  async function register(fields: FormData) {
    const values = Object.fromEntries(fields);
    if (form === "customer") {
      const result = await write<Customer>("/v2/business/customers", { ...values, portal_password: values.portal_password || null });
      select(result.id);
      list.refresh();
    } else if (form === "order") {
      await write(`/v2/business/customers/${id}/orders`, { code: values.code, amount_cents: Math.round(Number(values.amount) * 100), currency: values.currency, status: values.status });
    } else if (form === "subscription") {
      await write(`/v2/business/customers/${id}/subscription`, { plan: values.plan, auto_renew: values.auto_renew === "on", renews_at: values.renews_at ? new Date(String(values.renews_at)).toISOString() : null }, "PUT");
    }
    detail.refresh();
  }
  return <div className="sp-page"><PanelHead title="客户与业务数据" description="登记合成账户，查阅订阅、订单与退款记录。" action={manager && <button className="sp-button sp-primary" onClick={() => setForm("customer")}><Plus size={15} />登记客户</button>} />
    <div className="sp-filters"><SearchForm label="搜索客户" onSearch={value => { setQ(value); select(undefined); setPage(1); }} /></div>
    <Alert value={list.error} />
    <div className="sp-detail-grid"><section className="sp-sheet"><div className="sp-list">{list.data?.items.length ? list.data.items.map(item => <button type="button" key={item.id} data-active={id === item.id} onClick={() => select(item.id)}><div><small>客户 / {item.id}</small><b>{item.name}</b><em>{item.email}</em></div><Avatar text={item.name} /></button>) : list.busy ? <Loading /> : <Empty text="暂无客户" />}</div><Pager total={list.data?.total ?? 0} page={page} size={20} setPage={value => { select(undefined); setPage(value); }} /></section>
    <section className="sp-sheet"><Alert value={detail.error} />{data ? <div className="sp-resource-detail">
      <header><div><small className="sp-kv">CUSTOMER / {data.customer.id}</small><h2>{data.customer.name}</h2></div><Avatar text={data.customer.name} /></header>
      <dl className="sp-key-values"><div><dt>邮箱</dt><dd>{data.customer.email}</dd></div><div><dt>公司</dt><dd>{data.customer.company || "—"}</dd></div><div><dt>方案</dt><dd>{data.customer.plan}</dd></div></dl>
      <div className="sp-resource-section"><header><h3>订阅</h3>{manager && !data.subscription && <button className="sp-button" onClick={() => setForm("subscription")}>添加订阅</button>}</header>
        {data.subscription ? <dl className="sp-key-values"><div><dt>方案</dt><dd>{data.subscription.plan}</dd></div><div><dt>自动续费</dt><dd>{data.subscription.auto_renew ? "开启" : "关闭"}</dd></div><div><dt>续费日</dt><dd>{dateTime(data.subscription.renews_at)}</dd></div></dl> : <p>这个客户还没有订阅。</p>}
      </div>
      <div className="sp-resource-section"><header><h3>订单</h3>{manager && <button className="sp-button" onClick={() => setForm("order")}><FilePlus2 size={14} />登记订单</button>}</header>
        {data.orders.length ? data.orders.map(item => <div className="sp-row" key={item.id}><span className="sp-kv">{item.code}</span><strong>{money(item.amount_cents,item.currency)}</strong><Status value={item.status === "pending" ? "payment_pending" : item.status === "failed" ? "payment_failed" : item.status} /></div>) : <p>还没有订单。</p>}
      </div>
      <div className="sp-resource-section"><header><h3>退款记录</h3></header>{data.refunds.length ? data.refunds.map(item => <div className="sp-row" key={item.id}><span className="sp-kv">{item.order_code}</span><strong>{money(item.amount_cents,item.currency)}</strong></div>) : <p>还没有退款记录。</p>}</div>
    </div> : detail.busy ? <Loading /> : <Empty text="选择一位客户" />}</section></div>
    {form && <Editor title={{customer:"登记客户",order:"登记合成订单",subscription:"添加合成订阅"}[form]} onClose={() => setForm(null)} onWrite={register}>
      {form === "customer" && <><label>姓名<input name="name" required autoFocus /></label><label>邮箱<input name="email" type="email" required /></label><label>公司<input name="company" /></label><label>方案<input name="plan" required defaultValue="Starter" /></label><label>门户密码（可选）<input name="portal_password" type="password" minLength={10} autoComplete="new-password" /></label></>}
      {form === "order" && <><label>订单号<input name="code" required pattern="[A-Za-z0-9_\-]+" autoFocus /></label><label>金额（元）<input name="amount" type="number" min="0.01" step="0.01" required /></label><label>币种<input name="currency" defaultValue="CNY" required pattern="[A-Z]{3}" /></label><label>状态<select name="status"><option value="paid">已支付</option><option value="pending">待支付</option><option value="failed">支付失败</option></select></label></>}
      {form === "subscription" && <><label>订阅方案<input name="plan" defaultValue={data?.customer.plan} required autoFocus /></label><label>续费日期<input name="renews_at" type="datetime-local" /></label><label className="sp-check"><input name="auto_renew" type="checkbox" defaultChecked />开启自动续费</label></>}
    </Editor>}
  </div>;
}

type Overview = { tickets: number; by_status: Record<string, number>; pending_approvals: number; overdue: number; manual: number; runs: { by_status: Record<string, number>; success_rate: number | null; average_duration_seconds: number | null; input_tokens: number | null; output_tokens: number | null; tool_failures: number }; operations: Record<string, number>; definitions: Record<string,string> };
type AuditItem = { id: number; scope?: string; event: string; actor?: string; details?: unknown; created_at: string; ticket_id?: number };
const count = new Intl.NumberFormat("zh-CN");
function StatusBars({ entries }: { entries: Record<string, number> }) {
  const rows = Object.entries(entries);
  const max = Math.max(1, ...rows.map(([,value]) => value));
  return rows.length ? <div className="sp-bars">{rows.map(([key, value]) => <div key={key}><span>{statusName(key)}</span><i aria-hidden="true" style={{ width: `${value / max * 100}%` }} /><strong>{value}</strong></div>)}</div> : <Empty text="暂无可统计的记录" />;
}

export function Operations({ session }: { session: Session }) {
  const stats = useResource<Overview>("/v2/admin/overview");
  const workspace = useResource<{ name: string; slug: string }>("/v2/admin/workspace");
  const members = useResource<{ items: Member[] }>("/v2/admin/members");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [record, setRecord] = useState<"member" | "workspace" | null>(null);
  const audit = useResource<{ total: number; items: AuditItem[] }>(`/v2/admin/audit?${searchParams({q,page,page_size:15})}`);
  const values = stats.data;
  const allowed = session.role === "reviewer";
  return <div className="sp-page sp-operations">
    <PanelHead title="运营与审计" description={workspace.data ? `${workspace.data.name} / ${workspace.data.slug}` : "工作空间汇总"} action={<button type="button" className="sp-button" onClick={() => { stats.refresh(); audit.refresh(); }}><RefreshCw size={14} />刷新</button>} />
    <Alert value={stats.error} />
    {values ? <><div className="sp-metrics">
      <a href="#tickets"><span>工单总数</span><b>{count.format(values.tickets)}</b><ArrowRight size={15} /></a>
      <a href="#approvals"><span>待审核</span><b>{count.format(values.pending_approvals)}</b><ShieldCheck size={16} /></a>
      <div><span title={values.definitions.overdue}>超时工单 · 24 小时</span><b>{count.format(values.overdue)}</b><Clock3 size={16} /></div>
      <div><span>人工接管</span><b>{count.format(values.manual)}</b><UsersRound size={16} /></div>
    </div><div className="sp-ops-grid">
      <section className="sp-sheet sp-resource-detail"><h2>工单分布</h2><StatusBars entries={values.by_status} /></section>
      <section className="sp-sheet sp-resource-detail"><h2>Agent 表现</h2><StatusBars entries={values.runs.by_status} /><dl className="sp-key-values"><div title={values.definitions.success_rate}><dt>完成成功率</dt><dd>{values.runs.success_rate == null ? "—" : `${Math.round(values.runs.success_rate * 100)}%`}</dd></div><div><dt>平均运行用时</dt><dd>{values.runs.average_duration_seconds == null ? "—" : `${values.runs.average_duration_seconds.toFixed(1)} 秒`}</dd></div><div><dt>工具失败</dt><dd>{values.runs.tool_failures}</dd></div><div title={values.definitions.tokens}><dt>输入 / 输出 Token</dt><dd>{values.runs.input_tokens ?? "—"} / {values.runs.output_tokens ?? "—"}</dd></div></dl></section>
      <section className="sp-sheet sp-resource-detail"><h2>业务执行</h2><StatusBars entries={values.operations} /></section>
    </div></> : stats.busy && <Loading />}
    <section className="sp-sheet sp-resource-detail sp-ops-audit"><header><h2>审计日志</h2><SearchForm label="搜索事件或操作人" onSearch={query => { setQ(query); setPage(1); }} /></header>
      <Alert value={audit.error} />{audit.data?.items.length ? audit.data.items.map(item => <details className="sp-disclosure" key={`${item.scope}-${item.id}`}><summary><span>{item.event}</span><span>{item.actor || "系统"}</span><time>{dateTime(item.created_at)}</time></summary><Json value={item.details} />{item.ticket_id && <a className="sp-link" href={`#tickets/${item.ticket_id}`}>查看关联工单 <ArrowRight size={13} /></a>}</details>) : audit.busy ? <Loading /> : <Empty text="没有匹配的审计记录" />}<Pager total={audit.data?.total ?? 0} page={page} size={15} setPage={setPage} />
    </section>
    <section className="sp-sheet sp-resource-detail sp-ops-audit"><header><h2>工作空间成员</h2><div className="sp-filters">{allowed && <><button className="sp-button" onClick={() => setRecord("workspace")}><Building2 size={15} />建立工作空间</button><button className="sp-button" onClick={() => setRecord("member")}><Plus size={15} />添加成员</button></>}</div></header>
      <Alert value={members.error} />{members.data?.items.map(item => <div className="sp-row" key={item.id}><Avatar text={item.name} /><b>{item.name}</b><span>{item.email}</span><span>{item.role === "reviewer" ? "审核员" : "客服"}</span></div>)}
    </section>
    {record && <Editor title={record === "member" ? "添加成员" : "建立新工作空间"} onClose={() => setRecord(null)} onWrite={async data => {
      await write(record === "member" ? "/v2/admin/members" : "/v2/admin/workspaces", Object.fromEntries(data));
      members.refresh(); audit.refresh();
    }}>
      <label>名称<input name="name" required autoFocus /></label>
      {record === "member" ? <><label>成员邮箱<input type="email" name="email" required /></label><label>初始密码<input type="password" name="password" required autoComplete="new-password" minLength={10} /></label><label>角色<select name="role"><option value="agent">客服</option><option value="reviewer">审核员</option></select></label></> : <><label>工作空间标识<input name="slug" pattern="[a-z0-9]+(?:-[a-z0-9]+)*" required /></label><label>管理员邮箱<input type="email" name="admin_email" required /></label><label>管理员密码<input type="password" name="admin_password" required autoComplete="new-password" minLength={10} /></label></>}
    </Editor>}
  </div>;
}
