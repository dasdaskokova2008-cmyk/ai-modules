import { Position } from "@xyflow/react";
import type { Branch, NodeKind } from "../types";

export interface SourceHandle {
  id: string;
  position: Position;
  label?: string;
}

export interface KindMeta {
  title: string;
  short: string;
  w: number;
  h: number;
  label: string;
  hint: string;
  sources: SourceHandle[];
  maxOut: number; // Infinity for switch
  hasTarget: boolean;
}

export const GRID = 20;
export const DEFAULT_BLOCK_WIDTH = 180;

export const KINDS: Record<NodeKind, KindMeta> = {
  start: {
    title: "Начало", short: "Начало", w: DEFAULT_BLOCK_WIDTH, h: 50, label: "Начало", hint: "Начало",
    sources: [{ id: "out", position: Position.Bottom }], maxOut: 1, hasTarget: false,
  },
  end: {
    title: "Конец", short: "Конец", w: DEFAULT_BLOCK_WIDTH, h: 50, label: "Конец", hint: "Конец",
    sources: [], maxOut: 0, hasTarget: true,
  },
  process: {
    title: "Действие (присваивание)", short: "Действие", w: DEFAULT_BLOCK_WIDTH, h: 60, label: "", hint: "s := s + i",
    sources: [{ id: "out", position: Position.Bottom }], maxOut: 1, hasTarget: true,
  },
  input: {
    title: "Ввод данных", short: "Ввод", w: DEFAULT_BLOCK_WIDTH, h: 60, label: "ввод ", hint: "ввод a, b",
    sources: [{ id: "out", position: Position.Bottom }], maxOut: 1, hasTarget: true,
  },
  output: {
    title: "Вывод данных", short: "Вывод", w: DEFAULT_BLOCK_WIDTH, h: 60, label: "вывод ", hint: "вывод s",
    sources: [{ id: "out", position: Position.Bottom }], maxOut: 1, hasTarget: true,
  },
  decision: {
    title: "Условие (ветвление)", short: "Условие", w: DEFAULT_BLOCK_WIDTH, h: 90, label: "", hint: "a > b",
    sources: [
      { id: "left", position: Position.Left },
      { id: "right", position: Position.Right },
      { id: "bottom", position: Position.Bottom },
    ],
    maxOut: 2, hasTarget: true,
  },
  switch: {
    title: "Множественный выбор", short: "Выбор", w: DEFAULT_BLOCK_WIDTH, h: 90, label: "", hint: "day",
    sources: [
      { id: "left", position: Position.Left },
      { id: "bottom", position: Position.Bottom },
      { id: "right", position: Position.Right },
    ],
    maxOut: Infinity, hasTarget: true,
  },
  loop: {
    title: "Цикл «для» (счётчик)", short: "Цикл для", w: DEFAULT_BLOCK_WIDTH, h: 70, label: "для i от 1 до n", hint: "для i от 1 до n",
    sources: [
      { id: "body", position: Position.Bottom, label: "тело" },
      { id: "exit", position: Position.Right, label: "выход" },
    ],
    maxOut: 2, hasTarget: true,
  },
  loop_start: {
    title: "Начало цикла", short: "Начало цикла", w: DEFAULT_BLOCK_WIDTH, h: 70,
    label: "Цикл 1\n", hint: "Название цикла\nУсловие выхода",
    sources: [{ id: "out", position: Position.Bottom }], maxOut: 1, hasTarget: true,
  },
  loop_end: {
    title: "Конец цикла", short: "Конец цикла", w: DEFAULT_BLOCK_WIDTH, h: 70,
    label: "\nЦикл 1", hint: "Постусловие выхода\nНазвание цикла",
    sources: [{ id: "out", position: Position.Bottom }], maxOut: 1, hasTarget: true,
  },
};

export const PALETTE_ORDER: NodeKind[] = ["start", "end", "process", "input", "output", "decision", "switch", "loop_start", "loop_end"];

export const BRANCH_TEXT: Record<Branch, string> = {
  true: "Да", false: "Нет", body: "тело", exit: "выход", default: "иначе", case: "",
};

const TRUE_WORDS = ["да", "yes", "true", "истина", "+", "1"];
const FALSE_WORDS = ["нет", "no", "false", "ложь", "-", "0"];
const DEFAULT_WORDS = ["иначе", "default", "else", "другое"];

export function branchFromLabel(kind: NodeKind | undefined, label: string, current?: Branch | null): Branch | null {
  const w = label.trim().replace(/[.!?:]+$/, "").toLowerCase();
  if (kind === "decision") {
    if (TRUE_WORDS.includes(w)) return "true";
    if (FALSE_WORDS.includes(w)) return "false";
    return current ?? null;
  }
  if (kind === "switch") return DEFAULT_WORDS.includes(w) ? "default" : "case";
  return current ?? null;
}
