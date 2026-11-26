import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { X } from "lucide-react";

/* ----------------------------------------------------------------- toasts */
type ToastKind = "info" | "ok" | "err";
interface Toast { id: number; kind: ToastKind; text: string }
const ToastCtx = createContext<(text: string, kind?: ToastKind) => void>(() => undefined);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Toast[]>([]);
  const push = useCallback((text: string, kind: ToastKind = "info") => {
    const id = Date.now() + Math.random();
    setItems((prev) => [...prev, { id, kind, text }]);
    setTimeout(() => setItems((prev) => prev.filter((t) => t.id !== id)), kind === "err" ? 6000 : 3500);
  }, []);
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div className="toast-stack">
        {items.map((t) => (
          <div key={t.id} className={`toast ${t.kind}`}>{t.text}</div>
        ))}
      </div>
    </ToastCtx.Provider>
  );
}

export const useToast = () => useContext(ToastCtx);

/* ----------------------------------------------------------------- small pieces */
export function Spinner() {
  return <span className="spinner" aria-label="загрузка" />;
}

export function Badge({ kind = "", children, title }: { kind?: string; children: ReactNode; title?: string }) {
  return <span className={`badge ${kind}`} title={title}>{children}</span>;
}

const KIND_TITLES: Record<string, string> = { algorithm: "Алгоритм", library: "Библиотеки", ai: "ИИ через API", tool: "Инструменты" };

export function KindBadge({ kind }: { kind: string }) {
  return <Badge kind={`kind-${kind}`}>{KIND_TITLES[kind] ?? kind}</Badge>;
}

const TESTS_STATUS: Record<string, [string, string]> = {
  none: ["", "нет тестов"],
  generating: ["info", "генерация…"],
  ready: ["ok", "готовы"],
  failed: ["err", "ошибка"],
  outdated: ["warn", "устарели"],
};

export function TestsStatusBadge({ status, count }: { status: string; count?: number }) {
  const [kind, text] = TESTS_STATUS[status] ?? ["", status];
  return <Badge kind={kind}>{status === "ready" && count !== undefined ? `${count} тестов` : text}</Badge>;
}

export function Modal({ title, onClose, children, wide, actions }: {
  title: ReactNode; onClose: () => void; children: ReactNode; wide?: boolean; actions?: ReactNode;
}) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className={`modal ${wide ? "wide" : ""}`} role="dialog">
        <div className="modal-head">
          <h2>{title}</h2>
          {actions}
          <button className="btn ghost icon" onClick={onClose} title="Закрыть (Esc)"><X size={18} /></button>
        </div>
        <div className="modal-body">{children}</div>
      </div>
    </div>
  );
}

export function Field({ label, hint, error, children }: { label: ReactNode; hint?: ReactNode; error?: ReactNode; children: ReactNode }) {
  return (
    <div className="field">
      <label>{label}</label>
      {children}
      {error ? <div className="error">{error}</div> : hint ? <div className="hint">{hint}</div> : null}
    </div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty">{children}</div>;
}

export function ProgressBar({ value, kind = "" }: { value: number; kind?: string }) {
  return (
    <div className={`progress ${kind}`}>
      <div style={{ width: `${Math.round(Math.max(0, Math.min(1, value)) * 100)}%` }} />
    </div>
  );
}

export function fmtMs(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return "—";
  if (ms < 1) return `${ms.toFixed(2)} мс`;
  if (ms < 1000) return `${Math.round(ms)} мс`;
  return `${(ms / 1000).toFixed(ms < 10000 ? 2 : 1)} с`;
}

export function fmtKb(kb: number | null | undefined): string {
  if (!kb) return "—";
  if (kb < 1024) return `${kb} КБ`;
  return `${(kb / 1024).toFixed(1)} МБ`;
}

export function fmtDate(iso: string): string {
  const d = new Date(iso.endsWith("Z") ? iso : iso + "Z");
  return d.toLocaleString("ru-RU", { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" });
}
