import { ArrowRight, BookOpen, ChevronRight, CircleCheck, ClipboardCheck, Clock3, FileText, PanelRightClose, ShieldCheck, UserRound } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { errorMessage, request, type Approval, type Decision, type Detail, type Evidence, type Session } from "./api";
import { accountStatus, Busy, currency, day, Feedback, PlanName } from "./presentation";

const approvalNames = { pending: "待人工审批", approved: "已批准", rejected: "已驳回", stale: "已失效" };

function Renewal({ value }: { value: unknown }) {
  return <>{typeof value === "boolean" ? (value ? "开启" : "关闭") : "—"}</>;
}

export function Inspector({ detail, session, focus, onClose, onDecide }: { detail: Detail | null; session: Session; focus: { id: number } | null; onClose: () => void; onDecide: (approval: Approval, decision: Decision) => void }) {
  const sources = useRef<HTMLDivElement>(null);
  const approval = detail?.approvals.find((item) => item.status === "pending") ?? detail?.approvals.at(-1);
  const evidence = detail?.runs.flatMap((run) => run.evidence) ?? [];
  const uniqueEvidence = [...new Map(evidence.map((record) => [record.document_id, record])).values()];

  useEffect(() => {
    if (!focus || !sources.current) return;
    const item = sources.current.querySelector<HTMLDetailsElement>(`[data-document-id="${focus.id}"]`);
    if (item) {
      item.open = true;
      item.querySelector("summary")?.focus({ preventScroll: true });
      item.scrollIntoView({ block: "nearest", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth" });
    }
  }, [focus, detail?.id]);

  return (
    <aside className="inspector" aria-label="工单详情">
      <div className="inspector-heading"><h2 id="inspector-heading" tabIndex={-1}>工单详情</h2><button type="button" className="icon-button" aria-label="收起详情栏" title="收起详情栏" onClick={onClose}><PanelRightClose size={17} /></button></div>
      {!detail ? <div className="panel-state">选择工单后查看详情。</div> : (
        <div className="inspector-scroll">
          {approval && (
            <section className={`review-section ${approval.status}`} aria-labelledby="review-heading">
              <div className="aside-section-heading"><h3 id="review-heading"><ShieldCheck size={15} />操作审批</h3></div>
              <div className="approval-card">
                <div className="approval-state">{approval.status === "approved" ? <CircleCheck size={14} /> : <Clock3 size={14} />}{approvalNames[approval.status]}</div>
                <h4>{approval.title}</h4>
                <p>{approval.reason}</p>
                {approval.action === "pause_renewal" && (
                  <div className="approval-diff"><span>自动续费</span><div><Renewal value={approval.before?.auto_renew} /><ArrowRight size={13} /><strong><Renewal value={approval.after?.auto_renew} /></strong></div></div>
                )}
                {approval.status === "pending" && session.role === "reviewer" && (
                  <div className="approval-actions"><button type="button" className="button" onClick={() => onDecide(approval, "reject")}>驳回</button><button type="button" className="button primary" onClick={() => onDecide(approval, "approve")}><CheckSmall />批准并执行</button></div>
                )}
                {approval.status === "pending" && session.role !== "reviewer" && <div className="approval-note">等待有权限的审批员处理。</div>}
                {approval.decision_reason && <div className="approval-note">审批理由 · {approval.decision_reason}</div>}
              </div>
            </section>
          )}
          <section className="aside-section" aria-labelledby="customer-heading">
            <div className="aside-section-heading"><h3 id="customer-heading"><UserRound size={15} />客户与业务</h3></div>
            <div className="customer-profile"><span className="message-avatar customer-avatar">{detail.customer.name.slice(-2)}</span><div><strong>{detail.customer.name}</strong><span>{detail.customer.company ?? detail.customer.email}</span></div></div>
            <dl className="properties">
              <div><dt>邮箱</dt><dd title={detail.customer.email}>{detail.customer.email}</dd></div>
              <div><dt>账户状态</dt><dd>{accountStatus(detail.customer.status)}</dd></div>
              <div><dt>订阅方案</dt><dd>{detail.subscription ? <><PlanName plan={detail.subscription.plan} /> · {accountStatus(detail.subscription.status)}</> : "暂无订阅"}</dd></div>
              {detail.subscription && <><div><dt>订阅续费日</dt><dd>{day(detail.subscription.renews_at)}</dd></div><div><dt>自动续费</dt><dd><span className={detail.subscription.auto_renew ? "renewal-enabled" : "renewal-disabled"}><i /><Renewal value={detail.subscription.auto_renew} /></span></dd></div></>}
              <div><dt>最近订单</dt><dd className="mono">{detail.order?.code ?? "暂无订单"}</dd></div>
              {detail.order && <div><dt>订单金额</dt><dd>{currency(detail.order.amount_cents, detail.order.currency)} · {accountStatus(detail.order.status)}</dd></div>}
            </dl>
          </section>
          <section className="aside-section" aria-labelledby="sources-heading">
            <div className="aside-section-heading"><h3 id="sources-heading"><BookOpen size={15} />引用证据</h3><span className="count">{uniqueEvidence.length}</span></div>
            <div className="source-list" ref={sources}>
              {!uniqueEvidence.length && <p className="context-empty">运行 Agent 后查看引用。</p>}
              {uniqueEvidence.map((source) => <Source key={source.document_id} source={source} />)}
            </div>
          </section>
        </div>
      )}
    </aside>
  );
}

function CheckSmall() {
  return <ClipboardCheck size={15} />;
}

function Source({ source }: { source: Evidence }) {
  return (
    <details className="source" data-document-id={source.document_id}>
      <summary><span className="source-icon"><FileText size={15} /></span><span><strong>{source.title}</strong><small>{source.section}</small></span><ChevronRight className="disclosure" size={14} /></summary>
      <p>{source.excerpt}</p>
    </details>
  );
}

type KnowledgeRecord = Omit<Evidence, "document_id"> & { id: number };

export function Knowledge() {
  const [records, setRecords] = useState<KnowledgeRecord[] | null>(null);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    const guard = new AbortController();
    setError("");
    request<KnowledgeRecord[]>("/kb", { signal: guard.signal }).then(setRecords).catch((problem) => {
      if (!guard.signal.aborted) setError(errorMessage(problem));
    });
    return () => guard.abort();
  }, [retry]);

  return (
    <main id="workspace-main" className="knowledge">
      <div className="knowledge-heading"><span>服务资源</span><h1>知识库</h1><p>Agent 检索后可在会话中引用的业务政策。</p></div>
      {!records && !error && <Busy label="正在加载知识文档" />}
      {error && <><Feedback message={error} /><button type="button" className="button" onClick={() => setRetry(retry + 1)}>重试</button></>}
      {records?.length === 0 && <div className="panel-state">尚未发布知识文档。</div>}
      {records?.map(({ id, ...record }) => <Source key={id} source={{ ...record, document_id: id }} />)}
    </main>
  );
}
