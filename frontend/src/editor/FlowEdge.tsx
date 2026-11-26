import { memo, useEffect, useState } from "react";
import { BaseEdge, EdgeLabelRenderer, getSmoothStepPath, type EdgeProps } from "@xyflow/react";
import { useEditor } from "./context";
import { BRANCH_TEXT } from "./kinds";
import type { FlowEdge as FlowEdgeType } from "./model";

function FlowEdgeView(props: EdgeProps<FlowEdgeType>) {
  const { id, source, sourceX, sourceY, targetX, targetY, sourcePosition, targetPosition, markerEnd, data, selected } = props;
  const { setEdgeLabel, toggleBranch, sourceKind, readOnly } = useEditor();
  const [path, labelX, labelY] = getSmoothStepPath({
    sourceX, sourceY, targetX, targetY, sourcePosition, targetPosition, borderRadius: 8, offset: 24,
  });
  const kind = sourceKind(source);
  const branch = data?.branch ?? null;
  const text = data?.label || (branch ? BRANCH_TEXT[branch] : "");
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(text);

  useEffect(() => {
    if (data?.editing && !readOnly) setEditing(true);
  }, [data?.editing, readOnly]);
  useEffect(() => setDraft(text), [text]);

  const isError = data?.status === "error";
  const stroke = isError ? "var(--danger)" : selected ? "var(--primary)" : "var(--node-stroke)";
  const showLabel = editing || text || kind === "switch" || selected;
  const finish = (save: boolean) => {
    setEditing(false);
    if (save) setEdgeLabel(id, draft.trim());
  };

  const onClick = () => {
    if (readOnly) return;
    if (kind === "decision") toggleBranch(id);
    else if (kind !== "loop") setEditing(true);
  };
  const title = kind === "decision" ? "Щелчок — поменять «Да» и «Нет»"
    : kind === "switch" ? "Щелчок — изменить значения ветви (например «1, 2» или «иначе»)"
    : kind === "loop" ? "Ветвь цикла определяется точкой выхода" : "Щелчок — подписать связь";

  return (
    <>
      <BaseEdge id={id} path={path} markerEnd={markerEnd} style={{ stroke, strokeWidth: isError || selected ? 2.2 : 1.5 }} />
      {showLabel && (
        <EdgeLabelRenderer>
          <div
            className={`edge-label nodrag nopan ${isError ? "error" : ""} ${text ? "" : "empty"}`}
            style={{ transform: `translate(-50%, -50%) translate(${labelX}px, ${labelY}px)` }}
            onClick={editing ? undefined : onClick}
            title={title}
          >
            {editing ? (
              <input
                autoFocus
                value={draft}
                placeholder={kind === "switch" ? "1, 2 или иначе" : "подпись"}
                onChange={(e) => setDraft(e.target.value)}
                onBlur={() => finish(true)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") finish(true);
                  if (e.key === "Escape") finish(false);
                  e.stopPropagation();
                }}
              />
            ) : (
              text || (kind === "switch" ? "значение?" : "…")
            )}
          </div>
        </EdgeLabelRenderer>
      )}
    </>
  );
}

export const FlowEdge = memo(FlowEdgeView);
