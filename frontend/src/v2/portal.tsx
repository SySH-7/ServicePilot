import { ArrowRight, Check, LogOut, Mail, Plus, RefreshCw, Send } from "lucide-react";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { ApiError } from "../api";
import { type Message, type Page, useResource, write } from "./api";
import { Alert, Avatar, Brand, dateTime, Empty, Loading, PanelHead, Status } from "./ui";

type Identity = { id: number; name: string; email: string; workspace?: string; workspace_name?: string };
type PortalTicket = {
  id: number; code: string; title: string; status: string; created_at: string; updated_at: string;
  messages: Message[];
};

export function Portal() {
  const identity = useResource<Identity | null>("/portal/me");
  const [registration, setRegistration] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [selected, select] = useState<number | null>(null);
  const [creating, setCreating] = useState(false);
  const tickets = useResource<Page<PortalTicket> | PortalTicket[]>(identity.data ? "/portal/tickets" : null);
  const detail = useResource<PortalTicket>(selected && identity.data ? `/portal/tickets/${selected}` : null);
  const signedIn = Boolean(identity.data);
  const refresh = useCallback(() => {
    tickets.refresh();
    detail.refresh();
  }, [tickets.refresh, detail.refresh]);
  useEffect(() => {
    if (!signedIn) return;
    const onFocus = () => { if (document.visibilityState === "visible") refresh(); };
    window.addEventListener("focus", onFocus);
    return () => window.removeEventListener("focus", onFocus);
  }, [signedIn, refresh]);

  async function authenticate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setError(null);
    try {
      const account = await write<Identity>(`/portal/${registration ? "register" : "login"}`, Object.fromEntries(form));
      if (account?.name) identity.setData(account);
      identity.refresh();
    } catch (problem) { setError(problem); }
    finally { setBusy(false); }
  }

  async function action(path: string, body?: unknown) {
    setBusy(true);
    setError(null);
    try {
      const item = await write<PortalTicket>(path, body);
      if (item?.id) {
        select(item.id);
        detail.setData(item);
      }
      setCreating(false);
      tickets.refresh();
      detail.refresh();
      return true;
    } catch (problem) { setError(problem); return false; }
    finally { setBusy(false); }
  }

  async function logout() {
    try {
      await write("/portal/logout");
      select(null);
      setCreating(false);
      identity.setData(null);
      identity.refresh();
    } catch (problem) { setError(problem); }
  }
  function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void action("/portal/tickets", Object.fromEntries(new FormData(event.currentTarget)));
  }
  function reply(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const content = String(new FormData(form).get("body")).trim();
    if (!content) return;
    void action(`/portal/tickets/${selected}/messages`, { body: content }).then(success => {
      if (success && form.isConnected) { const control = form.elements.namedItem("body"); if (control instanceof HTMLTextAreaElement && control.value.trim() === content) control.value = ""; }
    });
  }

  const records = Array.isArray(tickets.data) ? tickets.data : tickets.data?.items ?? [];
  const firstTicket = records[0]?.id;
  useEffect(() => {
    if (!creating && !selected && firstTicket) select(firstTicket);
  }, [creating, selected, firstTicket]);
  return <div className="sp-portal">
    <header className="sp-portal-bar"><Brand /><span>客户支持</span><a href="#tickets">员工工作台 <ArrowRight size={14} /></a>{identity.data && <button className="sp-icon-button" type="button" aria-label="退出客户门户" onClick={() => void logout()}><LogOut size={17} /></button>}</header>
    <main className="sp-portal-content" id="workspace-content">
    {identity.busy && !identity.data ? <Loading /> : !identity.data ? (
      <section className="sp-portal-identity">
        <div><PanelHead title="客户服务门户" description="提交工单，查看回复和业务处理结果。" /></div>
        <form className="sp-form" onSubmit={authenticate}>
          <h2>{registration ? "注册客户账户" : "登录客户账户"}</h2>
          <label>工作空间标识<input name="workspace_slug" required defaultValue="beichen" /></label>
          {registration && <label>姓名<input name="name" required maxLength={100} /></label>}
          <label>邮箱<input name="email" required type="email" autoComplete="username" /></label>
          <label>密码<input name="password" type="password" autoComplete={registration ? "new-password" : "current-password"} required /></label>
          <Alert value={error} /><Alert value={identity.error instanceof ApiError && identity.error.status === 401 ? null : identity.error} />
          <footer><button className="sp-button" type="button" onClick={() => { setError(null); setRegistration(value => !value); }}>{registration ? "返回登录" : "注册新客户"}</button><button className="sp-button sp-primary" disabled={busy}>{registration ? "注册并进入" : "登录门户"}</button></footer>
        </form>
      </section>
    ) : <>
      <PanelHead title="我的工单" description={identity.data.name} action={<button className="sp-button sp-primary" onClick={() => { setCreating(true); select(null); setError(null); }}><Plus size={16} />提交工单</button>} />
      <div className="sp-portal-grid">
        <section aria-label="工单历史" className="sp-portal-list">
          <h2>历史记录</h2>
          <Alert value={tickets.error} />
          {tickets.busy && !records.length ? <Loading /> : !records.length ? <Empty text="还没有工单" caption="提交后可以在这里查看处理进度。" /> : records.map(item => <button key={item.id} className={selected === item.id ? "active" : ""} type="button" onClick={() => { if (selected === item.id) refresh(); select(item.id); setCreating(false); setError(null); }}><div><small>{item.code}</small><b>{item.title}</b></div><Status value={item.status} /></button>)}
        </section>
        <section className="sp-portal-case">
          <Alert value={error} /><Alert value={detail.error} />
          {creating ? <form className="sp-form" onSubmit={create}><h2>新建工单</h2><label>主题<input name="title" maxLength={160} required autoFocus /></label><label>问题和期望的处理结果<textarea name="body" rows={6} maxLength={6000} required /></label><footer><button type="button" className="sp-button" onClick={() => setCreating(false)}>取消</button><button className="sp-button sp-primary" disabled={busy}><Send size={15} />提交给客服</button></footer></form> : detail.data ? <>
            <header className="sp-portal-case-head"><div><small>{detail.data.code}</small><h2>{detail.data.title}</h2></div><div className="sp-portal-case-actions"><Status value={detail.data.status} /><button type="button" className="sp-button" onClick={refresh} disabled={detail.busy || tickets.busy}><RefreshCw size={14} />{detail.busy ? "正在更新…" : "刷新回复"}</button></div></header>
            <div className="sp-messages">{detail.data.messages?.map(message => {
              const fromCustomer = message.role === "customer" || message.kind === "customer";
              const sender = message.author_name ?? message.author ?? (fromCustomer ? identity.data?.name ?? "客户" : message.kind === "notice" ? "ServicePilot" : "客服");
              return <article key={message.id} data-notice={message.kind === "notice"}><Avatar text={sender} /><div><header><b>{sender}</b>{message.kind === "notice" && <span className="sp-message-kind">业务处理结果</span>}<time>{dateTime(message.created_at)}</time></header><p>{message.body}</p></div></article>;
            })}</div>
            <form className="sp-form" onSubmit={reply} key={detail.data.id}><label>追加回复<textarea name="body" rows={3} required maxLength={6000} placeholder="补充信息或说明当前问题…" /></label>
              <footer>{detail.data.status === "reply_sent" && <button className="sp-button" type="button" disabled={busy} onClick={() => void action(`/portal/tickets/${selected}/confirm`)}><Check size={14} />确认已解决</button>}<button className="sp-button sp-primary" disabled={busy}><Send size={14} />发送回复</button></footer>
            </form>
          </> : detail.busy ? <Loading /> : <Empty text="选择一张工单" caption="历史工单的回复和进度会在这里显示。" />}
        </section>
      </div>
    </>}
    </main>
    <footer className="sp-portal-footer"><Mail size={15} />提交的问题会出现在您的历史记录中</footer>
  </div>;
}
