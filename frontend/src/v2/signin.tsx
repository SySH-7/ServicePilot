import { ArrowRight, Check, Eye, EyeOff, LoaderCircle, LockKeyhole, LogIn, ShieldCheck, Headphones, MessagesSquare } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { post, type Session } from "../api";
import { Alert, Brand } from "./ui";
import { SignInAssistant } from "./signin-assistant";
import "./signin.css";

export function StaffSignIn({ onLogin }: { onLogin: (session: Session) => void }) {
  const [phase, setPhase] = useState<"idle" | "pending" | "success" | "error">("idle");
  const [error, setError] = useState<unknown>(null);
  const [privateFocus, setPrivateFocus] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  const page = useRef<HTMLElement>(null);
  const scene = useRef<HTMLDivElement>(null);
  const active = useRef(false);
  const mounted = useRef(false);
  const handoff = useRef<number | undefined>(undefined);
  const busy = phase === "pending" || phase === "success";

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      window.clearTimeout(handoff.current);
    };
  }, []);

  useEffect(() => {
    const root = page.current;
    const visual = scene.current;
    if (!root || !visual) return;
    const motion = window.matchMedia("(any-hover: hover) and (any-pointer: fine) and (prefers-reduced-motion: no-preference)");
    let frame = 0;
    let x = 0;
    let y = 0;
    const clamp = (value: number) => Math.max(-1, Math.min(1, value));
    const update = () => {
      frame = 0;
      const box = visual.getBoundingClientRect();
      if (!box.width || !box.height) return;
      const dx = clamp((x - box.left - box.width / 2) / (box.width * .8));
      const dy = clamp((y - box.top - box.height * .46) / (box.height * .65));
      root.style.setProperty("--sp-look-x", `${dx * 7}px`);
      root.style.setProperty("--sp-look-y", `${dy * 4}px`);
      root.style.setProperty("--sp-drift-x", `${dx * 8}px`);
      root.style.setProperty("--sp-drift-y", `${dy * 6}px`);
    };
    const move = (event: PointerEvent) => {
      if (!motion.matches || event.pointerType === "touch") return;
      x = event.clientX;
      y = event.clientY;
      if (!frame) frame = requestAnimationFrame(update);
    };
    const reset = () => {
      cancelAnimationFrame(frame);
      frame = 0;
      for (const axis of ["look-x", "look-y", "drift-x", "drift-y"]) {
        root.style.removeProperty(`--sp-${axis}`);
      }
    };
    root.addEventListener("pointermove", move, { passive: true });
    root.addEventListener("pointerleave", reset);
    motion.addEventListener("change", reset);
    return () => {
      reset();
      root.removeEventListener("pointermove", move);
      root.removeEventListener("pointerleave", reset);
      motion.removeEventListener("change", reset);
    };
  }, []);

  async function login(email: string, password: string) {
    if (active.current) return;
    active.current = true;
    setPhase("pending");
    setError(null);
    try {
      const session = await post<Session>("/login", { email, password });
      if (!mounted.current) return;
      setPhase("success");
      handoff.current = window.setTimeout(() => onLogin(session), 260);
    } catch (problem) {
      if (!mounted.current) return;
      active.current = false;
      setError(problem);
      setPhase("error");
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    void login(String(values.get("email")).trim(), String(values.get("password")));
  }

  return <main ref={page} className="sp-auth" data-phase={phase} data-private={privateFocus || showPassword}>
    <section className="sp-auth-visual" aria-label="ServicePilot">
      <Brand />
      <div className="sp-auth-story">
        <div className="sp-auth-scene" ref={scene}><SignInAssistant /></div>
        <div className="sp-auth-copy">
          <h2>客户服务与业务审批</h2>
          <p>在同一工作台跟进工单、核对证据和审批结果。</p>
        </div>
      </div>
    </section>

    <section className="sp-auth-access" aria-labelledby="staff-signin-title">
      <div className="sp-auth-content">
        <header className="sp-auth-heading">
          <h1 id="staff-signin-title">员工登录</h1>
          <p>欢迎回来。请使用工作空间分配的账户进入。</p>
        </header>
        <form className="sp-auth-form" onSubmit={submit} aria-busy={busy}>
          <label htmlFor="staff-email">邮箱</label>
          <input id="staff-email" type="email" name="email" required autoComplete="username" placeholder="name@company.com" />
          <label htmlFor="staff-password">密码</label>
          <div className="sp-auth-password" onFocus={() => setPrivateFocus(true)} onBlur={event => {
            if (!event.currentTarget.contains(event.relatedTarget)) setPrivateFocus(false);
          }}>
            <input id="staff-password" type={showPassword ? "text" : "password"} name="password" required autoComplete="current-password" />
            <button type="button" aria-label={showPassword ? "隐藏密码" : "显示密码"} onClick={() => setShowPassword(value => !value)}>
              {showPassword ? <EyeOff size={17} /> : <Eye size={17} />}
            </button>
          </div>
          <Alert value={error} />
          <button className="sp-button sp-primary sp-auth-submit" disabled={busy}>
            {phase === "pending" ? <LoaderCircle size={18} className="sp-auth-spinner" /> : phase === "success" ? <Check size={18} /> : <LogIn size={18} />}
            {phase === "pending" ? "正在登录…" : phase === "success" ? "登录成功" : "登录工作台"}
          </button>
        </form>
        <span className="sp-auth-sr" role="status">{phase === "pending" ? "正在登录" : phase === "success" ? "登录成功，正在进入工作台" : ""}</span>

        <section className="sp-auth-demo" aria-labelledby="staff-demo-title">
          <h2 id="staff-demo-title">体验演示工作区</h2>
          <p>使用合成数据体验客服处理和独立审批。</p>
          <div>
            <button className="sp-button" type="button" disabled={busy} onClick={() => void login("agent@servicepilot.demo", "PilotDemo!2026")}><Headphones size={17} />演示客服</button>
            <button className="sp-button" type="button" disabled={busy} onClick={() => void login("reviewer@servicepilot.demo", "PilotDemo!2026")}><ShieldCheck size={17} />演示审核</button>
          </div>
        </section>
        <a className="sp-auth-portal" href="#portal">
          <MessagesSquare size={19} />
          <span><strong>客户门户</strong><small>提交问题、查看回复和处理进度</small></span>
          <ArrowRight size={17} />
        </a>
        <p className="sp-auth-security"><LockKeyhole size={14} />仅限授权员工访问工作台</p>
      </div>
    </section>
  </main>;
}
