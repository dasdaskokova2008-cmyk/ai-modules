import { memo, useEffect, useRef, useState } from "react";
import { Handle, NodeResizer, Position, type NodeProps } from "@xyflow/react";
import type { NodeKind } from "../types";
import { useEditor } from "./context";
import { KINDS } from "./kinds";
import type { BlockNode as BlockNodeType } from "./model";
import { Shape } from "./shapes";

function BlockNodeView({ id, type, data, selected, width, height }: NodeProps<BlockNodeType>) {
  const kind = type as NodeKind;
  const meta = KINDS[kind];
  const { commitLabel, readOnly } = useEditor();
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(data.label);
  const ref = useRef<HTMLTextAreaElement>(null);
  const loopLabels = kind === "loop_start" ? ["Название цикла", "Условие выхода"]
    : kind === "loop_end" ? ["Постусловие выхода", "Название цикла"] : null;
  const w = width ?? meta.w;
  const h = height ?? meta.h;

  useEffect(() => {
    if (editing) {
      setDraft(data.label);
      requestAnimationFrame(() => {
        ref.current?.focus();
        ref.current?.select();
      });
    }
  }, [editing]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (data.editRequest && !readOnly) setEditing(true);
  }, [data.editRequest, readOnly]);

  const finish = (save: boolean) => {
    setEditing(false);
    if (save && draft !== data.label) commitLabel(id, draft);
  };

  const classes = ["block", `kind-${kind}`];
  if (selected) classes.push("selected");
  if (data.status) classes.push(`status-${data.status}`);
  if (data.highlight) classes.push("highlight");
  const tooltip = data.messages?.length ? data.messages.join("\n") : `${meta.title}. Двойной щелчок — изменить текст`;

  return (
    <div className={classes.join(" ")} title={tooltip} onDoubleClick={() => !readOnly && setEditing(true)}>
      {!readOnly && (
        <NodeResizer isVisible={selected && !editing} minWidth={80} minHeight={36}
          lineStyle={{ borderWidth: 1 }} handleStyle={{ width: 8, height: 8 }} />
      )}
      <Shape kind={kind} w={w} h={h} />
      {meta.hasTarget && <Handle type="target" position={Position.Top} id="in" />}
      {meta.sources.map((s) => (
        <Handle key={s.id} type="source" position={s.position} id={s.id} title={s.label ?? "Перетащите, чтобы соединить"} />
      ))}
      {editing && loopLabels ? (
        <div className="loop-edit nodrag nopan" onBlur={(e) => {
          if (!e.currentTarget.contains(e.relatedTarget)) finish(true);
        }} onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === "Escape") {
            e.preventDefault();
            finish(e.key === "Enter");
          }
          e.stopPropagation();
        }}>
          {loopLabels.map((label, index) => (
            <input key={label} autoFocus={index === 0} aria-label={label} placeholder={label}
              value={draft.split(/\r?\n/)[index] ?? ""}
              onChange={(e) => {
                const lines = [draft.split(/\r?\n/)[0] ?? "", draft.split(/\r?\n/)[1] ?? ""];
                lines[index] = e.target.value;
                setDraft(lines.join("\n"));
              }} />
          ))}
        </div>
      ) : editing ? (
        <textarea
          ref={ref}
          className="edit nodrag nopan nowheel"
          value={draft}
          placeholder={meta.hint}
          onChange={(e) => setDraft(e.target.value)}
          onBlur={() => finish(true)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              finish(true);
            } else if (e.key === "Escape") {
              e.preventDefault();
              finish(false);
            }
            e.stopPropagation();
          }}
        />
      ) : loopLabels ? (
        <div className="text loop-text">
          {loopLabels.map((label, index) => <div key={label}>{data.label.split(/\r?\n/)[index] ?? ""}</div>)}
        </div>
      ) : (
        <div className={`text ${data.label.trim() ? "" : "placeholder"}`}>{data.label.trim() ? data.label : meta.hint}</div>
      )}
      {data.status && data.messages?.length ? (
        <span className={`err-badge ${data.status}`}>{data.messages.length}</span>
      ) : null}
    </div>
  );
}

export const BlockNode = memo(BlockNodeView);
