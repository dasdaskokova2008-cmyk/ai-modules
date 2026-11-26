"""Module «Генерация псевдокода» (pseudocode_generator)."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, ValidationError

from app.core.fcj import describe_for_prompt, normalize
from app.core.graph import networkx_idom
from app.core.pseudo import PseudocodeError, count_statements, parse_program, print_program
from app.core.structurer import StructureError, structure
from app.modules.base import Engine, EngineInfo, EngineKind, IntelligentModule, ModuleError, RunContext


class PseudocodeInput(BaseModel):
    flowchart: Dict[str, Any] = Field(description="Проверенная схема алгоритма в формате FCJ")
    task_statement: Optional[str] = Field(None, description="Условие задачи (для ИИ-движка)")


class PseudoLine(BaseModel):
    no: int = Field(description="Номер строки")
    text: str = Field(description="Текст строки")
    node_ids: List[str] = Field(default_factory=list, description="Блоки схемы, из которых получена строка")


class PseudocodeResult(BaseModel):
    engine: str = Field(description="Движок генерации")
    text: str = Field(description="Псевдокод")
    lines: List[PseudoLine] = Field(description="Строки со связью с блоками схемы")
    statements: int = Field(description="Число операторов")
    warnings: List[str] = Field(default_factory=list, description="Предупреждения (например, повтор блоков в неструктурной схеме)")
    duplicated_blocks: List[str] = Field(default_factory=list, description="Блоки, повторённые в псевдокоде")


def _doc(data: PseudocodeInput):
    try:
        return normalize(data.flowchart)[0]
    except ValidationError as exc:
        raise ModuleError(f"Схема не соответствует формату FCJ: {exc.errors()[0].get('msg')}") from None


class StructuralEngine(Engine):
    info = EngineInfo(
        id="structural", kind=EngineKind.LIBRARY, title="Структурный анализ графа (networkx)",
        description=(
            "Граф схемы анализируется библиотекой networkx: доминаторы (поиск обратных дуг → циклы), "
            "постдоминаторы (точки слияния ветвей). Затем схема рекурсивно сворачивается в структуры: следование, "
            "если/иначе, выбор, циклы «пока», «повторять…до», «для». Каждая строка псевдокода связана с блоком схемы."
        ),
        libraries=["networkx"],
        pros=["Строго эквивалентен схеме", "Связь строк с блоками (подсветка)", "Миллисекунды, бесплатно"],
        cons=["Неструктурные схемы (выход из середины цикла) отклоняются"],
    )

    def run(self, data: PseudocodeInput, ctx: RunContext) -> PseudocodeResult:
        doc = _doc(data)
        try:
            result = structure(doc, networkx_idom)
        except StructureError as exc:
            raise ModuleError(exc.message, {"node_ids": exc.node_ids}) from None
        text, printed = print_program(result.program)
        return PseudocodeResult(
            engine=self.info.id, text=text,
            lines=[PseudoLine(no=i + 1, text=l.text, node_ids=l.node_ids) for i, l in enumerate(printed)],
            statements=count_statements(result.program), warnings=[w for w, _ in result.warnings],
            duplicated_blocks=result.duplicated,
        )


class LlmEngine(Engine):
    info = EngineInfo(
        id="llm", kind=EngineKind.AI, title="ИИ-генерация псевдокода",
        description=(
            "Модель ИИ получает описание схемы и грамматику псевдокода и записывает алгоритм. Ответ проверяется "
            "парсером псевдокода; при синтаксической ошибке модели сообщается причина и делается повторная попытка."
        ),
        libraries=["внешний ИИ через API"],
        pros=["Справляется и с неструктурными схемами (переписывает их)", "Естественная запись"],
        cons=["Может изменить логику схемы", "Нет связи строк с блоками", "Расходует квоту"],
    )

    def availability(self, ctx: RunContext):
        from app.ai.llm import ai_availability

        return ai_availability(ctx)

    def run(self, data: PseudocodeInput, ctx: RunContext) -> PseudocodeResult:
        from app.ai.base import ChatMessage
        from app.ai.llm import extract_code, render, _call

        doc = _doc(data)
        messages = [ChatMessage("system", render("pseudocode")),
                    ChatMessage("user", render("pseudocode_user", flowchart=describe_for_prompt(doc),
                                               statement=data.task_statement or ""))]
        last_error = ""
        for attempt in range(2):
            resp = _call(ctx, messages, json_mode=False, max_tokens=8000, temperature=0.1)
            text = extract_code(resp.text).strip()
            try:
                program = parse_program(text)
            except PseudocodeError as exc:
                last_error = str(exc)
                ctx.log(f"Псевдокод от ИИ не разобран (попытка {attempt + 1}): {last_error}", "warning")
                messages += [ChatMessage("assistant", resp.text[:4000]),
                             ChatMessage("user", f"Syntax error: {last_error}. Reply again with corrected pseudocode only.")]
                continue
            canonical, printed = print_program(program)
            return PseudocodeResult(
                engine=self.info.id, text=canonical,
                lines=[PseudoLine(no=i + 1, text=l.text) for i, l in enumerate(printed)],
                statements=count_statements(program),
            )
        raise ModuleError(f"ИИ вернул некорректный псевдокод: {last_error}")


class PseudocodeModule(IntelligentModule):
    id = "pseudocode_generator"
    title = "Генерация псевдокода"
    description = (
        "Преобразует проверенную блок-схему в структурный псевдокод на русском языке (начало, если … то, иначе, "
        "пока, для, повторять … до, выбор, конец). Каждая строка псевдокода связана с блоками схемы."
    )
    Input = PseudocodeInput
    Output = PseudocodeResult
    depends_on = ["schema_validator"]
    default_engine = "structural"

    def __init__(self) -> None:
        super().__init__()
        self.register(StructuralEngine())
        self.register(LlmEngine())

    def metrics(self, data, output: PseudocodeResult) -> Dict[str, Any]:
        mapped = sum(1 for l in output.lines if l.node_ids)
        return {"lines": len(output.lines), "statements": output.statements,
                "lines_linked_to_blocks": mapped, "warnings": len(output.warnings)}

    def summarize(self, data, runs, outputs) -> Dict[str, Any]:
        texts = {r.engine: o.text for r, o in zip(runs, outputs) if o is not None}
        return {"identical_text": len(set(texts.values())) <= 1 if texts else None}
