import { ArrowRight, Compass, LockKeyhole, Orbit, ShieldCheck } from "lucide-react";
import { useState, type FormEvent } from "react";
import { errorMessage, post, type Session } from "./api";
import { Busy, Feedback } from "./presentation";

export function Brand({ compact = false }: { compact?: boolean }) {
  return <span className="brand"><img src="/mark.svg" alt="" width="32" height="32" />{!compact && <span>ServicePilot</span>}</span>;
}

export function SignIn({ onSignIn }: { onSignIn: (session: Session) => void }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function signIn(credentials: { email: string; password: string }) {
    setError("");
    setBusy(true);
    try {
      onSignIn(await post<Session>("/login", credentials));
    } catch (problem) {
      setError(errorMessage(problem));
    } finally {
      setBusy(false);
    }
  }

  function loginDemo(role: "reviewer" | "agent") {
    void signIn({ email: `${role}@servicepilot.demo`, password: "PilotDemo!2026" });
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    void signIn({ email: email.trim(), password });
  }

  return (
    <main className="sign-in">
      <aside className="sign-art" aria-label="ServicePilot">
        <Brand />
        <div className="art-orbits" aria-hidden="true"><i /><i /><i /><i /><i /><i /><b /><b /><Orbit size={32} /></div>
        <div className="sign-art-copy">
          <span><Compass size={17} /> SUPPORT OPERATIONS</span>
          <p>每次处理，<br />都有依据。</p>
          <div>从客户的问题到审批和执行，共用一张工单。</div>
        </div>
      </aside>
      <section className="auth-main">
        <div className="auth-inner">
          <Brand />
          <h1>登录工作台</h1>
          <p className="auth-description">进入 ServicePilot 用户服务工作台。</p>
          <form onSubmit={submit}>
            <label>邮箱<input value={email} onChange={(event) => setEmail(event.target.value)} type="email" autoComplete="username" required placeholder="name@company.com" /></label>
            <label>密码<input value={password} onChange={(event) => setPassword(event.target.value)} type="password" autoComplete="current-password" required placeholder="输入工作台密码" /></label>
            {error && <Feedback message={error} />}
            <button type="submit" className="button primary" disabled={busy}>{busy ? <Busy label="正在登录" /> : <>登录<ArrowRight size={17} /></>}</button>
          </form>
          <div className="demo-signin">
            <div><ShieldCheck size={17} /><strong>演示工作区</strong></div>
            <p>订单、订阅及账户均为合成数据。</p>
            <div className="demo-actions">
              <button className="button" type="button" onClick={() => loginDemo("reviewer")} disabled={busy}>以审批员进入<ArrowRight size={15} /></button>
              <button className="button" type="button" onClick={() => loginDemo("agent")} disabled={busy}>以客服进入<ArrowRight size={15} /></button>
            </div>
          </div>
          <div className="auth-footer"><LockKeyhole size={13} />工作台仅对已授权的团队成员开放</div>
        </div>
      </section>
    </main>
  );
}
