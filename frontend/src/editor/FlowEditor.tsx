import {
  forwardRef, useCallback, useEffect, useImperativeHandle, useMemo, useRef, useState, type DragEvent, type ReactNode,
} from "react";
import {
  Background, BackgroundVariant, ConnectionLineType, Controls, MiniMap, ReactFlow, ReactFlowProvider,
  useEdgesState, useNodesState, useReactFlow, type Connection, type EdgeChange, type NodeChange,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import {
  ClipboardPaste, Copy, CopyPlus, Download, Eraser, Maximize, Pencil, Redo2, Trash2, Undo2, Upload,
} from "lucide-react";
import type { FcjDocument, NodeKind } from "../types";
import { BlockNode } from "./BlockNode";
import { EditorContext, type EditorActions } from "./context";
import { FlowEdge } from "./FlowEdge";
import { BRANCH_TEXT, GRID, KINDS, branchFromLabel } from "./kinds";
import {
  branchForNewEdge, connectionProblem, emptyDocument, fromFcj, makeEdge, makeNode, newId, semanticKey, toFcj,
  type BlockNode as BlockNodeT, type FlowEdge as FlowEdgeT,
} from "./model";

export interface NodeStatus {
  status: "error" | "warning";
  messages: string[];
}

export interface FlowEditorHandle {
  getDocument: () => FcjDocument;
  setDocument: (doc: FcjDocument) => void;
  addNode: (kind: NodeKind) => void;
  focusNode: (id: string) => void;
}

interface Props {
  initial: FcjDocument;
  taskId?: number | null;
  title?: string | null;
  onChange?: (doc: FcjDocument, semanticChanged: boolean) => void;
  nodeStatus?: Record<string, NodeStatus>;
  edgeErrors?: string[];
  highlight?: string[];
  readOnly?: boolean;
  toolbarExtra?: ReactNode;
  notify?: (text: string, kind?: "info" | "ok" | "err") => void;
  hidden?: boolean; // kept mounted but not displayed (phone tabs) so the editor state survives
  overlay?: ReactNode; // panels drawn over the canvas below the toolbar (tablet drawers)
}

const nodeTypes = Object.fromEntries(Object.keys(KINDS).map((k) => [k, BlockNode]));
const edgeTypes = { flow: FlowEdge };
const CLIPBOARD_KEY = "ai-modules:clipboard";

interface Snapshot {
  nodes: BlockNodeT[];
  edges: FlowEdgeT[];
}

function cleanSnapshot(nodes: BlockNodeT[], edges: FlowEdgeT[]): Snapshot {
  return {
    nodes: nodes.map((n) => ({
      id: n.id, type: n.type, position: { ...n.position }, width: n.width, height: n.height, data: { label: n.data.label },
    })),
    edges: edges.map((e) => ({ ...e, selected: false, data: { branch: e.data?.branch ?? null, label: e.data?.label ?? "" } })),
  };
}

function isTyping(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null;
  if (!el) return false;
  return el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.tagName === "SELECT" || el.isContentEditable;
}

const Inner = forwardRef<FlowEditorHandle, Props>(function Inner(props, ref) {
  const { initial, taskId, title, onChange, nodeStatus, edgeErrors, highlight, readOnly = false, toolbarExtra, notify, hidden, overlay } = props;
  const start = useMemo(() => fromFcj(initial), []); // eslint-disable-line react-hooks/exhaustive-deps
  const [nodes, setNodes, onNodesChangeBase] = useNodesState<BlockNodeT>(start.nodes);
  const [edges, setEdges, onEdgesChangeBase] = useEdgesState<FlowEdgeT>(start.edges);
  const rf = useReactFlow<BlockNodeT, FlowEdgeT>();
  const wrapper = useRef<HTMLDivElement>(null);
  const nodesRef = useRef(nodes);
  const edgesRef = useRef(edges);
  nodesRef.current = nodes;
  edgesRef.current = edges;

  // ------------------------------------------------------------------ history
  const history = useRef<{ stack: Snapshot[]; index: number }>({ stack: [cleanSnapshot(start.nodes, start.edges)], index: 0 });
  const pending = useRef(false);
  const [historyTick, setHistoryTick] = useState(0);
  const markCommit = useCallback(() => {
    pending.current = true;
  }, []);

  useEffect(() => {
    if (!pending.current) return;
    pending.current = false;
    const snap = cleanSnapshot(nodes, edges);
    const h = history.current;
    if (JSON.stringify(h.stack[h.index]) === JSON.stringify(snap)) return;
    h.stack = h.stack.slice(0, h.index + 1).concat(snap).slice(-100);
    h.index = h.stack.length - 1;
    setHistoryTick((t) => t + 1);
  }, [nodes, edges]);

  const restore = useCallback((snap: Snapshot) => {
    setNodes(snap.nodes.map((n) => ({ ...n, data: { ...n.data } })));
    setEdges(snap.edges.map((e) => ({ ...e, data: { ...e.data } })));
  }, [setNodes, setEdges]);

  const undo = useCallback(() => {
    const h = history.current;
    if (h.index === 0) return;
    h.index -= 1;
    restore(h.stack[h.index]);
    setHistoryTick((t) => t + 1);
  }, [restore]);

  const redo = useCallback(() => {
    const h = history.current;
    if (h.index >= h.stack.length - 1) return;
    h.index += 1;
    restore(h.stack[h.index]);
    setHistoryTick((t) => t + 1);
  }, [restore]);

  // ------------------------------------------------------------------ change notification
  const lastDoc = useRef<string>("");
  const lastKey = useRef<string>(semanticKey(initial));
  useEffect(() => {
    const timer = window.setTimeout(() => {
      const doc = toFcj(nodesRef.current, edgesRef.current, taskId, title);
      const comparable = JSON.stringify({ nodes: doc.nodes, edges: doc.edges });
      if (comparable === lastDoc.current) return;
      const first = lastDoc.current === "";
      lastDoc.current = comparable;
      const key = semanticKey(doc);
      const semantic = key !== lastKey.current;
      lastKey.current = key;
      if (!first) onChange?.(doc, semantic);
    }, 250);
    return () => window.clearTimeout(timer);
  }, [nodes, edges, taskId, title, onChange]);

  // ------------------------------------------------------------------ statuses from the validator
  useEffect(() => {
    const hl = new Set(highlight ?? []);
    setNodes((ns) => ns.map((n) => {
      const st = nodeStatus?.[n.id];
      const next = { ...n.data, status: st?.status, messages: st?.messages, highlight: hl.has(n.id) };
      if (n.data.status === next.status && n.data.highlight === next.highlight && n.data.messages === next.messages) return n;
      return { ...n, data: next };
    }));
  }, [nodeStatus, highlight, setNodes]);

  useEffect(() => {
    const bad = new Set(edgeErrors ?? []);
    setEdges((es) => es.map((e) => {
      const status = bad.has(e.id) ? ("error" as const) : undefined;
      return e.data?.status === status ? e : { ...e, data: { ...e.data, status } };
    }));
  }, [edgeErrors, setEdges]);

  // ------------------------------------------------------------------ RF handlers
  const onNodesChange = useCallback((changes: NodeChange<BlockNodeT>[]) => {
    if (readOnly) {
      onNodesChangeBase(changes.filter((c) => c.type === "select" || c.type === "dimensions"));
      return;
    }
    onNodesChangeBase(changes);
    if (changes.some((c) => c.type === "remove" || (c.type === "position" && c.dragging === false)
      || (c.type === "dimensions" && c.resizing === false))) markCommit();
  }, [onNodesChangeBase, markCommit, readOnly]);

  const onEdgesChange = useCallback((changes: EdgeChange<FlowEdgeT>[]) => {
    if (readOnly) {
      onEdgesChangeBase(changes.filter((c) => c.type === "select"));
      return;
    }
    onEdgesChangeBase(changes);
    if (changes.some((c) => c.type === "remove")) markCommit();
  }, [onEdgesChangeBase, markCommit, readOnly]);

  const onConnect = useCallback((conn: Connection) => {
    if (readOnly) return;
    const problem = connectionProblem(nodesRef.current, edgesRef.current, conn.source, conn.target, conn.sourceHandle);
    if (problem) {
      notify?.(problem, "err");
      return;
    }
    const src = nodesRef.current.find((n) => n.id === conn.source)!;
    const kind = src.type as NodeKind;
    const branch = branchForNewEdge(edgesRef.current, kind, conn.source, conn.sourceHandle);
    const label = branch === "true" || branch === "false" ? BRANCH_TEXT[branch] : "";
    const edge = makeEdge(conn.source, conn.target, conn.sourceHandle, branch, label);
    if (kind === "switch") edge.data = { ...edge.data, editing: true };
    setEdges((es) => es.concat(edge));
    markCommit();
  }, [notify, setEdges, markCommit, readOnly]);

  // ------------------------------------------------------------------ editor actions (nodes/edges call these)
  const actions: EditorActions = useMemo(() => ({
    readOnly,
    sourceKind: (id: string) => nodesRef.current.find((n) => n.id === id)?.type,
    commitLabel: (id: string, label: string) => {
      setNodes((ns) => ns.map((n) => (n.id === id ? { ...n, data: { ...n.data, label } } : n)));
      markCommit();
    },
    setEdgeLabel: (id: string, label: string) => {
      setEdges((es) => es.map((e) => {
        if (e.id !== id) return e;
        const kind = nodesRef.current.find((n) => n.id === e.source)?.type as NodeKind | undefined;
        const branch = branchFromLabel(kind, label, e.data?.branch);
        return { ...e, data: { ...e.data, label, branch, editing: false } };
      }));
      markCommit();
    },
    toggleBranch: (id: string) => {
      setEdges((es) => {
        const edge = es.find((e) => e.id === id);
        if (!edge) return es;
        return es.map((e) => {
          if (e.source !== edge.source) return e;
          const b = e.data?.branch;
          if (e.id !== id && b !== "true" && b !== "false") return e;
          const next = b === "true" ? "false" : "true";
          return { ...e, data: { ...e.data, branch: next, label: BRANCH_TEXT[next] } };
        });
      });
      markCommit();
    },
  }), [readOnly, setNodes, setEdges, markCommit]);

  // ------------------------------------------------------------------ clipboard
  const clipboard = useRef<Snapshot | null>(null);
  const pasteCount = useRef(0);

  const copy = useCallback(() => {
    const sel = nodesRef.current.filter((n) => n.selected);
    if (!sel.length) return false;
    const ids = new Set(sel.map((n) => n.id));
    const snap = cleanSnapshot(sel, edgesRef.current.filter((e) => ids.has(e.source) && ids.has(e.target)));
    clipboard.current = snap;
    pasteCount.current = 0;
    try {
      localStorage.setItem(CLIPBOARD_KEY, JSON.stringify(snap));
    } catch { /* storage may be unavailable */ }
    notify?.(`Скопировано блоков: ${sel.length}`);
    return true;
  }, [notify]);

  const paste = useCallback(() => {
    if (readOnly) return;
    let snap = clipboard.current;
    if (!snap) {
      try {
        const raw = localStorage.getItem(CLIPBOARD_KEY);
        snap = raw ? (JSON.parse(raw) as Snapshot) : null;
      } catch {
        snap = null;
      }
    }
    if (!snap?.nodes.length) return;
    pasteCount.current += 1;
    const shift = GRID * 2 * pasteCount.current;
    const idMap = new Map<string, string>();
    const newNodes = snap.nodes.map((n) => {
      const id = newId("n");
      idMap.set(n.id, id);
      return { ...n, id, selected: true, position: { x: n.position.x + shift, y: n.position.y + shift }, data: { ...n.data } };
    });
    const newEdges = snap.edges.map((e) => ({
      ...e, id: newId("e"), source: idMap.get(e.source)!, target: idMap.get(e.target)!, data: { ...e.data },
    }));
    setNodes((ns) => ns.map((n): BlockNodeT => ({ ...n, selected: false })).concat(newNodes));
    setEdges((es) => es.map((e): FlowEdgeT => ({ ...e, selected: false })).concat(newEdges));
    markCommit();
  }, [readOnly, setNodes, setEdges, markCommit]);

  const removeSelected = useCallback(() => {
    if (readOnly) return;
    const ns = nodesRef.current.filter((n) => n.selected);
    const es = edgesRef.current.filter((e) => e.selected);
    if (ns.length || es.length) rf.deleteElements({ nodes: ns, edges: es });
  }, [rf, readOnly]);

  // ------------------------------------------------------------------ adding blocks
  const addAt = useCallback((kind: NodeKind, x: number, y: number) => {
    const meta = KINDS[kind];
    const node = { ...makeNode(kind, x - meta.w / 2, y - meta.h / 2), selected: true };
    setNodes((ns) => ns.map((n) => ({ ...n, selected: false })).concat(node));
    markCommit();
  }, [setNodes, markCommit]);

  const addNode = useCallback((kind: NodeKind) => {
    if (readOnly) return;
    const rect = wrapper.current?.getBoundingClientRect();
    const p = rf.screenToFlowPosition({
      x: (rect?.left ?? 0) + (rect?.width ?? 600) / 2,
      y: (rect?.top ?? 0) + (rect?.height ?? 400) / 2,
    });
    const jitter = (nodesRef.current.length % 5) * GRID;
    addAt(kind, p.x + jitter, p.y + jitter);
  }, [rf, addAt, readOnly]);

  const onDragOver = useCallback((e: DragEvent) => {
    e.preventDefault();
    e.dataTransfer.dropEffect = "move";
  }, []);

  const onDrop = useCallback((e: DragEvent) => {
    e.preventDefault();
    const kind = e.dataTransfer.getData("application/x-flow-block") as NodeKind;
    if (!kind || !(kind in KINDS) || readOnly) return;
    const p = rf.screenToFlowPosition({ x: e.clientX, y: e.clientY });
    addAt(kind, p.x, p.y);
  }, [rf, addAt, readOnly]);

  // ------------------------------------------------------------------ import / export / clear
  const fileInput = useRef<HTMLInputElement>(null);
  const setDocument = useCallback((doc: FcjDocument) => {
    const next = fromFcj(doc);
    setNodes(next.nodes);
    setEdges(next.edges);
    markCommit();
    window.setTimeout(() => rf.fitView({ padding: 0.2, maxZoom: 1, duration: 300 }), 50);
  }, [setNodes, setEdges, markCommit, rf]);

  const exportJson = () => {
    const doc = toFcj(nodesRef.current, edgesRef.current, taskId, title);
    const blob = new Blob([JSON.stringify(doc, null, 2)], { type: "application/json" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `schema${taskId ? `-task-${taskId}` : ""}.json`;
    a.click();
    URL.revokeObjectURL(a.href);
  };

  const importJson = async (file: File) => {
    try {
      const raw = JSON.parse(await file.text());
      setDocument(normalizeImported(raw));
      notify?.("Схема загружена", "ok");
    } catch (e) {
      notify?.(`Не удалось прочитать файл: ${e instanceof Error ? e.message : e}`, "err");
    }
  };

  const clearAll = () => {
    if (!window.confirm("Очистить рабочую область? Действие можно отменить (Ctrl+Z).")) return;
    setDocument(emptyDocument(taskId));
  };

  // ------------------------------------------------------------------ keyboard
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (isTyping(e.target)) return;
      const active = document.activeElement;
      if (active && active !== document.body && !wrapper.current?.contains(active)) return;
      const mod = e.ctrlKey || e.metaKey;
      const key = e.key.toLowerCase();
      if (mod && (key === "z" || key === "я") && !e.shiftKey) { e.preventDefault(); undo(); }
      else if (mod && ((key === "z" || key === "я") && e.shiftKey || key === "y" || key === "н")) { e.preventDefault(); redo(); }
      else if (mod && (key === "c" || key === "с")) { if (copy()) e.preventDefault(); }
      else if (mod && (key === "v" || key === "м")) { e.preventDefault(); paste(); }
      else if (mod && (key === "d" || key === "в")) { e.preventDefault(); if (copy()) paste(); }
      else if (mod && (key === "a" || key === "ф")) {
        e.preventDefault();
        setNodes((ns) => ns.map((n) => ({ ...n, selected: true })));
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [undo, redo, copy, paste, setNodes]);

  useImperativeHandle(ref, () => ({
    getDocument: () => toFcj(nodesRef.current, edgesRef.current, taskId, title),
    setDocument,
    addNode,
    focusNode: (id: string) => {
      const n = rf.getNode(id);
      if (!n) return;
      const w = n.width ?? n.measured?.width ?? 150;
      const h = n.height ?? n.measured?.height ?? 60;
      rf.setCenter(n.position.x + w / 2, n.position.y + h / 2, { zoom: Math.max(rf.getZoom(), 1), duration: 400 });
      setNodes((ns) => ns.map((x) => ({ ...x, selected: x.id === id })));
    },
  }), [rf, setDocument, addNode, setNodes, taskId, title]);

  const canUndo = history.current.index > 0;
  const canRedo = history.current.index < history.current.stack.length - 1;
  void historyTick;
  const hasSelection = nodes.some((n) => n.selected) || edges.some((e) => e.selected);
  const selectedNodes = nodes.filter((n) => n.selected);
  const editSelected = () => {
    const id = selectedNodes[0]?.id;
    if (!id) return;
    setNodes((ns) => ns.map((n) => (n.id === id ? { ...n, data: { ...n.data, editRequest: Date.now() } } : n)));
  };

  return (
    <EditorContext.Provider value={actions}>
      <div className="canvas-area" style={hidden ? { display: "none" } : undefined}>
        <div className="canvas-toolbar">
          {!readOnly && (
            <>
              <button className="btn icon sm ghost" title="Отменить (Ctrl+Z)" disabled={!canUndo} onClick={undo}><Undo2 size={16} /></button>
              <button className="btn icon sm ghost" title="Повторить (Ctrl+Shift+Z)" disabled={!canRedo} onClick={redo}><Redo2 size={16} /></button>
              <span className="sep" />
              <button className="btn icon sm ghost" title="Копировать (Ctrl+C)" disabled={!nodes.some((n) => n.selected)} onClick={copy}><Copy size={16} /></button>
              <button className="btn icon sm ghost" title="Вставить (Ctrl+V)" onClick={paste}><ClipboardPaste size={16} /></button>
              <button className="btn icon sm ghost" title="Дублировать (Ctrl+D)" disabled={!nodes.some((n) => n.selected)}
                onClick={() => copy() && paste()}><CopyPlus size={16} /></button>
              <button className="btn icon sm ghost danger" title="Удалить выделенное (Delete)" disabled={!hasSelection} onClick={removeSelected}><Trash2 size={16} /></button>
              <button className="btn icon sm ghost" title="Изменить текст блока (или двойной щелчок по блоку)" disabled={selectedNodes.length !== 1}
                onClick={editSelected}><Pencil size={16} /></button>
              <span className="sep" />
            </>
          )}
          <button className="btn icon sm ghost" title="Показать всю схему" onClick={() => rf.fitView({ padding: 0.2, maxZoom: 1.2, duration: 300 })}><Maximize size={16} /></button>
          <button className="btn icon sm ghost" title="Сохранить схему в файл (JSON)" onClick={exportJson}><Download size={16} /></button>
          {!readOnly && (
            <>
              <button className="btn icon sm ghost" title="Загрузить схему из файла (JSON)" onClick={() => fileInput.current?.click()}><Upload size={16} /></button>
              <button className="btn icon sm ghost" title="Очистить" onClick={clearAll}><Eraser size={16} /></button>
              <input ref={fileInput} type="file" accept=".json,application/json" hidden
                onChange={(e) => { const f = e.target.files?.[0]; if (f) importJson(f); e.target.value = ""; }} />
            </>
          )}
          <span className="spacer" />
          {toolbarExtra}
        </div>
        <div className="canvas" ref={wrapper} onDragOver={onDragOver} onDrop={onDrop}>
          {nodes.length <= 2 && edges.length === 0 && !readOnly && (
            <div className="canvas-hint">
              Перетащите блоки из панели слева или щёлкните по ним.<br />
              Соединяйте блоки, протягивая связь от точки выхода к верхней точке следующего блока.
              Двойной щелчок по блоку — изменить текст.
            </div>
          )}
          <ReactFlow<BlockNodeT, FlowEdgeT>
            nodes={nodes}
            edges={edges}
            onNodesChange={onNodesChange}
            onEdgesChange={onEdgesChange}
            onConnect={onConnect}
            nodeTypes={nodeTypes}
            edgeTypes={edgeTypes}
            connectionLineType={ConnectionLineType.SmoothStep}
            snapToGrid
            snapGrid={[GRID / 2, GRID / 2]}
            deleteKeyCode={readOnly ? null : ["Delete", "Backspace"]}
            multiSelectionKeyCode={["Shift", "Meta", "Control"]}
            nodesConnectable={!readOnly}
            nodesDraggable={!readOnly}
            elementsSelectable
            fitView
            fitViewOptions={{ padding: 0.2, maxZoom: 1 }}
            minZoom={0.2}
            maxZoom={3}
            proOptions={{ hideAttribution: true }}
          >
            <Background id="minor" variant={BackgroundVariant.Lines} gap={GRID} color="var(--grid)" />
            <Background id="major" variant={BackgroundVariant.Lines} gap={GRID * 5} color="var(--grid-strong)" />
            <Controls showInteractive={false} />
            <MiniMap pannable zoomable nodeStrokeWidth={2} style={{ width: 150, height: 100 }} />
          </ReactFlow>
          {overlay}
        </div>
      </div>
    </EditorContext.Provider>
  );
});

export const FlowEditor = forwardRef<FlowEditorHandle, Props>(function FlowEditor(props, ref) {
  return (
    <ReactFlowProvider>
      <Inner {...props} ref={ref} />
    </ReactFlowProvider>
  );
});

/** Accepts FCJ v1 and the simple {nodes, edges} format from the requirements (types like "io"). */
export function normalizeImported(raw: unknown): FcjDocument {
  const data = (raw ?? {}) as { nodes?: Record<string, unknown>[]; edges?: Record<string, unknown>[]; meta?: FcjDocument["meta"] };
  const aliases: Record<string, NodeKind> = {
    terminal: "start", begin: "start", stop: "end", finish: "end", action: "process", operation: "process", rect: "process",
    condition: "decision", if: "decision", rhombus: "decision", case: "switch", for: "loop", cycle: "loop",
  };
  const nodes = (data.nodes ?? []).map((n, i) => {
    let type = String(n.type ?? "process").toLowerCase();
    const label = String(n.label ?? "");
    if (type === "io") type = /^\s*(вывод|print|output)/i.test(label) ? "output" : "input";
    type = aliases[type] ?? type;
    if (!(type in KINDS)) type = "process";
    return {
      id: String(n.id ?? `n${i + 1}`), type: type as NodeKind, label,
      x: Number(n.x ?? 100), y: Number(n.y ?? 60 + i * 100),
      w: (n.w as number | undefined) ?? null, h: (n.h as number | undefined) ?? null,
    };
  });
  const kinds = new Map(nodes.map((n) => [n.id, n.type]));
  const edges = (data.edges ?? []).map((e, i) => {
    const source = String(e.source);
    const label = String(e.label ?? "");
    let branch = (e.branch as FcjDocument["edges"][number]["branch"]) ?? null;
    if (!branch) branch = branchFromLabel(kinds.get(source), label, null);
    if (!branch && kinds.get(source) === "loop") branch = /выход|exit/i.test(label) ? "exit" : "body";
    return { id: String(e.id ?? `e${i + 1}`), source, target: String(e.target), sourceHandle: (e.sourceHandle as string) ?? null, branch, label };
  });
  return { format: "fcj", version: 1, meta: data.meta ?? {}, nodes, edges };
}
