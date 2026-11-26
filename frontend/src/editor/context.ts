import { createContext, useContext } from "react";

/** Actions the custom node/edge components need from the editor (history-aware mutations). */
export interface EditorActions {
  commitLabel: (nodeId: string, label: string) => void;
  setEdgeLabel: (edgeId: string, label: string) => void;
  toggleBranch: (edgeId: string) => void;
  sourceKind: (nodeId: string) => string | undefined;
  readOnly: boolean;
}

export const EditorContext = createContext<EditorActions>({
  commitLabel: () => undefined,
  setEdgeLabel: () => undefined,
  toggleBranch: () => undefined,
  sourceKind: () => undefined,
  readOnly: false,
});

export const useEditor = () => useContext(EditorContext);
