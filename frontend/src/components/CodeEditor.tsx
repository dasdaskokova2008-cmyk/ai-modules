import { useMemo } from "react";
import CodeMirror from "@uiw/react-codemirror";
import { python } from "@codemirror/lang-python";
import { cpp } from "@codemirror/lang-cpp";
import { java } from "@codemirror/lang-java";
import { javascript } from "@codemirror/lang-javascript";

const LANGS = { python, cpp, java, javascript } as const;

export function CodeEditor({ value, onChange, language, readOnly, minHeight = "160px", maxHeight }: {
  value: string;
  onChange?: (v: string) => void;
  language?: string | null;
  readOnly?: boolean;
  minHeight?: string;
  maxHeight?: string;
}) {
  const extensions = useMemo(() => {
    const factory = LANGS[(language ?? "") as keyof typeof LANGS];
    return factory ? [factory()] : [];
  }, [language]);
  const dark = typeof window !== "undefined" && window.matchMedia?.("(prefers-color-scheme: dark)").matches;
  return (
    <div style={{ border: "1px solid var(--border-strong)", borderRadius: 6, overflow: "hidden" }}>
      <CodeMirror
        value={value}
        onChange={onChange}
        readOnly={readOnly}
        editable={!readOnly}
        extensions={extensions}
        theme={dark ? "dark" : "light"}
        minHeight={minHeight}
        maxHeight={maxHeight}
        basicSetup={{ foldGutter: false, highlightActiveLine: !readOnly, autocompletion: false }}
      />
    </div>
  );
}
