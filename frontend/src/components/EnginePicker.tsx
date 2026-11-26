import { useEffect, useState } from "react";
import { api } from "../api";
import type { ModuleInfo, Provider } from "../types";

let modulesPromise: Promise<ModuleInfo[]> | null = null;

export function loadModules(force = false): Promise<ModuleInfo[]> {
  if (!modulesPromise || force) modulesPromise = api.modules().then((r) => r.modules).catch((e) => {
    modulesPromise = null;
    throw e;
  });
  return modulesPromise;
}

export function useModules() {
  const [modules, setModules] = useState<ModuleInfo[]>([]);
  useEffect(() => {
    loadModules().then(setModules).catch(() => setModules([]));
  }, []);
  return modules;
}

export function useProviders() {
  const [providers, setProviders] = useState<Provider[]>([]);
  useEffect(() => {
    api.providers().then((ps) => setProviders(ps.filter((p) => p.enabled))).catch(() => setProviders([]));
  }, []);
  return providers;
}

const KIND_SHORT: Record<string, string> = { algorithm: "алгоритм", library: "библиотеки", ai: "ИИ", tool: "инструмент" };

/** Engine selector of one module (+ AI provider selector when an AI engine is chosen). */
export function EnginePicker({ moduleId, engine, onEngine, providerId, onProvider, label, allowAi = true }: {
  moduleId: string;
  engine: string;
  onEngine: (id: string) => void;
  providerId: number | null;
  onProvider: (id: number | null) => void;
  label?: string;
  allowAi?: boolean;
}) {
  const modules = useModules();
  const providers = useProviders();
  const found = modules.find((m) => m.id === moduleId);
  const module = found && !allowAi ? { ...found, engines: found.engines.filter((e) => e.kind !== "ai") } : found;
  const selected = module?.engines.find((e) => e.id === engine);

  useEffect(() => {
    if (selected?.kind === "ai" && providerId === null && providers.length) {
      onProvider((providers.find((p) => p.is_default) ?? providers[0]).id);
    }
  }, [selected?.kind, providerId, providers, onProvider]);

  return (
    <div className="row wrap" style={{ gap: 6 }}>
      {label && <span className="faint">{label}</span>}
      <select value={engine} onChange={(e) => onEngine(e.target.value)} title={selected?.description}>
        {(module?.engines ?? [{ id: engine, title: engine, kind: "" }]).map((e) => (
          <option key={e.id} value={e.id}>{e.title}{e.kind ? ` · ${KIND_SHORT[e.kind] ?? e.kind}` : ""}</option>
        ))}
      </select>
      {selected?.kind === "ai" && (
        providers.length ? (
          <select value={providerId ?? ""} onChange={(e) => onProvider(e.target.value ? Number(e.target.value) : null)}>
            {providers.map((p) => <option key={p.id} value={p.id}>{p.name} · {p.model}</option>)}
          </select>
        ) : <span className="badge warn">нет подключённых ИИ — см. «ИИ-провайдеры»</span>
      )}
    </div>
  );
}
