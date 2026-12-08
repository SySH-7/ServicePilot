import {
  ArrowLeft, ArrowRight, ArrowUpRight, BookOpen, Check, ChevronRight, CircleAlert, Code2,
  Database, Disc3, History, LifeBuoy, ListTree, PackageOpen, PanelRight, Play, ShieldCheck, Sparkles, UserRound,
} from "lucide-react";
import { Fragment, useEffect, useRef, useState, type FormEvent } from "react";
import type { Detail, Run, Status, Step } from "./api";
import { Busy, day, Feedback, PriorityMark, stateNames, StatusMark, time } from "./presentation";

export type LiveRun = { ticketId: number; question: string; text: string; steps: Step[] };

const tools: Record<string, { icon: typeof Database; label: string }> = {
  search_knowledge: { icon: BookOpen, label: "检索知识库" },
  get_account: { icon: UserRound, label: "查询客户账户" },
  get_subscription: { icon: Disc3, label: "查询订阅" },
  get_order: { icon: PackageOpen, label: "查询订单" },
  propose_pause_renewal: { icon: ShieldCheck, label: "创建审批提议" },
};

function ToolTimeline({ steps, running = false }: { steps: Step[]; running?: boolean }) {
  const failed = steps.some((step) => step.status === "failed");
  return (
    <div className="timeline">
      <div className="timeline-top">
        <span><ListTree size={16} /> 工具调用</span>
        {running ? <Busy label="执行中" /> : <span className={failed ? "timeline-error" : "timeline-success"}>{failed ? <CircleAlert size={13} /> : <Check size={13} />}{steps.length} 项调用{failed && ` · ${steps.filter((step) => step.status === "failed").length} 项失败`}</span>}
      </div>
      {steps.map((step) => {
        const Icon = tools[step.tool]?.icon ?? Code2;
        const failed = step.status === "failed";
        return (
          <details className="tool-step" key={step.id}>
            <summary>
              <span className="tool-icon"><Icon size={14} /></span>
              <span className="tool-label">{step.label || tools[step.tool]?.label || step.tool}<span className="tool-name mono">{step.tool}</span></span>
              <span className={`tool-result${failed ? " tool-failed" : ""}`}>{failed ? <CircleAlert size={13} /> : <Check size={13} />}<span className="sr-only">{failed ? "失败" : "成功"}</span></span>
              <span className="tool-duration mono">{step.duration_ms === 0 ? "< 1 ms" : `${step.duration_ms} ms`}</span>
              <ChevronRight className="disclosure" size={14} />
            </summary>
            <div className="tool-data">
              {step.error && <Feedback message={step.error} />}
              <div><span>输入</span><pre>{JSON.stringify(step.input, null, 2)}</pre></div>
              <div><span>结果</span><pre>{JSON.stringify(step.output, null, 2)}</pre></div>
            </div>
          </details>
        );
      })}
      {running && !steps.length && <div className="timeline-wait">正在选择要调用的工具…</div>}
    </div>
  );
}

function AgentOutput({ run, body, createdAt, onEvidence }: { run?: Run; body: string; createdAt: string; onEvidence: (id: number) => void }) {
  const evidence = run?.evidence ?? [];
  const answer = evidence.length ? body.split("\n\n参考依据\n")[0] : body;
  return (
    <article className="message agent-message settled">
      <div className="message-avatar agent-avatar"><Sparkles size={16} /></div>
      <div className="message-content">
        <div className="message-header"><strong>ServicePilot Agent</strong><span className="message-tag">{run?.mode === "model" ? "模型规划" : "规则规划"}</span>{run?.status === "failed" && <span className="message-tag failed">执行失败</span>}<time dateTime={createdAt}>{time(createdAt)}</time></div>
        {run && <ToolTimeline steps={run.steps} />}
        <div className="agent-answer"><p>{answer.split(/(\[\d+\])/u).map((part, index) => {
          const source = evidence[Number(part.match(/^\[(\d+)\]$/u)?.[1]) - 1];
          return source ? <button type="button" className="inline-reference" key={index} onClick={() => onEvidence(source.document_id)} aria-label={`查看引用 ${source.title}`}>{part}</button> : part;
        })}</p>
          {!!run?.evidence.length && <div className="evidence-links" aria-label="此回复的证据">
            {run.evidence.map((evidence, index) => <button className="evidence-link" key={evidence.document_id} type="button" onClick={() => onEvidence(evidence.document_id)} title={evidence.title}><BookOpen size={13} /><span>{index + 1} · {evidence.title}</span><ArrowUpRight size={12} /></button>)}
          </div>}
        </div>
      </div>
    </article>
  );
}

