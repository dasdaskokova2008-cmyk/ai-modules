# Architecture Decision Log (internal, EN)

Short, dated records of decisions that shape the code. Newest last. Each entry: context → decision → consequences.

## ADR-001 Stack (2026-10-30)
- Backend: Python (FastAPI + SQLAlchemy 2 + SQLite). Code must stay compatible with Python 3.9
  (dev machine has only 3.9.6; Docker image uses 3.12). Rules: `from __future__ import annotations`,
  `Optional[X]` instead of `X | None` in anything pydantic evaluates, no `match`.
- Frontend: React + TypeScript + Vite, `@xyflow/react` for the flowchart canvas, CodeMirror for code,
  plain CSS with variables (no UI kit). Rationale: "convenient UX, no complex design".
- Single process, single uvicorn worker: background jobs live in memory (`app/jobs.py`).

## ADR-002 Intelligent module contract
Every module = `IntelligentModule` (see `app/modules/base.py`) with:
- pydantic `Input`/`Output` models (field descriptions in Russian → used by the doc generator),
- `depends_on` (other module ids) — rendered as "привязанные модули",
- ≥2 `Engine`s. Engine kinds: `algorithm` | `library` | `ai` | `tool`.
- `run(input, engine_id)` and `compare(input, variants)` (comparison is a first-class feature: the user
  explicitly asked for "a comparison function in every module").
- Heavy imports (networkx, hypothesis) are lazy, inside engines.

User requirement interpretation: "алгоритм (только для проверки схемы)" → a pure hand-written algorithm
engine is mandatory for the schema validator; the other modules compare a library/tool-based engine
against an AI engine (some also keep a deterministic engine because it is the production default).

## ADR-003 Schema format: FCJ v1 ("FlowChart JSON")
Superset of the user's proposed `{nodes, edges}` format:
- top-level `format: "fcj"`, `version: 1`, `meta`;
- node: `id, type, label, x, y, w, h`;
- edge: `id, source, target, sourceHandle, branch, label`.
- `branch` carries semantics (`true|false|case|default|body|exit`), `label` is display text only.
  The validator never parses Russian edge text when `branch` is present; for legacy docs
  `normalize()` infers `branch` from labels ("Да"/"Нет"/"иначе"/…).
- Edges always enter the target from the top: there is no `targetHandle`; the editor exposes one
  target handle at the top of each shape (user requirement).

## ADR-004 Label language and pseudocode
- One hand-written tokenizer + Pratt parser (`app/core/expr.py`) is shared by validator, structurer,
  pseudocode parser and translators. Russian error messages with column positions.
- Identifiers: Latin only (keywords are Russian). Cyrillic identifiers → validation error.
- `div`/`mod` use floor semantics (like Python / КуМир). Emitters add helpers for C++/JS; Java uses
  `Math.floorDiv/floorMod`.
- `/` is always real division.
- Pseudocode is lowercase Russian (`начало`, `если … то`, `иначе`, `конец если`, `пока … делать`,
  `для i от a до b шаг s делать`, `повторять … до …`, `выбор x`, `при 1, 2:`, `иначе:`, `стоп`).
- I/O is token-based in every target language (whitespace separated), so line layout of tests
  does not matter.

## ADR-005 Tests
- Expected outputs ALWAYS come from running the reference solution; generators only produce inputs.
- Input format is described by the InputSpec DSL (`app/core/inputspec.py`). Spec sources: manual,
  heuristic analyzer (statement regexes + reference code AST), AI analyzer.
- Judge compares tokens; numeric tokens with abs/rel tolerance 1e-6.

## ADR-006 Pipeline gating
Server-side attempt state machine: `checked → pseudocode → translated → tested`. Each step endpoint
refuses to run unless the previous step succeeded for the same attempt (HTTP 409). Any schema
edit on the client creates a new attempt.

## ADR-007 AI providers
- All providers behind `LLMProvider.chat()`; two implementations: OpenAI-compatible and GigaChat (OAuth).
- Presets restricted to providers with a free quota and no known geo-block for RU users:
  GigaChat, OpenRouter (`:free`), Z.ai GLM Flash, OVHcloud AI Endpoints (anonymous), Kilo Gateway
  (anonymous), Cloudflare Workers AI, Ollama (local). Groq/Gemini/OpenAI/Anthropic excluded (RU in their
  restricted-region lists); GitHub Models closed on 2026-07-30.
