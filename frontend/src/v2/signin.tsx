import { ArrowRight, CheckCircle2, Database, LogIn, MessageSquare, ShieldCheck } from "lucide-react";
import { useState, type FormEvent } from "react";
import { post, type Session } from "../api";
import { Alert, Brand, PanelHead } from "./ui";

export function StaffSignIn({ onLogin }: { onLogin: (session: Session) => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  async function login(email: string, password: string) {
    setBusy(true);
    setError(null);
    try { onLogin(await post<Session>("/login", { email, password })); }
    catch (problem) { setError(problem); }
    finally { setBusy(false); }
  }
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    void login(String(values.get("email")).trim(), String(values.get("password")));
  }
  return <main className="sp-sign">
    <section className="sp-sign-figure" aria-label="ServicePilot">
      <Brand />
      <div><h2>用户服务工作台</h2><p>处理客户问题、核对业务数据、审核并发送回复。</p>
        <div className="sp-sign-path" aria-label="处理流程">
          <div><MessageSquare size={19} />接收工单</div><div><Database size={19} />查询证据</div><div><ShieldCheck size={19} />独立审批</div><div><CheckCircle2 size={19} />确认结果</div>
        </div>
      </div>
    </section>
    <section className="sp-sign-form"><div>
      <PanelHead title="员工登录" description="使用工作空间分配的账户进入。" />
      <form className="sp-form" onSubmit={submit}>
        <label>邮箱<input type="email" name="email" required autoComplete="username" placeholder="name@company.com" /></label>
        <label>密码<input type="password" name="password" required autoComplete="current-password" /></label>
        <Alert value={error} />
        <button className="sp-button sp-primary" disabled={busy}><LogIn size={15} />{busy ? "正在登录…" : "登录工作台"}</button>
      </form>
      <div className="sp-login-links">
        <button type="button" className="sp-button" disabled={busy} onClick={() => void login("agent@servicepilot.demo", "PilotDemo!2026")}>演示客服</button>
        <button type="button" className="sp-button" disabled={busy} onClick={() => void login("reviewer@servicepilot.demo", "PilotDemo!2026")}>演示审核</button>
        <a href="#portal">客户门户 <ArrowRight size={13} /></a>
      </div>
    </div></section>
  </main>;
}