type Props = {
  detail: Detail | null;
  busy: boolean;
  error: string;
  refreshing: boolean;
  live: LiveRun | null;
  draft: string;
  runError: string;
  running: boolean;
  inspectorOpen: boolean;
  compact: boolean;
  onDraft: (value: string) => void;
  onRun: (question: string) => void;
  onRetry: () => void;
  onQueue: () => void;
  onInspect: () => void;
  onEvidence: (id: number) => void;
  onTransition: (status: Status) => void;
};

export function Conversation(props: Props) {
  const scroll = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  const previousLive = useRef<LiveRun | null>(null);
  const [showTransition, setShowTransition] = useState(false);
  const [tab, setTab] = useState<"thread" | "audit">("thread");
  const detail = props.detail;

  useEffect(() => {
    setTab("thread");
    setShowTransition(false);
    scroll.current?.scrollTo({ top: 0 });
  }, [detail?.id]);

  useEffect(() => {
    if (tab === "thread" && (props.live || previousLive.current) && follow.current && scroll.current) {
      scroll.current.scrollTop = scroll.current.scrollHeight;
    }
    previousLive.current = props.live;
  }, [props.live, detail?.messages.length, tab]);

  function start(event: FormEvent) {
    event.preventDefault();
    if (props.draft.trim().length < 2 || props.running) return;
    follow.current = true;
    setTab("thread");
    props.onRun(props.draft.trim());
  }

  if (!detail) {
    return (
      <main id="workspace-main" className="conversation conversation-empty">
        <div className="mobile-bar"><button type="button" className="button" onClick={props.onQueue}><ArrowLeft size={16} />工单队列</button></div>
        <div className="panel-state">
          {props.busy ? <Busy label="正在打开工单" /> : props.error ? <><Feedback message={props.error} /><button type="button" className="button" onClick={props.onRetry}>重试</button></> : <><LifeBuoy size={32} /><strong>选择一张工单</strong><p>在这里查看会话、Agent 执行和处理结果。</p></>}
        </div>
      </main>
    );
  }

  const latestRun = detail.runs.at(-1);
  const moveTo: Status[] = detail.status === "pending_approval" ? [] : detail.status === "open" ? ["needs_human", "resolved"] : detail.status === "needs_human" ? ["open", "resolved"] : ["open"];
  const draftDisabled = detail.status === "resolved" || props.running;

  return (
    <main id="workspace-main" className="conversation">
      <header className="thread-heading">
        <div className="thread-eyebrow">
          <button type="button" className="icon-button mobile-back" aria-label="返回工单队列" onClick={props.onQueue}><ArrowLeft size={19} /></button>
          <span className="mono">{detail.code}</span><span className="eyebrow-divider" /><PriorityMark priority={detail.priority} />
          <button type="button" className="icon-button inspector-toggle" id="inspector-toggle" aria-label={props.compact ? "查看工单详情" : props.inspectorOpen ? "收起工单详情" : "展开工单详情"} aria-expanded={props.inspectorOpen && !props.compact} onClick={props.onInspect}><PanelRight size={17} /></button>
        </div>
        <h1 id="thread-title" tabIndex={-1}>{detail.title}</h1>
        <div className="thread-heading-actions">
          <StatusMark status={detail.status} pill />
          {moveTo.length > 0 && (
            <div className="transition-wrap">
              <button className="text-button" type="button" aria-expanded={showTransition} onClick={() => setShowTransition(!showTransition)}>变更状态 <ChevronRight size={13} /></button>
              {showTransition && (
                <div className="action-dropdown">
                  {moveTo.map((status) => <button type="button" disabled={props.refreshing} key={status} onClick={() => { setShowTransition(false); props.onTransition(status); }}>{stateNames[status]} <ArrowRight size={13} /></button>)}
                </div>
              )}
            </div>
          )}
        </div>
      </header>

      <nav className="thread-tabs" aria-label="工单内容">
        <button type="button" className={tab === "thread" ? "selected" : ""} aria-pressed={tab === "thread"} onClick={() => setTab("thread")}>会话 <span>{detail.messages.length}</span></button>
        <button type="button" className={tab === "audit" ? "selected" : ""} aria-pressed={tab === "audit"} onClick={() => setTab("audit")}><History size={14} />活动记录 <span>{detail.audit.length}</span></button>
      </nav>
      <div ref={scroll} className="thread-scroll" onScroll={(event) => { const node = event.currentTarget; follow.current = node.scrollHeight - node.scrollTop - node.clientHeight < 120; }}>
        {props.error && <div className="thread-feedback"><Feedback message={props.error} /></div>}
        {tab === "thread" ? (
          <div className="thread-body">
            {detail.messages.map((message, index) => {
              const date = day(message.created_at);
              const showDate = index === 0 || date !== day(detail.messages[index - 1].created_at);
              const run = detail.runs.find(({ id }) => id === message.run_id);
              return (
                <Fragment key={message.id}>
                  {showDate && <div className="day-divider"><span>{date}</span></div>}
                  {message.role === "assistant" ? <AgentOutput run={run} body={message.body} createdAt={message.created_at} onEvidence={props.onEvidence} /> : (
                    <article className="message">
                      <div className={`message-avatar${message.role === "operator" ? " operator-avatar" : " customer-avatar"}`}>{message.role === "operator" ? <UserRound size={16} /> : detail.customer.name.slice(-2)}</div>
                      <div className="message-content">
                        <div className="message-header"><strong>{message.role === "customer" ? detail.customer.name : "客服"}</strong><span className="message-tag">{message.role === "customer" ? "客户" : "发给 Agent"}</span><time dateTime={message.created_at}>{time(message.created_at)}</time></div>
                        <p className="customer-message">{message.body}</p>
                      </div>
                    </article>
                  )}
                </Fragment>
              );
            })}
            {!detail.messages.length && <div className="panel-state">暂无会话消息。</div>}
            {!props.live && latestRun?.status === "failed" && !detail.messages.some((message) => message.role === "assistant" && message.run_id === latestRun.id) && (
              <div className="failed-run"><Feedback message="最近一次 Agent 运行失败，可展开查看记录。" /><ToolTimeline steps={latestRun.steps} /></div>
            )}
            {props.live && (
              <>
                <article className="message"><div className="message-avatar operator-avatar"><UserRound size={16} /></div><div className="message-content"><div className="message-header"><strong>客服</strong><span className="message-tag">发给 Agent</span></div><p className="customer-message">{props.live.question}</p></div></article>
                <article className="message agent-message">
                  <div className="message-avatar agent-avatar"><Sparkles size={16} /></div>
                  <div className="message-content">
                    <div className="message-header"><strong>ServicePilot Agent</strong><span className="message-tag live"><i />执行中</span></div>
                    <ToolTimeline steps={props.live.steps} running />
                    {props.live.text && <div className="agent-answer"><p>{props.live.text}<span className="stream-cursor" aria-hidden="true" /></p></div>}
                  </div>
                </article>
              </>
            )}
          </div>
        ) : <Audit detail={detail} />}
      </div>
      {tab === "thread" && (
        <form className="composer" onSubmit={start}>
          {props.runError && <Feedback message={props.runError} />}
          <label className="sr-only" htmlFor="agent-request">发给 Agent 的问题</label>
          <div className="composer-field">
            <textarea
              id="agent-request"
              rows={2}
              value={props.draft}
              maxLength={3000}
              disabled={draftDisabled}
              onChange={(event) => props.onDraft(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter" && (event.metaKey || event.ctrlKey) && !event.nativeEvent.isComposing) start(event);
              }}
              placeholder={detail.status === "resolved" ? "重新打开工单后可继续处理" : "让 Agent 查询账户、订单或订阅…"}
            />
            <div className="composer-actions">
              <span><Sparkles size={15} />Agent</span>
              <div><kbd aria-hidden="true">⌘ ↵</kbd><button type="submit" className="button primary" disabled={draftDisabled || props.draft.trim().length < 2}>{props.running ? <Busy label="正在运行" /> : <><Play size={13} />运行 Agent</>}</button></div>
            </div>
          </div>
        </form>
      )}
    </main>
  );
}

function Audit({ detail }: { detail: Detail }) {
  const eventNames: Record<string, string> = {
    "ticket.created": "创建工单",
    "ticket.transitioned": "变更工单状态",
    "approval.requested": "提交审批",
    "approval.approved": "批准并执行",
    "approval.rejected": "驳回操作",
    "approval.stale": "提议已失效",
    "run.started": "启动 Agent",
    "run.succeeded": "Agent 执行完成",
    "run.failed": "Agent 执行失败",
    "renewal.paused": "关闭自动续费",
  };
  return (
    <div className="audit-list">
      {!detail.audit.length && <div className="panel-state">暂无活动记录。</div>}
      {detail.audit.map((entry) => (
        <details key={entry.id} className="audit-row">
          <summary><History size={16} /><span><strong>{eventNames[entry.event] ?? entry.event}</strong><small>{entry.actor}</small></span><time dateTime={entry.created_at}>{day(entry.created_at)} {time(entry.created_at)}</time><ChevronRight className="disclosure" size={14} /></summary>
          {entry.details != null && <pre>{JSON.stringify(entry.details, null, 2)}</pre>}
        </details>
      ))}
    </div>
  );
}
