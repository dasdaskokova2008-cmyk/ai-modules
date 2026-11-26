import { useEffect, useState } from "react";
import { CheckCircle2, ExternalLink, Plug, RefreshCw, Star, Trash2, XCircle, Zap } from "lucide-react";
import { api } from "../api";
import type { Preset, Provider } from "../types";
import { Badge, Field, Modal, Spinner, useToast } from "../components/ui";
import { loadModules } from "../components/EnginePicker";

export function ProvidersPage() {
  const [providers, setProviders] = useState<Provider[] | null>(null);
  const [presets, setPresets] = useState<Preset[]>([]);
  const [connect, setConnect] = useState<Preset | null>(null);
  const [error, setError] = useState<string | null>(null);

  const reload = () => {
    api.providers().then(setProviders).catch((e) => setError(e.message));
    loadModules(true).catch(() => undefined);
  };
  useEffect(() => {
    reload();
    api.presets().then(setPresets).catch(() => undefined);
  }, []);

  return (
    <div className="page">
      <div className="page-head">
        <h1>ИИ-провайдеры</h1>
        <span className="spacer" />
        <button className="btn ghost" onClick={reload}><RefreshCw size={16} /></button>
      </div>
      <div className="alert info" style={{ marginBottom: 16 }}>
        ИИ-движки модулей обращаются к внешним моделям через единый интерфейс (OpenAI-совместимый API или GigaChat).
        В каталоге — сервисы с бесплатной квотой и без известных территориальных ограничений. Ключи хранятся в базе
        приложения на сервере и не показываются целиком. Подробности и источники — в документации <span className="mono">docs/ru/ai-providers.md</span>.
      </div>
      {error && <div className="alert err">{error}</div>}

      <h2 style={{ margin: "8px 0 12px" }}>Подключённые</h2>
      {!providers ? <Spinner /> : providers.length === 0 ? (
        <div className="alert warn">Нет подключённых провайдеров — ИИ-движки недоступны. Подключите один из каталога ниже.</div>
      ) : (
        <div className="col" style={{ gap: 12 }}>
          {providers.map((p) => <ProviderCard key={p.id} p={p} preset={presets.find((x) => x.id === p.preset)} onChange={reload} />)}
        </div>
      )}

      <h2 style={{ margin: "28px 0 12px" }}>Каталог</h2>
      <div className="grid-3">
        {presets.map((preset) => (
          <div key={preset.id} className="card">
            <div className="card-body col" style={{ gap: 8, height: "100%" }}>
              <div className="row"><b className="grow">{preset.title}</b>
                {!preset.requires_key && <Badge kind="ok">без ключа</Badge>}</div>
              <div className="faint"><b>Бесплатно:</b> {preset.free_quota}</div>
              <div className="faint"><b>Доступность:</b> {preset.geo}</div>
              {preset.notes && <div className="faint">{preset.notes}</div>}
              <span className="grow" />
              <div className="row">
                {preset.signup_url && <a href={preset.signup_url} target="_blank" rel="noreferrer" className="btn sm ghost"><ExternalLink size={13} /> Получить ключ</a>}
                <span className="grow" />
                <button className="btn sm primary" onClick={() => setConnect(preset)}><Plug size={13} /> Подключить</button>
              </div>
            </div>
          </div>
        ))}
      </div>
      {connect && <ConnectModal preset={connect} onClose={() => setConnect(null)} onDone={() => { setConnect(null); reload(); }} />}
    </div>
  );
}

