import type { NodeKind } from "../types";

/** SVG outline of a block following GOST 19.701-90 shapes. */
export function Shape({ kind, w, h }: { kind: NodeKind; w: number; h: number }) {
  const body = (() => {
    switch (kind) {
      case "start":
      case "end":
        return <rect className="outline" x={0} y={0} width={w} height={h} rx={Math.min(h / 2, 30)} />;
      case "process":
        return <rect className="outline" x={0} y={0} width={w} height={h} rx={2} />;
      case "input":
      case "output": {
        const s = Math.min(22, w * 0.14);
        return <polygon className="outline" points={`${s},0 ${w},0 ${w - s},${h} 0,${h}`} />;
      }
      case "decision":
        return <polygon className="outline" points={`${w / 2},0 ${w},${h / 2} ${w / 2},${h} 0,${h / 2}`} />;
      case "switch": {
        const i = 7;
        return (
          <>
            <polygon className="outline" points={`${w / 2},0 ${w},${h / 2} ${w / 2},${h} 0,${h / 2}`} />
            <polygon className="outline" style={{ fill: "none" }}
              points={`${w / 2},${i} ${w - i * 1.6},${h / 2} ${w / 2},${h - i} ${i * 1.6},${h / 2}`} />
          </>
        );
      }
      case "loop": {
        const s = Math.min(24, w * 0.14);
        return <polygon className="outline" points={`${s},0 ${w - s},0 ${w},${h / 2} ${w - s},${h} ${s},${h} 0,${h / 2}`} />;
      }
      case "loop_start":
      case "loop_end": {
        const s = Math.min(20, w * 0.16, h * 0.42);
        const shoulder = Math.min(18, h * 0.4);
        return <polygon className="outline" transform={kind === "loop_end" ? `translate(0 ${h}) scale(1 -1)` : undefined}
          points={`${s},0 ${w - s},0 ${w},${shoulder} ${w},${h} 0,${h} 0,${shoulder}`} />;
      }
      default:
        return <rect className="outline" x={0} y={0} width={w} height={h} />;
    }
  })();
  return (
    <svg className="shape" viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none">
      {body}
    </svg>
  );
}

/** Small icon for the palette. */
export function ShapeIcon({ kind }: { kind: NodeKind }) {
  const w = 56;
  const h = kind === "decision" || kind === "switch" ? 30 : 24;
  return (
    <div className={`block kind-${kind}`} style={{ width: w, height: h }}>
      <Shape kind={kind} w={w} h={h} />
    </div>
  );
}
