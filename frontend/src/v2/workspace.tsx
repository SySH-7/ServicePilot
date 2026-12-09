import { Activity, ArrowUpRight, BookOpen, ChartNoAxesCombined, ChevronRight, CircleHelp, Inbox, LogOut, Settings2, ShieldCheck, UsersRound } from "lucide-react";
import { useState } from "react";
import { request } from "../api";
import type { Session } from "./api";
import { Approvals } from "./review";
import { Customers, Knowledge, Operations } from "./resources";
import { Runs } from "./runs";
import { Settings } from "./settings";
import { Alert, Avatar, Brand } from "./ui";
import { Workbench } from "./workbench";

const navigation = [
  { href: "tickets", label: "工单收件箱", group: "业务处理", icon: Inbox },
  { href: "approvals", label: "独立审批", group: "业务处理", icon: ShieldCheck },
  { href: "customers", label: "客户与业务", group: "业务处理", icon: UsersRound },
  { href: "knowledge", label: "知识库", group: "工作空间", icon: BookOpen },
  { href: "runs", label: "Agent 运行", group: "工作空间", icon: Activity },
  { href: "operations", label: "运营与审计", group: "工作空间", icon: ChartNoAxesCombined },
  { href: "settings", label: "AI 模型配置", group: "工作空间", icon: Settings2 },
] as const;

export function Workspace({ route, session, onLogout }: { route: string; session: Session; onLogout: () => void }) {
  const [error, setError] = useState<unknown>(null);
  const [destination, item] = route.split("/");
  const nav = navigation.find(item => item.href === destination) ?? navigation[0];
  const id = Number(item) || undefined;
  async function logout() {
    try { await request("/logout", { method: "POST" }); onLogout(); }
    catch (problem) { setError(problem); }
  }
  return <div className="sp-shell">
    <a href="#workspace-content" className="sp-skip" onClick={event => { event.preventDefault(); document.getElementById("workspace-content")?.focus(); }}>跳到工作区</a>
    <aside className="sp-nav" aria-label="工作空间导航">
      <div className="sp-nav-top"><Brand /><div className="sp-tenant"><div aria-hidden="true">{session.workspace.slice(0,2)}</div><span><b>{session.workspace}</b><small>客服工作空间</small></span></div></div>
      <nav aria-label="主导航" className="sp-nav-links">
        {["业务处理","工作空间"].map(group => <div className="sp-nav-group" key={group}><p>{group}</p>{navigation.filter(link => group === link.group).map(({ href, label, icon: Icon }) =>
          <a key={href} href={`#${href}`} aria-current={nav.href === href ? "page" : undefined}><Icon size={17} /><span>{label}</span></a>)}</div>)}
      </nav>
      <div className="sp-nav-bottom">
        <a href="#portal"><CircleHelp size={17} />客户门户 <ArrowUpRight size={13} /></a>
        <div><Avatar text={session.name} /><span><b>{session.name}</b><small>{session.role === "reviewer" ? "审核员" : "客服"}</small></span><button className="sp-icon-button" aria-label="退出工作台" type="button" onClick={() => void logout()}><LogOut size={16} /></button></div>
      </div>
    </aside>
    <div className="sp-desktop">
      <header className="sp-topbar"><div><span>{session.workspace}</span><ChevronRight size={14} /><b>{nav.label}</b></div><a href="#portal">客户入口 <ArrowUpRight size={13} /></a><Avatar text={session.name} /><button className="sp-icon-button sp-mobile-logout" type="button" aria-label="退出工作台" onClick={() => void logout()}><LogOut size={16} /></button></header>
      <main id="workspace-content" className="sp-main" tabIndex={-1}>
        <Alert value={error} />
        {nav.href === "tickets" && <Workbench session={session} selection={id} />}
        {nav.href === "approvals" && <Approvals session={session} />}
        {nav.href === "customers" && <Customers session={session} />}
        {nav.href === "knowledge" && <Knowledge session={session} />}
        {nav.href === "runs" && <Runs selection={id} />}
        {nav.href === "operations" && <Operations session={session} />}
        {nav.href === "settings" && <Settings />}
      </main>
    </div>
  </div>;
}
