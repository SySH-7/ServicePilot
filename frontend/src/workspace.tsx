import { BookOpen, ChevronDown, ChevronRight, Inbox, LogOut, Plus, ShieldCheck } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, errorMessage, post, request, streamRun, type Approval, type Decision, type Detail, type Session, type Status, type Ticket } from "./api";
import { Brand, SignIn } from "./auth";
import { Inspector, Knowledge } from "./context";
import { Conversation, type LiveRun } from "./conversation";
import { CreateTicket, DecideApproval } from "./dialogs";
import { Busy, Feedback } from "./presentation";
import { Queue, type Filter } from "./queue";

export function App() {
  const [session, setSession] = useState<Session | null | undefined>(undefined);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const guard = new AbortController();
    setError("");
    request<Session>("/me", { signal: guard.signal }).then(setSession).catch((problem) => {
      if (guard.signal.aborted) return;
      if (problem instanceof ApiError && problem.status === 401) setSession(null);
      else setError(errorMessage(problem));
    });
    return () => guard.abort();
  }, [attempt]);

  const closeSession = useCallback(() => setSession(null), []);

  if (session === undefined) return (
    <main className="startup">
      <Brand />
      {error ? <><Feedback message={error} /><button className="button" onClick={() => setAttempt((value) => value + 1)}>重新连接</button></> : <Busy label="正在连接工作台" />}
    </main>
  );
  if (!session) return <SignIn onSignIn={setSession} />;
  return <Workspace key={session.id} session={session} onSignOut={closeSession} />;
}

