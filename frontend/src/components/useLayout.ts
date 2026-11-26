import { useEffect, useState } from "react";

/** wide ≥ 1280px: three columns · medium 700–1279px (tablets): drawers over the canvas · narrow < 700px: phone tabs */
export type LayoutMode = "wide" | "medium" | "narrow";

function current(): LayoutMode {
  const w = typeof window === "undefined" ? 1440 : window.innerWidth;
  return w >= 1280 ? "wide" : w >= 700 ? "medium" : "narrow";
}

export function useLayoutMode(): LayoutMode {
  const [mode, setMode] = useState<LayoutMode>(current);
  useEffect(() => {
    const onResize = () => setMode(current());
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);
  return mode;
}