function ProviderCard({ p, preset, onChange }: { p: Provider; preset?: Preset; onChange: () => void }) {
  const toast = useToast();
  const [model, setModel] = useState(p.model);
  const [models, setModels] = useState<string[]>(preset?.models ?? []);
  const [key, setKey] = useState("");
  const [testing, setTesting] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);
  const [loadingModels, setLoadingModels] = useState(false);

  const update = async (data: Record<string, unknown>, message = "Сохранено") => {
    try {
      await api.updateProvider(p.id, data);
      toast(message, "ok");
      onChange();
    } catch (e) {
      toast(e instanceof Error ? e.message : String(e), "err");
    }
  };

  const test = async () => {
    setTesting(true);
    setResult(null);
    try {
      const r = await api.testProvider(p.id);
      setResult(r.ok ? { ok: true, text: `Ответ «${r.answer}» за ${((r.latency_ms ?? 0) / 1000).toFixed(1)} с (${r.model})` } : { ok: false, text: r.error ?? "ошибка" });
    } catch (e) {
      setResult({ ok: false, text: e instanceof Error ? e.message : String(e) });
    } finally {
      setTesting(false);
      onChange();
    }
  };

  const fetchModels = async () => {
    setLoadingModels(true);
    try {
      const r = await api.providerModels(p.id);
      setModels(r.models);
      toast(`Моделей: ${r.models.length}`, "ok");
    } catch (e) {
      toast(e instanceof Error ? e.message : String(e), "err");
    } finally {
      setLoadingModels(false);
    }
  };

  return (
    <div className="card" style={{ opacity: p.enabled ? 1 : 0.65 }}>
      <div className="card-head">
        <b>{p.name}</b>
        {p.is_default && <Badge kind="info"><Star size={11} /> по умолчанию</Badge>}
        {!p.enabled && <Badge>отключён</Badge>}
        <span className="spacer" />
        <span className="faint">{p.usage_today ? `сегодня: ${p.usage_today.requests} запросов, ${p.usage_today.prompt_tokens + p.usage_today.completion_tokens} токенов${p.usage_today.errors ? `, ошибок ${p.usage_today.errors}` : ""}` : "сегодня не использовался"}</span>
      </div>
      <div className="card-body col" style={{ gap: 10 }}>
        <div className="faint">{p.free_quota}</div>
        <div className="row wrap" style={{ gap: 8 }}>
          <span className="faint">Модель:</span>
          <input list={`models-${p.id}`} value={model} onChange={(e) => setModel(e.target.value)} style={{ width: 320 }} />
          <datalist id={`models-${p.id}`}>{models.map((m) => <option key={m} value={m} />)}</datalist>
          <button className="btn sm" onClick={fetchModels} disabled={loadingModels}>{loadingModels ? <Spinner /> : null} Список моделей</button>
          {model !== p.model && <button className="btn sm primary" onClick={() => update({ model })}>Сохранить модель</button>}
        </div>
        {(p.requires_key || p.has_key || !!preset?.key_hint || p.preset === "custom") && (
          <div className="row wrap" style={{ gap: 8 }}>
            <span className="faint">Ключ:</span>
            <span className="mono">{p.has_key ? p.key_preview : "не задан"}</span>
            <input type="password" placeholder={p.has_key ? "новый ключ" : "вставьте ключ"} value={key} onChange={(e) => setKey(e.target.value)} style={{ width: 260 }} />
            {key && <button className="btn sm primary" onClick={() => { update({ api_key: key }, "Ключ сохранён"); setKey(""); }}>Сохранить ключ</button>}
          </div>
        )}
        <div className="row wrap" style={{ gap: 8 }}>
          <button className="btn sm" onClick={test} disabled={testing}>{testing ? <Spinner /> : <Zap size={14} />} Проверить подключение</button>
          {!p.is_default && <button className="btn sm" onClick={() => update({ is_default: true }, "Провайдер выбран по умолчанию")}><Star size={14} /> Сделать основным</button>}
          <button className="btn sm" onClick={() => update({ enabled: !p.enabled }, p.enabled ? "Отключён" : "Включён")}>{p.enabled ? "Отключить" : "Включить"}</button>
          <span className="grow" />
          <button className="btn sm danger" onClick={async () => {
            if (!window.confirm(`Удалить провайдера «${p.name}»?`)) return;
            await api.deleteProvider(p.id);
            onChange();
          }}><Trash2 size={14} /> Удалить</button>
        </div>
        {result && (
          <div className={`alert ${result.ok ? "ok" : "err"} row`}>
            {result.ok ? <CheckCircle2 size={16} /> : <XCircle size={16} />}<span>{result.text}</span>
          </div>
        )}
      </div>
    </div>
  );
}

function ConnectModal({ preset, onClose, onDone }: { preset: Preset; onClose: () => void; onDone: () => void }) {
  const [name, setName] = useState(preset.title);
  const [baseUrl, setBaseUrl] = useState(preset.base_url);
  const [key, setKey] = useState("");
  const [model, setModel] = useState(preset.default_model);
  const [extra, setExtra] = useState<Record<string, string>>(
    Object.fromEntries(preset.extra_fields.map((f) => [f.key, f.default ?? ""])),
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const toast = useToast();

  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      const created = await api.createProvider({ preset: preset.id, name, base_url: baseUrl, api_key: key || null, model, extra });
      const test = await api.testProvider(created.id);
      toast(test.ok ? `Подключено: ответ за ${((test.latency_ms ?? 0) / 1000).toFixed(1)} с` : `Подключено, но проверка не прошла: ${test.error}`, test.ok ? "ok" : "err");
      onDone();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal title={`Подключение: ${preset.title}`} onClose={onClose}>
      <div className="stack">
        <div className="faint">{preset.free_quota}. {preset.geo}.</div>
        <Field label="Название"><input value={name} onChange={(e) => setName(e.target.value)} /></Field>
        <Field label="Адрес API (base URL)" hint={preset.id === "ollama" ? "Адрес вашего сервера Ollama, оканчивается на /v1" : undefined}>
          <input value={baseUrl} onChange={(e) => setBaseUrl(e.target.value)} className="mono" />
        </Field>
        {(preset.requires_key || preset.key_hint || preset.id === "custom") && (
          <Field label={`Ключ${preset.requires_key ? "" : " (необязательно)"}`} hint={preset.key_hint}>
            <input type="password" value={key} onChange={(e) => setKey(e.target.value)} />
          </Field>
        )}
        {preset.extra_fields.map((f) => (
          <Field key={f.key} label={f.title + (f.required ? "" : " (необязательно)")}>
            <input value={extra[f.key] ?? ""} onChange={(e) => setExtra((x) => ({ ...x, [f.key]: e.target.value }))} />
          </Field>
        ))}
        <Field label="Модель">
          <input list="preset-models" value={model} onChange={(e) => setModel(e.target.value)} className="mono" />
          <datalist id="preset-models">{preset.models.map((m) => <option key={m} value={m} />)}</datalist>
        </Field>
        {error && <div className="alert err">{error}</div>}
        <div className="row">
          {preset.docs_url && <a href={preset.docs_url} target="_blank" rel="noreferrer" className="faint">Документация сервиса</a>}
          <span className="grow" />
          <button className="btn primary" onClick={submit} disabled={busy}>{busy ? <Spinner /> : <Plug size={15} />} Подключить и проверить</button>
        </div>
      </div>
    </Modal>
  );
}
