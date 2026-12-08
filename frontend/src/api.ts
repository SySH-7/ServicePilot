export type Status = "open" | "pending_approval" | "needs_human" | "resolved";
export type Priority = "low" | "normal" | "high";
export type Session = { id: number; email: string; name: string; role: "agent" | "reviewer"; workspace: string };
export type Customer = { id: number; name: string; email: string; plan: string; status: string; company?: string };
export type Ticket = {
  id: number;
  code: string;
  title: string;
  status: Status;
  priority: Priority;
  created_at: string;
  updated_at: string;
  customer: Customer;
};
export type Evidence = { document_id: number; title: string; section: string; excerpt: string };
export type Step = {
  id: number;
  position: number;
  tool: string;
  label: string;
  status: "succeeded" | "failed";
  input: unknown;
  output: unknown;
  error?: string | null;
  duration_ms: number;
  created_at: string;
};
export type Run = {
  id: number;
  status: "succeeded" | "failed";
  mode: "rules" | "model";
  question: string;
  answer?: string;
  created_at: string;
  finished_at: string;
  steps: Step[];
  evidence: Evidence[];
};
export type Approval = {
  id: number;
  run_id: number;
  status: "pending" | "approved" | "rejected" | "stale";
  action: string;
  title: string;
  reason: string;
  decision_reason?: string;
  created_at: string;
  decided_at: string | null;
  before: Record<string, unknown>;
  after: Record<string, unknown>;
};
export type Detail = Ticket & {
  messages: {
    id: number;
    role: "customer" | "operator" | "assistant";
    body: string;
    created_at: string;
    run_id?: number | null;
  }[];
  runs: Run[];
  approvals: Approval[];
  subscription: { id: number; plan: string; status: string; auto_renew: boolean; renews_at: string } | null;
  order: { id: number; code: string; amount_cents: number; currency: string; status: string; created_at: string } | null;
  audit: { id: number; event: string; actor: string; details: unknown; created_at: string }[];
};
export type NewTicket = { customer_id: number; title: string; body: string; priority: Priority };
export type Decision = "approve" | "reject";

export class ApiError extends Error {
  constructor(readonly status: number, message: string) {
    super(message);
  }
}

async function assertOk(response: Response) {
  if (response.ok) return;
  const { detail } = await response.json().catch(() => ({}));
  let message = typeof detail === "string" ? detail : detail?.[0]?.msg;
  if (!message) message = response.status >= 500 ? "服务暂不可用，请稍后重试。" : "请求未成功，请检查后重试。";
  throw new ApiError(response.status, message);
}

export async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const response = await fetch(`/api${path}`, {
    credentials: "same-origin",
    ...options,
  });
  await assertOk(response);
  return response.status === 204 ? undefined as T : response.json();
}

export function post<T>(path: string, data?: unknown): Promise<T> {
  return request<T>(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: data === undefined ? undefined : JSON.stringify(data),
  });
}

export function errorMessage(error: unknown): string {
  if (error instanceof TypeError) return "无法连接服务，请检查连接后重试。";
  return error instanceof Error ? error.message : "操作失败，请重试。";
}

export type StreamEvent =
  | { event: "run_started"; data: { run_id: number } }
  | { event: "tool"; data: Step }
  | { event: "delta"; data: { text: string } }
  | { event: "completed"; data: { ticket_id: number; run_id: number } }
  | { event: "error"; data: { message: string } };

export async function streamRun(
  ticketId: number,
  question: string,
  key: string,
  onEvent: (event: StreamEvent) => void,
  signal: AbortSignal,
) {
  const response = await fetch(`/api/tickets/${ticketId}/runs`, {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", "Idempotency-Key": key },
    body: JSON.stringify({ question }),
    signal,
  });
  await assertOk(response);
  const reader = response.body?.pipeThrough(new TextDecoderStream()).getReader();
  if (!reader) throw new Error("无法读取 Agent 执行流。");

  let buffer = "";
  let completed = false;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += value;
      const chunks = buffer.split(/\r?\n\r?\n/u);
      buffer = chunks.pop() ?? "";
      for (const chunk of chunks) {
        const lines = chunk.split(/\r?\n/u);
        const event = lines.find((line) => line.startsWith("event:"))?.slice(6).trim();
        const raw = lines.filter((line) => line.startsWith("data:")).map((line) => line.slice(5).trimStart()).join("\n");
        if (!event || !raw) continue;
        const message = { event, data: JSON.parse(raw) } as StreamEvent;
        if (message.event === "error") throw new Error(message.data.message);
        if (message.event === "completed") completed = true;
        onEvent(message);
      }
    }
    if (!completed) throw new Error("执行流提前结束。请刷新工单查看已落库的结果。");
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}
