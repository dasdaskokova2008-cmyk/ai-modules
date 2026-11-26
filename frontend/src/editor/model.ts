import { MarkerType, type Edge, type Node } from "@xyflow/react";
import type { Branch, FcjDocument, NodeKind } from "../types";
import { BRANCH_TEXT, DEFAULT_BLOCK_WIDTH, GRID, KINDS } from "./kinds";

export interface BlockData extends Record<string, unknown> {
  label: string;
  status?: "error" | "warning";
  messages?: string[];
  highlight?: boolean;
  editRequest?: number; // set by the toolbar "edit text" button (touch screens have no reliable double-click)
}

export interface FlowEdgeData extends Record<string, unknown> {
  branch?: Branch | null;
  label?: string;
  status?: "error";
  editing?: boolean;
}

export type BlockNode = Node<BlockData, NodeKind>;
export type FlowEdge = Edge<FlowEdgeData, "flow">;

let counter = 0;
export const newId = (prefix: string) =>
  `${prefix}${Date.now().toString(36).slice(-4)}${(counter++).toString(36)}${Math.random().toString(36).slice(2, 4)}`;

export const snap = (v: number) => Math.round(v / GRID) * GRID;

export function makeNode(kind: NodeKind, x: number, y: number, label?: string): BlockNode {
  const meta = KINDS[kind];
  return {
    id: newId("n"),
    type: kind,
    position: { x: snap(x), y: snap(y) },
    width: meta.w,
    height: meta.h,
    data: { label: label ?? meta.label },
  };
}

export function makeEdge(source: string, target: string, sourceHandle: string | null | undefined, branch: Branch | null, label = ""): FlowEdge {
  return {
    id: newId("e"),
    type: "flow",
    source,
    target,
    sourceHandle: sourceHandle ?? "out",
    targetHandle: "in",
    markerEnd: { type: MarkerType.ArrowClosed, width: 16, height: 16 },
    data: { branch, label },
  };
}

export function toFcj(nodes: BlockNode[], edges: FlowEdge[], taskId?: number | null, title?: string | null): FcjDocument {
  return {
    format: "fcj",
    version: 1,
    meta: { task_id: taskId ?? null, title: title ?? null, updated_at: new Date().toISOString(), editor: "ai-modules" },
    nodes: nodes.map((n) => ({
      id: n.id,
      type: n.type as NodeKind,
      label: n.data.label ?? "",
      x: Math.round(n.position.x),
      y: Math.round(n.position.y),
      w: Math.round(n.width ?? n.measured?.width ?? KINDS[n.type as NodeKind].w),
      h: Math.round(n.height ?? n.measured?.height ?? KINDS[n.type as NodeKind].h),
    })),
    edges: edges.map((e) => ({
      id: e.id,
      source: e.source,
      target: e.target,
      sourceHandle: e.sourceHandle ?? null,
      branch: e.data?.branch ?? null,
      label: e.data?.label || (e.data?.branch ? BRANCH_TEXT[e.data.branch] : ""),
    })),
  };
}

export function fromFcj(doc: FcjDocument): { nodes: BlockNode[]; edges: FlowEdge[] } {
  const kinds = new Map<string, NodeKind>();
  const nodes: BlockNode[] = (doc.nodes ?? []).map((n) => {
    const kind = (n.type in KINDS ? n.type : "process") as NodeKind;
    kinds.set(n.id, kind);
    return {
      id: n.id,
      type: kind,
      position: { x: n.x ?? 0, y: n.y ?? 0 },
      width: n.w ?? KINDS[kind].w,
      height: n.h ?? KINDS[kind].h,
      data: { label: n.label ?? "" },
    };
  });
  const edges: FlowEdge[] = (doc.edges ?? []).map((e) => {
    const kind = kinds.get(e.source);
    let handle = e.sourceHandle ?? null;
    const sources = kind ? KINDS[kind].sources.map((s) => s.id) : [];
    if (!handle || !sources.includes(handle)) {
      handle = kind === "loop" ? (e.branch === "exit" ? "exit" : "body")
        : kind === "decision" ? (e.branch === "false" ? "right" : "left")
        : sources[0] ?? "out";
    }
    const edge = makeEdge(e.source, e.target, handle, e.branch ?? null, e.label ?? "");
    return { ...edge, id: e.id };
  });
  return { nodes, edges };
}

/** Algorithm and validation inputs, excluding coordinates and height. */
export function semanticKey(doc: FcjDocument): string {
  const nodes = doc.nodes.map((n) => `${n.id}|${n.type}|${n.label}|${n.w ?? DEFAULT_BLOCK_WIDTH}`).sort();
  const edges = doc.edges.map((e) => `${e.source}>${e.target}|${e.branch ?? ""}|${e.label ?? ""}`).sort();
  return JSON.stringify([nodes, edges]);
}

export function emptyDocument(taskId?: number | null): FcjDocument {
  const start = makeNode("start", 260, 40);
  const end = makeNode("end", 260, 360);
  return toFcj([start, end], [], taskId);
}

/** Why a new connection is not allowed (null = allowed). */
export function connectionProblem(
  nodes: BlockNode[], edges: FlowEdge[], source: string, target: string, sourceHandle: string | null | undefined,
): string | null {
  if (source === target) return "Нельзя соединить блок сам с собой";
  const src = nodes.find((n) => n.id === source);
  const dst = nodes.find((n) => n.id === target);
  if (!src || !dst) return "Блок не найден";
  const sk = src.type as NodeKind;
  if (dst.type === "start") return "В блок «Начало» не могут входить связи";
  if (sk === "end") return "Из блока «Конец» не выходят связи";
  const outgoing = edges.filter((e) => e.source === source);
  if (outgoing.some((e) => e.target === target && e.sourceHandle === sourceHandle)) return "Такая связь уже есть";
  if (sk === "loop") {
    if (outgoing.some((e) => e.sourceHandle === sourceHandle)) {
      return `У цикла уже есть ветвь «${sourceHandle === "exit" ? "выход" : "тело"}»`;
    }
    return null;
  }
  const max = KINDS[sk].maxOut;
  if (outgoing.length >= max) {
    if (sk === "decision") return "У условия может быть только две ветви: «Да» и «Нет»";
    return "У этого блока может быть только один выход. Для ветвления используйте «Условие»";
  }
  return null;
}

export function branchForNewEdge(edges: FlowEdge[], kind: NodeKind, source: string, handle: string | null | undefined): Branch | null {
  if (kind === "decision") {
    // left side = «Да», right side = «Нет», bottom = whichever is still free (the user can flip it by a click)
    const used = new Set(edges.filter((e) => e.source === source).map((e) => e.data?.branch));
    const preferred: Branch = handle === "right" ? "false" : "true";
    if (!used.has(preferred)) return preferred;
    return preferred === "true" ? "false" : "true";
  }
  if (kind === "loop") return handle === "exit" ? "exit" : "body";
  if (kind === "switch") return "case";
  return null;
}
