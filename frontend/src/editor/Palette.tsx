import type { NodeKind } from "../types";
import { KINDS, PALETTE_ORDER } from "./kinds";
import { ShapeIcon } from "./shapes";

export function Palette({ onAdd, disabled, compact }: { onAdd: (kind: NodeKind) => void; disabled?: boolean; compact?: boolean }) {
  return (
    <div className="col" style={{ gap: 10 }}>
      <div className="palette">
        {PALETTE_ORDER.map((kind) => (
          <div
            key={kind}
            className="palette-item"
            draggable={!disabled}
            title={`${KINDS[kind].title}. Перетащите на холст или щёлкните. Пример: ${KINDS[kind].hint}`}
            onDragStart={(e) => {
              e.dataTransfer.setData("application/x-flow-block", kind);
              e.dataTransfer.effectAllowed = "move";
            }}
            onClick={() => !disabled && onAdd(kind)}
          >
            <ShapeIcon kind={kind} />
            <span>{KINDS[kind].short}</span>
          </div>
        ))}
      </div>
      {!compact && <div className="faint" style={{ lineHeight: 1.5 }}>
        Связи входят в блок сверху. Щелчок по подписи ветви ромба меняет «Да» и «Нет» местами.<br />
        Соедините начало цикла, его тело и конец обычными стрелками. Последняя стрелка ведёт от конца цикла
        дальше по схеме. Начало и конец должны иметь одинаковое название и хотя бы одно условие выхода.<br />
        <b>Клавиши:</b> Ctrl+C/V/D — копировать/вставить/дублировать, Delete — удалить, Ctrl+Z / Ctrl+Shift+Z — отмена/повтор,
        Shift — выделение рамкой нескольких блоков, колесо — масштаб.
      </div>}
    </div>
  );
}
