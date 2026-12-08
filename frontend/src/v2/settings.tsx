import { CircleCheck, KeyRound, Play, Plus, ServerCog } from "lucide-react";
import { useState, type FormEvent } from "react";
import { useResource, write } from "./api";
import { Alert, Dialog, Empty, Loading, PanelHead, Status } from "./ui";

type Model = {
  id: number; name: string; provider: string; base_url: string; model: string; enabled: boolean;
  has_key: boolean; tool_calling_verified: boolean; scope: string; temperature: number; max_tokens: number;
  timeout_seconds: number; fallback_rules: boolean; token_budget: number;
};
type Connection = { ok: boolean; tool_calling_verified: boolean; error_code?: string; message?: string };

export function Settings() {
  const source = useResource<{ can_manage: boolean; items: Model[] }>("/v2/models");
  const [model, setModel] = useState<Model | null>();
  const [selection, setSelection] = useState<number>();
  const [working, setWorking] = useState(false);
  const [actionResult, setActionResult] = useState<{ id: number; feedback: Connection } | null>(null);
  const [error, setError] = useState<unknown>(null);
  const items = source.data?.items ?? [];
  const selected = items.find(item => item.id === selection) ?? items.find(item => item.enabled) ?? items[0];

  async function change(action: "test" | "activate" | "deactivate", item: Model) {
    setError(null);
    setWorking(true);
    try {
      if (action === "test") {
        setActionResult({ id: item.id, feedback: await write<Connection>(`/v2/models/${item.id}/test`) });
      } else {
        await write<Model>(`/v2/models/${item.id}/${action}`);
      }
      source.refresh();
    } catch (problem) { setError(problem); }
    finally { setWorking(false); }
  }
  return <div className="sp-page">
    <PanelHead title="AI 模型配置" description="配置提供方、验证连接与 Tool Calling，并决定工作空间使用的模型。" action={source.data?.can_manage && items.length > 0 && <button className="sp-button sp-primary" type="button" onClick={() => setModel(null)}><Plus size={16} />新增模型</button>} />
    <Alert value={source.error ?? error} />
    {source.busy && !source.data ? <Loading /> : source.data && !source.data.can_manage ? <div className="sp-sheet"><Empty text="当前身份没有模型管理权限" caption="工作空间可单独授予模型配置与密钥管理权限。" /></div> : source.data && !items.length ? <section className="sp-sheet sp-primary-empty">
      <Empty text="工作空间目前使用离线规则" caption="配置并启用通过 Tool Calling 验证的模型后，可在工单中使用模型协作。" />
      <button className="sp-button" type="button" onClick={() => setModel(null)}><Plus size={15} />新增模型</button>
    </section> : <div className="sp-detail-grid">
      <section className="sp-sheet"><div className="sp-list">{items.length ? items.map(item => <button key={item.id} type="button" data-active={selected?.id === item.id} onClick={() => setSelection(item.id)}><div><small>{item.provider.replaceAll("_"," ")}</small><b>{item.name}</b><em>{item.model}</em></div><Status value={item.enabled ? "active" : "draft"} /></button>) : <Empty text="暂无模型配置" caption="当前运行使用本地离线规则。" />}</div></section>
      <section className="sp-sheet">{selected ? <div className="sp-resource-detail">
        <header><div><small className="sp-kv">PROVIDER / {selected.id}</small><h2>{selected.name}</h2></div><button className="sp-button" type="button" onClick={() => setModel(selected)}>编辑</button></header>
        <dl className="sp-key-values">
          <div><dt>模型 ID</dt><dd>{selected.model}</dd></div><div><dt>Base URL</dt><dd>{selected.base_url}</dd></div>
          <div><dt>端点类型</dt><dd>{selected.scope === "local" ? "已授权本地端点" : "公开 HTTPS"}</dd></div><div><dt>API Key</dt><dd>{selected.has_key ? "•••••••• 已设置" : "未设置"}</dd></div>
          <div><dt>Temperature</dt><dd>{selected.temperature}</dd></div><div><dt>最大输出 Token</dt><dd>{selected.max_tokens}</dd></div><div><dt>超时</dt><dd>{selected.timeout_seconds} 秒</dd></div>
          <div><dt>单次运行 Token 预算</dt><dd>{selected.token_budget}</dd></div><div><dt>失败降级</dt><dd>{selected.fallback_rules ? "回到离线规则" : "显式失败"}</dd></div>
          <div><dt>Tool Calling</dt><dd>{selected.tool_calling_verified ? "已通过调用验证" : "等待连接验证"}</dd></div>
        </dl>
        {actionResult?.id === selected.id && (actionResult.feedback.ok ?
          <p className="sp-sent" role="status"><CircleCheck size={15} />{actionResult.feedback.message ?? "连接和工具调用已验证。"}</p> :
          <Alert value={actionResult.feedback.message ?? actionResult.feedback.error_code ?? "连接测试失败"} />)}
        <footer><button type="button" className="sp-button" disabled={working} onClick={() => void change("test", selected)}><Play size={14} />{working ? "处理中…" : "测试连接与工具"}</button>
          <button type="button" className="sp-button sp-primary" disabled={working || (!selected.enabled && !selected.tool_calling_verified)} onClick={() => void change(selected.enabled ? "deactivate" : "activate", selected)}><ServerCog size={15} />{selected.enabled ? "停用模型" : "启用模型"}</button></footer>
      </div> : <Empty text="选择一个模型" />}</section>
    </div>}
    {model !== undefined && <ModelEditor model={model} onClose={() => setModel(undefined)} onSaved={item => { setModel(undefined); setSelection(item.id); source.refresh(); }} />}
  </div>;
}