function Workspace({ session, onSignOut }: { session: Session; onSignOut: () => void }) {
  const [area, setArea] = useState<"inbox" | "knowledge">("inbox");
  const [tickets, setTickets] = useState<Ticket[]>([]);
  const [listBusy, setListBusy] = useState(true);
  const [listError, setListError] = useState("");
  const [ticketId, setTicketId] = useState<number>();
  const [detail, setDetail] = useState<Detail | null>(null);
  const [detailBusy, setDetailBusy] = useState(false);
  const [detailError, setDetailError] = useState("");
  const [filter, setFilter] = useState<Filter>("all");
  const [query, setQuery] = useState("");
  const [inspectorOpen, setInspectorOpen] = useState(true);
  const [compact, setCompact] = useState(() => matchMedia("(max-width: 760px)").matches);
  const [mobileView, setMobileView] = useState<"queue" | "thread" | "context">("queue");
  const [source, setSource] = useState<{ id: number } | null>(null);
  const [creating, setCreating] = useState(false);
  const [review, setReview] = useState<{ approval: Approval; decision: Decision; customer: Detail["customer"] } | null>(null);
  const [notice, setNotice] = useState<{ text: string; positive: boolean } | null>(null);
  const [live, setLive] = useState<LiveRun | null>(null);
  const [drafts, setDrafts] = useState<Record<number, string>>({});
  const [runError, setRunError] = useState<{ ticketId: number; text: string } | null>(null);
  const activeRun = useRef<AbortController | null>(null);
  const listRequest = useRef<AbortController | null>(null);
  const detailRequest = useRef<AbortController | null>(null);
  const activeTicket = useRef<number | undefined>(undefined);
  const runKeys = useRef(new Map<number, { question: string; key: string }>());
  const [moving, setMoving] = useState(false);
  const [profile, setProfile] = useState(false);
  const signOut = useCallback(onSignOut, [onSignOut]);

  const visible = tickets.filter((ticket) => {
    const keywords = `${ticket.code} ${ticket.title} ${ticket.customer.name} ${ticket.customer.company ?? ""} ${ticket.customer.email}`.toLowerCase();
    return (filter === "all" || ticket.status === filter) && keywords.includes(query.trim().toLowerCase());
  });

  function handleUnauthenticated(problem: unknown) {
    if (problem instanceof ApiError && problem.status === 401) {
      signOut();
      return true;
    }
    return false;
  }

  const loadTickets = useCallback(async () => {
    listRequest.current?.abort();
    const guard = new AbortController();
    listRequest.current = guard;
    setListError("");
    try {
      const records = await request<Ticket[]>("/tickets", { signal: guard.signal });
      if (guard.signal.aborted) return;
      const ordered = [...records].sort((first, second) => second.updated_at.localeCompare(first.updated_at));
      setTickets(ordered);
      if (activeTicket.current === undefined) {
        const initial = ordered.find((ticket) => ticket.status === "pending_approval") ?? ordered[0];
        activeTicket.current = initial?.id;
        setTicketId(initial?.id);
      }
    } catch (problem) {
      if (guard.signal.aborted) return;
      if (problem instanceof ApiError && problem.status === 401) signOut();
      else setListError(errorMessage(problem));
    } finally {
      if (!guard.signal.aborted) setListBusy(false);
    }
  }, [signOut]);

  const loadDetail = useCallback(async (id: number) => {
    detailRequest.current?.abort();
    const guard = new AbortController();
    detailRequest.current = guard;
    setDetailBusy(true);
    setDetailError("");
    try {
      const record = await request<Detail>(`/tickets/${id}`, { signal: guard.signal });
      if (!guard.signal.aborted && activeTicket.current === id) setDetail(record);
    } catch (problem) {
      if (guard.signal.aborted || activeTicket.current !== id) return;
      if (problem instanceof ApiError && problem.status === 401) signOut();
      else setDetailError(errorMessage(problem));
    } finally {
      if (!guard.signal.aborted && activeTicket.current === id) setDetailBusy(false);
    }
  }, [signOut]);

  useEffect(() => {
    void loadTickets();
    return () => {
      listRequest.current?.abort();
      detailRequest.current?.abort();
      activeRun.current?.abort();
    };
  }, [loadTickets]);

  useEffect(() => {
    if (ticketId !== undefined) void loadDetail(ticketId);
  }, [ticketId, loadDetail]);

  useEffect(() => {
    if (!notice) return;
    const id = window.setTimeout(() => setNotice(null), 6500);
    return () => clearTimeout(id);
  }, [notice]);

  useEffect(() => {
    const query = matchMedia("(max-width: 760px)");
    const changed = (event: MediaQueryListEvent) => setCompact(event.matches);
    query.addEventListener("change", changed);
    return () => query.removeEventListener("change", changed);
  }, []);

  function focusView(id: string) {
    requestAnimationFrame(() => document.getElementById(id)?.focus({ preventScroll: true }));
  }

  function select(id: number) {
    if (activeTicket.current !== id) {
      detailRequest.current?.abort();
      activeTicket.current = id;
      setTicketId(id);
      setDetailError("");
      setSource(null);
    }
    setMobileView("thread");
    if (compact) focusView("thread-title");
  }

  function switchArea(next: typeof area, nextFilter: Filter = "all") {
    setArea(next);
    setFilter(nextFilter);
    setQuery("");
    setMobileView("queue");
  }

  function showInspector() {
    setInspectorOpen(compact || !inspectorOpen);
    setMobileView("context");
    if (compact) focusView("inspector-heading");
  }

  function closeInspector() {
    setInspectorOpen(false);
    setMobileView("thread");
    focusView("inspector-toggle");
  }

  function onEvidence(id: number) {
    setSource({ id });
    setInspectorOpen(true);
    setMobileView("context");
  }

  async function logout() {
    try {
      await post("/logout");
      signOut();
    } catch (problem) {
      if (!handleUnauthenticated(problem)) setNotice({ text: errorMessage(problem), positive: false });
    }
  }

  async function transition(status: Status) {
    if (!ticketId || moving) return;
    setMoving(true);
    try {
      const record = await post<Detail>(`/tickets/${ticketId}/transition`, { status });
      if (activeTicket.current === ticketId) setDetail(record);
      void loadTickets();
      setNotice({ text: "已更新工单状态。", positive: true });
    } catch (problem) {
      if (!handleUnauthenticated(problem)) setNotice({ text: errorMessage(problem), positive: false });
    } finally {
      setMoving(false);
    }
  }

  async function run(question: string) {
    if (!ticketId || activeRun.current) return;
    const id = ticketId;
    const guard = new AbortController();
    activeRun.current = guard;
    setRunError(null);
    const previous = runKeys.current.get(id);
    const key = previous?.question === question ? previous.key : crypto.randomUUID();
    runKeys.current.set(id, { question, key });
    setLive({ ticketId: id, question, text: "", steps: [] });
    try {
      await streamRun(id, question, key, (event) => {
        if (event.event === "tool") {
          setLive((current) => current && { ...current, steps: [...current.steps, event.data] });
        }
        if (event.event === "delta") {
          setLive((current) => current && { ...current, text: current.text + event.data.text });
        }
      }, guard.signal);
      runKeys.current.delete(id);
      setDrafts((current) => ({ ...current, [id]: "" }));
      if (activeTicket.current === id) await loadDetail(id);
      void loadTickets();
    } catch (problem) {
      if (!guard.signal.aborted && !handleUnauthenticated(problem)) {
        if (problem instanceof ApiError && problem.status < 500) runKeys.current.delete(id);
        setRunError({ ticketId: id, text: errorMessage(problem) });
        if (activeTicket.current === id) await loadDetail(id);
        void loadTickets();
      }
    } finally {
      activeRun.current = null;
      setLive(null);
    }
  }

  function onDecided(record: Detail) {
    if (!review) return;
    const result = record.approvals.find(({ id }) => id === review.approval.id);
    setReview(null);
    if (activeTicket.current === record.id) setDetail(record);
    void loadTickets();
    if (result?.status === "approved") setNotice({ text: "审批已通过，操作已执行。", positive: true });
    else if (result?.status === "rejected") setNotice({ text: "提议已驳回。", positive: true });
    else if (result?.status === "stale") setNotice({ text: "订阅状态已变化，操作未执行，工单已转人工。", positive: false });
  }

  const current = detail?.id === ticketId ? detail : null;
  const reviewCount = tickets.filter((ticket) => ticket.status === "pending_approval").length;

  return (
    <div className="app">
      <a className="skip-link" href={area === "inbox" && mobileView === "queue" ? "#workbench-heading" : "#workspace-main"}>跳至工作区</a>
      <nav className="rail" aria-label="主导航">
        <div className="rail-top"><Brand compact /><div className="rail-separator" /></div>
        <div className="rail-actions">
          <button type="button" className={area === "inbox" && filter !== "pending_approval" ? "rail-item selected" : "rail-item"} aria-current={area === "inbox" && filter !== "pending_approval" ? "page" : undefined} onClick={() => switchArea("inbox")} aria-label="工单收件箱" title="工单收件箱"><Inbox size={20} /><span>工单</span></button>
          <button type="button" className={area === "inbox" && filter === "pending_approval" ? "rail-item selected" : "rail-item"} aria-current={area === "inbox" && filter === "pending_approval" ? "page" : undefined} onClick={() => switchArea("inbox", "pending_approval")} aria-label="审批队列" title="审批队列"><ShieldCheck size={20} />{reviewCount > 0 && <i className="rail-dot" />}<span>审批</span></button>
          <button type="button" className={area === "knowledge" ? "rail-item selected" : "rail-item"} aria-current={area === "knowledge" ? "page" : undefined} onClick={() => switchArea("knowledge")} aria-label="知识库" title="知识库"><BookOpen size={20} /><span>知识</span></button>
        </div>
        <div className="rail-bottom"><span title={session.name}>{session.name.slice(-2)}</span></div>
      </nav>
      <div className="workspace">
        <header className="global-header">
          <div className="global-location"><span className="global-wordmark">ServicePilot</span><ChevronRight size={14} /><span className="workspace-name">{typeof session.workspace === "string" ? session.workspace : "演示工作区"}</span></div>
          <div className="global-controls">
            <span className="demo-label"><i />演示数据</span>
            <div className="profile-wrap">
              <button type="button" className="profile-button" aria-expanded={profile} onClick={() => setProfile(!profile)}>
                <span className="profile-avatar">{session.name.slice(-2)}</span><span className="profile-name">{session.name}</span><ChevronDown size={14} />
              </button>
              {profile && <div className="action-dropdown account-dropdown"><div><strong>{session.name}</strong><small>{session.role === "reviewer" ? "审批员" : "客服"}</small></div><button type="button" onClick={() => void logout()}><LogOut size={15} />退出登录</button></div>}
            </div>
          </div>
        </header>
        {area === "inbox" ? (
          <>
            <div className="workbench-header" data-mobile-view={mobileView}>
              <div><div className="workbench-kicker"><Inbox size={15} /><span>服务运营</span></div><h2 id="workbench-heading" tabIndex={-1}>工单收件箱</h2></div>
              <button type="button" className="button primary create-top" onClick={() => setCreating(true)}><Plus size={17} />新建工单</button>
            </div>
            <div className={`workbench${inspectorOpen ? "" : " inspector-collapsed"}`} data-mobile-view={mobileView}>
              <Queue tickets={tickets} visible={visible} filter={filter} query={query} selected={ticketId} busy={listBusy} error={listError} onRetry={loadTickets} onFilter={setFilter} onQuery={setQuery} onSelect={select} onCreate={() => setCreating(true)} />
              <Conversation detail={current} busy={detailBusy || listBusy || Boolean(ticketId && !detailError)} error={detailError} refreshing={moving} live={live?.ticketId === ticketId ? live : null} draft={ticketId ? drafts[ticketId] ?? "" : ""} runError={runError?.ticketId === ticketId ? runError?.text ?? "" : ""} running={Boolean(live)} inspectorOpen={inspectorOpen} compact={compact} onDraft={(value) => { if (ticketId) setDrafts({ ...drafts, [ticketId]: value }); }} onRun={(question) => void run(question)} onRetry={() => { if (ticketId) void loadDetail(ticketId); }} onQueue={() => { setMobileView("queue"); focusView("queue-heading"); }} onInspect={showInspector} onEvidence={onEvidence} onTransition={(status) => void transition(status)} />
              {inspectorOpen && <Inspector detail={current} session={session} focus={source} onClose={closeInspector} onDecide={(approval, decision) => { if (current) setReview({ approval, decision, customer: current.customer }); }} />}
            </div>
          </>
        ) : <Knowledge />}
      </div>
      {notice && <div className="notice"><Feedback message={notice.text} positive={notice.positive} /></div>}
      {creating && <CreateTicket onClose={() => setCreating(false)} onCreated={(record) => { setCreating(false); setArea("inbox"); setFilter("all"); setQuery(""); select(record.id); setDetail(record); void loadTickets(); setNotice({ text: `已创建 ${record.code}。`, positive: true }); }} />}
      {review && <DecideApproval approval={review.approval} decision={review.decision} customer={review.customer} onClose={() => setReview(null)} onDecided={onDecided} />}
    </div>
  );
}
