# Internal architecture notes (EN)

Audience: whoever (human or AI agent) continues development. User-facing docs are in `docs/ru`.

## Code map

```
backend/app
├── config.py            env settings (.env loader without deps)
├── db.py                SQLAlchemy models: Task, TestCase, Attempt, AIProvider, AIUsage; session helpers
├── jobs.py              in-memory JobManager (stages/progress/logs) — single worker process only
├── main.py              FastAPI app, lifespan (init_db, seed providers, seed examples), SPA serving
├── core/                pure logic, no I/O
│   ├── expr.py          tokenizer + Pratt parser + AST + printer (label language)
│   ├── labels.py        per-block-type label parsing, dataflow facts (reads/writes)
│   ├── fcj.py           FCJ v1 pydantic models, normalize() for legacy docs, describe_for_prompt()
│   ├── graph.py         BFS, reaching, postorder, Cooper–Harvey–Kennedy idom, retreating edges, natural loops
│   ├── structurer.py    CFG → structured Program (if/switch/while/repeat/for/halt), idom_fn injectable
│   ├── pseudo.py        pseudocode AST, printer (line→node mapping), line-based parser
│   ├── inputspec.py     InputSpec DSL: parse/format/render/parse_input/validate/canonicalize/type_hints
│   └── languages.py     Language registry (python/cpp/java/javascript), availability probing
├── modules/
│   ├── base.py          IntelligentModule, Engine, EngineInfo, RunContext (progress/log/stage/cancel), compare()
│   ├── registry.py      MODULES (ordered), PIPELINES, used_by()
│   ├── validator/       rules.yaml (source of truth), checks.py (rule fns), backends.py (algorithm|networkx), module.py
│   ├── specs/           heuristic.py (ast + regex), module.py (heuristic | llm)
│   ├── testgen/         generator.py (boundary + hypothesis + random), mutation.py, module.py (hypothesis | llm)
│   ├── pseudocode/      module.py (structural via networkx | llm)
│   ├── translator/      typeinfer.py, emitters.py (4 languages), module.py (transpiler | llm)
│   └── runner/          sandbox.py (stdlib only), launcher.c, executor.py (judge), module.py (local | docker), harness.py
├── ai/                  base.py (LLMProvider, RateLimiter), providers.py (OpenAI-compatible, GigaChat),
│                        presets.py, registry.py (DB-backed, usage), llm.py (render/ask_json/ask_text/salvage), prompts/*.md
└── api/                 tasks.py, practice.py (gating), modules.py (+jobs, rules, languages), providers.py
frontend/src
├── api.ts, types.ts     API client + contracts (keep in sync with backend pydantic models)
├── editor/              FlowEditor (history, clipboard, DnD, statuses), BlockNode, FlowEdge, shapes, kinds, model (FCJ↔RF)
├── components/          ui.tsx, JobProgress, useJob (polling), EnginePicker, CodeEditor (CodeMirror),
│                        useLayout (wide/medium/narrow, see ADR-014)
└── pages/               Tasks, TaskEdit, TaskView, Practice, Modules (compare), Providers, Help
```

## Invariants (do not break)

1. **One label parser.** Anything that passes the validator must structure, print, re-parse and translate.
   `tests/test_structurer.py::test_printed_pseudocode_round_trips` and `tests/test_translator.py` guard this.
2. **Semantics of the pseudocode** (floor div/mod, real `/`, inclusive for-bounds evaluated once, token input,
   one line per output) must be identical in all emitters — `SEMANTICS` program in `test_translator.py` runs
   in every installed language.
3. **Expected outputs come from the reference solution only.** Generators produce inputs.
4. **Practice gating is enforced server-side** (`api/practice.py::_gate`); the UI only mirrors it.
5. **rules.yaml is the single source** for rule ids/severity/texts (engines, AI prompt, docs, UI help).
6. **Module metadata is the doc source** — run `scripts/gen_docs.py` after changing modules/engines/fields.
7. Python 3.9 compatibility in backend (`Optional[...]`, no `match`, no `X | Y` in pydantic models).
8. `runner/sandbox.py` must stay stdlib-only (also used inside the Docker sandbox via `harness.py`).

## Testing

- `make test` — ~120 pytest tests: parser, structurer (both idom backends), validator rules, translator
  differential tests (all languages installed), runner verdicts, spec heuristic, generator, mutation metric,
  API end-to-end (6 example tasks × python/cpp, gating, providers CRUD).
- AI engines are not covered by CI tests (network, quotas). Use `scripts/benchmark.py` for live runs; the last
  results are in `docs/ru/benchmark.md`.
- UI was verified manually with Playwright (connections by drag, inline editing, undo/redo, full pipeline).

## Known limitations / ideas

- Arrays are 1-D; no strings operations beyond concatenation/comparison; JS numbers lose precision > 2^53.
- `break`-like exits from loops are rejected by design (structured programming); could be supported via labeled
  breaks in emitters if teachers ask for it.
- Jobs are in memory → single process. For horizontal scaling move jobs to a DB/Redis queue.
- InputSpec has no multi-test-case blocks (`t` test cases each with own layout) and no 2-D arrays.
- Docker runner from inside the app container requires the docker socket (security trade-off, off by default).
- The heuristic spec engine does not understand "от A до B" phrasing; AI engine covers it.
- Possible next steps: auto-layout button in the editor, teacher/student roles and auth, attempts history UI,
  Pascal target (fpc in image), streaming AI responses.