- Keyless presets (OVHcloud, Kilo) are enabled on first start so AI engines work out of the box.
- Per-provider concurrency semaphore (GigaChat free tier = 1 stream) and usage accounting per day.

## ADR-008 Judge process launcher (2026-10-30)
Linux propagates the parent's RSS high-water mark into `ru_maxrss` of a child forked from it (fork+exec of the
~100 MB Python server ⇒ every program "used" ~120 MB). Fix: `runner/launcher.c` (tiny C program) sets rlimits,
forks+execs the program and reports the program's own rusage over a pipe. Compiled lazily into
`$DATA_DIR/bin` (or prebuilt in the Docker image, `AIM_LAUNCHER`). Fallback: direct spawn with `preexec_fn`.

## ADR-009 Default AI provider = OVHcloud (2026-10-30)
Live runs: OVHcloud anonymous (Mistral-Small-3.2) answered in 1–30 s with valid JSON; Kilo Gateway free models
are reasoning models (slow, sometimes `finish_reason=error` on long outputs). Seed order puts keyed providers
first, then `ovh`, then `kilo`. Client-side limiter: OVH 2 RPM per model (anonymous), GigaChat 1 stream.

## ADR-010 Robust AI output handling (2026-10-30)
- Empty content with `finish_reason=length` → retry once with 3× max_tokens (reasoning models).
- Retryable transport errors → one retry in `ai/llm.py::_call`.
- JSON answers validated by pydantic; on failure the model gets the error and one more attempt.
- Test-generation answers are "salvaged": all decodable objects with an `input` key are extracted even if the
  outer JSON is broken (models sometimes write `"7 " * 1000` inside JSON).
- AI-proposed test inputs are validated/canonicalised by InputSpec (`parse_input` + `render`).

## ADR-011 Mutation score as test-suite quality metric (2026-10-30)
Python references only; operators: comparison flip, arithmetic swap, bool op swap, constant +1, min↔max,
variable replacement. Score is a lower bound (equivalent mutants). Benchmark uses expanded equivalent
reference solutions (`scripts/benchmark.py::MUTATION_REFERENCES`) because one-liners have too few mutation points.

## ADR-012 Practice validator default = deterministic (2026-10-30)
AI validators produced both misses and false positives in live runs; the default practice engine is `algorithm`;
the `hybrid` engine adds AI semantic review (rule A01) as warnings only, so AI can never block a correct student.

## ADR-013 Fixes from the independent code review (2026-10-30)
- Pratt parser bug: equal-precedence break dropped tighter operators (`a + b * c` → `(a+b)*c`). Fixed; tests in
  tests/test_expr.py.
- Pseudocode semantics made identical across languages: Python `for` uses `range()` only when the counter is not
  written in the body and not read outside the loop, otherwise a `while` form; loop bounds are hoisted when they
  read the counter; integer `**` with a negative exponent is a runtime error everywhere; JS reads `str` targets raw.
- New rule L12 (type consistency: no string/number mixing) instead of trying to format reals identically in
  4 languages. Type inference moved to app/core/typeinfer.py (shared by validator and translator).
- Judge: output truncation flag fixed when the last chunk crosses the limit.
- Security: optional ADMIN_TOKEN (teacher/admin endpoints), PRACTICE_AI_ENGINES, FORCE_RUNNER_ENGINE.
  The app intentionally runs teacher-provided reference code; on public servers ADMIN_TOKEN is mandatory.

## ADR-014 Responsive practice workspace (2026-11-02)
Three layout modes from `components/useLayout.ts` (JS, not only CSS, because the practice page changes its
structure): `wide` ≥ 1280 px — three columns; `medium` 700–1279 px — full-width canvas, statement/palette and
results as drawers inside the canvas area (below its toolbar); `narrow` < 700 px — bottom tabs Task / Schema /
Check, palette as a bottom sheet.
- The FlowEditor is always the same child of `.workspace` and is never unmounted: on the phone it is hidden with
  `display: none` (`hidden` prop). Rotating the device or switching tabs keeps the drawing and undo history.
- Touch screens have no reliable double-click: the toolbar "edit text" button sets `data.editRequest` on the
  selected node; it is UI-only (snapshots and FCJ export copy `label` only).
- A successful or failed check reveals the results (drawer on tablets, tab on phones).
- Other pages: burger menu < 900 px, wide tables wrapped in `.table-scroll`, secondary columns `.hide-sm`.
