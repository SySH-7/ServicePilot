import { useCallback, useEffect, useRef, useState } from "react";
import { request } from "../api";
import type { Customer, Priority, Session as StaffSession } from "../api";

export type Page<T> = { items: T[]; total: number; page: number; page_size: number };
export type Session = StaffSession & { capabilities?: string[]; can_manage_models?: boolean };
export type Message = {
  id: number; role?: string; kind?: string; body: string; author?: string; author_name?: string;
  created_at: string; author_id?: number | null; visibility?: string;
};
export type Draft = {
  id: number; body: string; state: string; kind?: string; created_at: string;
  evidence?: Evidence[]; run_id?: number | null;
};
export type Evidence = { document_id?: number; title?: string; section?: string; excerpt?: string; body?: string; version?: number; revision?: number; citation?: string; start?: number; end?: number };
export type Order = { id: number; code: string; amount_cents: number; currency: string; status: string; refunded_cents?: number };
export type Subscription = { id: number; plan: string; auto_renew: boolean; status?: string; renews_at?: string | null };
export type Approval = {
  id: number; ticket_id: number; ticket_code?: string; ticket?: { code: string; title: string }; operation?: string; action?: string; title?: string;
  risk?: string; risk_level?: string; status: string; reason: string; execution_status?: string;
  requester_id?: number; requested_by_id?: number; requested_by?: number | string; initiated_by_id?: number;
  decided_by?: number | string; decided_at?: string | null; decision_reason?: string; created_at: string;
  before: Record<string, unknown>; after: Record<string, unknown>; parameters?: unknown;
  result?: unknown; execution?: unknown; evidence?: Evidence[];
};
export type Ticket = {
  id: number; code: string; title: string; status: string; priority: Priority; customer: Customer;
  assignee_id: number | null; labels: string[]; mode: string; pending_approval: boolean; created_at: string; updated_at: string;
};
export type TicketDetail = Ticket & {
  messages: Message[]; drafts: Draft[]; approvals: Approval[]; orders: Order[]; subscription: Subscription | null;
  audit: { id: number; event: string; actor?: string; details?: unknown; created_at: string }[];
};
export type Member = { id: number; name: string; email: string; role: string };
export type Run = {
  id: number; ticket_id: number; actor_id: number; status: string; mode: "rules" | "model" | null;
  model_id: number | null; model_name: string | null; created_at: string; started_at: string | null;
  finished_at: string | null; retry_of_id: number | null; result_kind: string | null; output: string | null;
  error_code: string | null; error_message: string | null; draft_id: number | null; proposal_id: number | null;
  input_tokens: number | null; output_tokens: number | null; tool_count: number;
  usage_complete: boolean | null; estimated_tokens: number; cancel_requested: boolean;
};

export type RunEvent = { id: number; name: string; data: Record<string, unknown> };
export const terminalRuns = ["succeeded", "failed", "cancelled", "timed_out"];
const terminalEvents = ["run.completed", "run.failed", "run.cancelled", "run.timed_out"];
const events = [
  "run.queued", "run.started", "model.started", "model.completed", "model.failed", "tool.started",
  "tool.completed", "tool.failed", "response.delta", "clarification.requested", "approval.requested",
  "run.fallback", "run.mode", "run.cancel_requested", "operation.proposed", ...terminalEvents,
];

export function useRunEvents(runId: number | null, onTerminal: () => void) {
  const [log, setLog] = useState<{ runId: number; events: RunEvent[] } | null>(null);
  const [state, setState] = useState<"connecting" | "live" | "reconnecting" | "closed">("connecting");
  const end = useRef(onTerminal);
  useEffect(() => { end.current = onTerminal; }, [onTerminal]);
  useEffect(() => {
    if (!runId) return;
    setState("connecting");
    const connection = new EventSource(`/api/v2/runs/${runId}/events`);
    connection.onopen = () => setState("live");
    connection.onerror = () => setState("reconnecting");
    for (const name of events) {
      connection.addEventListener(name, event => {
        const sse = event as MessageEvent<string>;
        let data: Record<string, unknown>;
        try { data = JSON.parse(sse.data) as Record<string, unknown>; }
        catch { return; }
        const id = Number(sse.lastEventId);
        if (!Number.isInteger(id) || id < 1) return;
        setLog(previous => {
          const known = previous?.runId === runId ? previous.events : [];
          return known.some(item => item.id === id) ? previous : { runId, events: [...known, { id, name, data }] };
        });
        if (terminalEvents.includes(name)) {
          connection.close();
          setState("closed");
          end.current();
        }
      });
    }
    return () => connection.close();
  }, [runId]);
  return { events: log?.runId === runId ? log?.events ?? [] : [], state };
}

export function write<T>(path: string, data?: unknown, method = "POST", idempotencyKey?: string) {
  return request<T>(path, {
    method,
    headers: {
      ...(data !== undefined ? { "Content-Type": "application/json" } : {}),
      ...(idempotencyKey ? { "Idempotency-Key": idempotencyKey } : {}),
    },
    body: data === undefined ? undefined : JSON.stringify(data),
  });
}

export function useResource<T>(path: string | null) {
  const [version, setVersion] = useState(0);
  const [snapshot, setSnapshot] = useState<{ path: string; data?: T; error?: unknown; version: number } | null>(null);
  const refresh = useCallback(() => setVersion(value => value + 1), []);
  const setData = useCallback((data: T) => {
    if (path) setSnapshot({ path, data, version });
  }, [path, version]);
  useEffect(() => {
    if (!path) { setSnapshot(null); return; }
    const stop = new AbortController();
    void request<T>(path, { signal: stop.signal }).then(data => {
      if (!stop.signal.aborted) setSnapshot({ path, data, version });
    }).catch(error => {
      if (!stop.signal.aborted) setSnapshot({ path, error, version });
    });
    return () => stop.abort();
  }, [path, version]);
  const current = snapshot?.path === path ? snapshot : null;
  return { data: current?.data, error: current?.error, busy: Boolean(path) && current?.version !== version, refresh, setData };
}

export function searchParams(values: Record<string, string | number | undefined>) {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(values)) if (value !== undefined && value !== "") search.set(key, String(value));
  return search.toString();
}