function ModelEditor({ model, onClose, onSaved }: { model: Model | null; onClose: () => void; onSaved: (item: Model) => void }) {
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const key = String(data.get("api_key") ?? "").trim();
    setBusy(true); setError(null);
    try {
      const saved = await write<Model>(model ? `/v2/models/${model.id}` : "/v2/models", {
        name: String(data.get("name")), provider: "openai_compatible", base_url: String(data.get("base_url")),
        model: String(data.get("model")), temperature: Number(data.get("temperature")), max_tokens: Number(data.get("max_tokens")),
        timeout_seconds: Number(data.get("timeout_seconds")), token_budget: Number(data.get("token_budget")), fallback_rules: data.get("fallback_rules") === "on",
        ...(data.get("clear_key") === "on" ? { api_key: null } : key ? { api_key: key } : {}),
      }, model ? "PUT" : "POST");
      onSaved(saved);
    } catch (problem) { setError(problem); }
    finally { setBusy(false); }
  }
  return <Dialog title={model ? "编辑模型" : "新增模型"} onClose={() => { if (!busy) onClose(); }}><form className="sp-form" onSubmit={submit}>
    <div className="sp-form-grid">
      <label>显示名称<input name="name" required defaultValue={model?.name} autoFocus /></label>
      <label>API 提供商<select aria-label="API 提供商"><option>OpenAI Compatible</option></select></label>
    </div>
    <label>Base URL<input type="url" name="base_url" required defaultValue={model?.base_url} placeholder="https://api.example.com/v1" /></label>
    <label>模型 ID<input name="model" required defaultValue={model?.model} /></label>
    <label>API Key<input type="password" name="api_key" autoComplete="off" placeholder={model?.has_key ? "留空时保留已加密密钥" : "可选"} /></label>
    {model?.has_key && <label className="sp-check"><input type="checkbox" name="clear_key" />清除已设置密钥</label>}
    <div className="sp-form-grid"><label>Temperature<input type="number" name="temperature" min="0" max="2" step="0.01" required defaultValue={model?.temperature ?? 0.2} /></label>
      <label>最大输出 Token<input type="number" name="max_tokens" min="64" max="4096" required defaultValue={model?.max_tokens ?? 1024} /></label>
      <label>超时（秒）<input type="number" name="timeout_seconds" min="2" max="45" required defaultValue={model?.timeout_seconds ?? 25} /></label>
      <label>运行 Token 预算<input type="number" name="token_budget" min="1024" max="64000" required defaultValue={model?.token_budget ?? 8192} /></label>
    </div>
    <label className="sp-check"><input name="fallback_rules" type="checkbox" defaultChecked={model?.fallback_rules ?? true} />模型异常时使用离线规则</label>
    <p className="sp-help"><KeyRound size={14} />密钥提交后由服务端加密保存。</p><Alert value={error} />
    <footer><button className="sp-button" type="button" disabled={busy} onClick={onClose}>取消</button><button className="sp-button sp-primary" disabled={busy}>保存模型</button></footer>
  </form></Dialog>;
}
