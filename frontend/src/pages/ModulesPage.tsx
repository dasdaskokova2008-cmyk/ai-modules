import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ArrowRight, CheckCircle2, ChevronDown, ChevronRight, GitCompareArrows, XCircle } from "lucide-react";
import { api } from "../api";
import type { Comparison, EngineRun, JsonSchema, ModuleInfo, TaskSummary } from "../types";
import { loadModules, useProviders } from "../components/EnginePicker";
import { JobProgress } from "../components/JobProgress";
import { useJob } from "../components/useJob";
import { CodeEditor } from "../components/CodeEditor";
import { Badge, KindBadge, Spinner, fmtMs, useToast } from "../components/ui";

const PIPELINE_TITLES: Record<string, string> = { task_bank: "Банк задач", practice: "Практика" };

const ENGINE_GUIDES: Record<string, {
  favorite: string;
  reason: string;
  details: Record<string, string>;
}> = {
  spec_analyzer: {
    favorite: "heuristic",
    reason: "Практичный первый выбор: быстрый результат, одинаковый при повторных запусках, без подключения к ИИ.",
    details: {
      heuristic: "Ищет в условии ограничения, например «1 ≤ n ≤ 100». Если эталон написан на Python, разбирает его команды чтения и по ним уточняет типы и порядок значений. Подходит, когда формат ввода описан явно.",
      llm: "Модель читает условие вместе с эталонным кодом и пытается восстановить формат даже из свободного описания. Подходит для нестандартного ввода. Перед генерацией тестов стоит сверить предложенные типы и границы с условием.",
    },
  },
  test_generator: {
    favorite: "hypothesis",
    reason: "Лучший базовый набор для большинства задач: покрывает границы и воспроизводится при одинаковом начальном числе генератора.",
    details: {
      hypothesis: "Сначала берёт крайние и особые значения из формата ввода, затем библиотека Hypothesis добавляет разнообразные примеры. Для каждого подходящего входа запускается эталон и сохраняется его вывод. При одинаковых настройках набор можно повторить.",
      llm: "Модель предлагает случаи, которые следуют из смысла задачи, например повторяющиеся элементы при поиске. Предложения сверяются с форматом ввода, набор дополняет Hypothesis, а ответы вычисляет эталон. Полезен, когда важны необычные сочетания данных.",
    },
  },
  schema_validator: {
    favorite: "algorithm",
    reason: "Лучший вариант для повседневной проверки: быстро и предсказуемо указывает конкретные нарушенные правила.",
    details: {
      algorithm: "Идёт по стрелкам, проверяет входы и выходы блоков, ветви, пары цикла и подписи. Следит, чтобы переменные получили значения до использования. В отчёте указывает, какой блок исправить и какое правило сработало.",
      networkx: "Проверяет те же правила, а обход связей и анализ структуры поручает библиотеке NetworkX. Подходит, если нужно сравнить работу двух реализаций на одной схеме. Набор учебных правил общий.",
      llm: "Модель получает схему, правила и условие задачи. Может заметить, что решение отвечает на другой вопрос, и пояснить это своими словами. Результат зависит от модели: она может пропустить ошибку или указать лишнюю.",
      hybrid: "Сначала обычные правила проверяют схему. Если ошибок нет, ИИ дополнительно оценивает, решает ли алгоритм задачу. Замечания ИИ выводятся как предупреждения. Подходит, когда нужна и строгая проверка, и подсказка по смыслу.",
    },
  },
  pseudocode_generator: {
    favorite: "structural",
    reason: "Лучший выбор для корректной схемы: сохраняет логику и связывает строки псевдокода с блоками.",
    details: {
      structural: "Находит по стрелкам, где ветви расходятся и сходятся, и выделяет тело каждого цикла. Записывает схему как последовательность действий, условий и повторов. По строке псевдокода можно найти соответствующий блок.",
      llm: "Модель пишет псевдокод по схеме и условию задачи. Приложение проверяет, можно ли разобрать полученный текст, и при ошибке просит модель исправить его. Подходит для сравнения формулировок, но синтаксическая проверка не подтверждает сохранение логики.",
    },
  },
  code_translator: {
    favorite: "transpiler",
    reason: "Лучший вариант для проверенного псевдокода: перевод следует фиксированным правилам и воспроизводится.",
    details: {
      transpiler: "Разбирает псевдокод на выражения и команды, определяет нужные типы и подставляет конструкции выбранного языка. Затем проверяет результат средствами этого языка. Один и тот же псевдокод даёт один и тот же код.",
      llm: "Модель получает псевдокод и описание языка, а затем пишет программу. Может предложить более привычный для языка вариант записи. Успешная компиляция подтверждает, что инструменты принимают код. Совпадение поведения проверяется тестами.",
    },
  },
  code_runner: {
    favorite: "docker",
    reason: "Предпочтительный вариант для чужого или сгенерированного кода: программа выполняется в отдельном контейнере без сети.",
    details: {
      docker: "Запускает весь набор тестов в одноразовом контейнере с ограничениями ресурсов. Внутри работает тот же проверяющий модуль. Для запуска нужны Docker и собранный образ. Отчёт передаётся после завершения прогона.",
      local: "Компилирует программу один раз и запускает отдельный процесс для каждого теста. На Linux движок замеряет время и пиковую память. Подходит для быстрого прогона доверенного кода. При прямом запуске приложения под Windows требуется адаптация движка.",
    },
  },
};

export function ModulesPage() {
  const { moduleId } = useParams();
  const navigate = useNavigate();
  const [modules, setModules] = useState<ModuleInfo[]>([]);
  const [pipelines, setPipelines] = useState<Record<string, string[]>>({});
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.modules().then((r) => { setModules(r.modules); setPipelines(r.pipelines); }).catch((e) => setError(e.message));
    loadModules(true).catch(() => undefined);
  }, []);

  const selected = modules.find((m) => m.id === moduleId) ?? modules[0];
  const titleOf = (id: string) => modules.find((m) => m.id === id)?.title ?? id;

  return (
    <div className="page" style={{ maxWidth: 1400 }}>
      <div className="page-head">
        <h1>Интеллектуальные модули</h1>
        <span className="faint">Каждый модуль отвечает за один шаг. Его движки можно сравнить на одних и тех же данных.</span>
      </div>
      {error && <div className="alert err">{error}</div>}
      <div className="card" style={{ marginBottom: 16 }}><div className="card-body col">
        {Object.entries(pipelines).map(([name, ids]) => (
          <div key={name} className="row wrap">
            <b style={{ width: 110 }}>{PIPELINE_TITLES[name] ?? name}:</b>
            {ids.map((id, i) => (
              <span key={id} className="row" style={{ gap: 6 }}>
                {i > 0 && <ArrowRight size={14} color="var(--text-3)" />}
                <a onClick={() => navigate(`/modules/${id}`)} style={{ cursor: "pointer" }}>{titleOf(id)}</a>
              </span>
            ))}
          </div>
        ))}
      </div></div>
      <div className="row modules-layout">
        <div className="col modules-list">
          {modules.map((m) => (
            <div key={m.id} className="card" style={{ cursor: "pointer", borderColor: selected?.id === m.id ? "var(--primary)" : undefined }}
              onClick={() => navigate(`/modules/${m.id}`)}>
              <div className="card-body col" style={{ gap: 6, padding: 12 }}>
                <b>{m.title}</b>
                <span className="faint mono">{m.id}</span>
                <div className="row wrap" style={{ gap: 4 }}>{[...new Set(m.engines.map((e) => e.kind))].map((k) => <KindBadge key={k} kind={k} />)}</div>
              </div>
            </div>
          ))}
        </div>
        <div className="grow" style={{ width: "100%" }}>{selected ? <ModuleDetails module={selected} titleOf={titleOf} /> : <Spinner />}</div>
      </div>
    </div>
  );
}

function schemaType(prop: Record<string, unknown>, defs?: Record<string, JsonSchema>): string {
  if (prop.$ref) return String(prop.$ref).split("/").pop() ?? "object";
  if (prop.anyOf) return (prop.anyOf as Record<string, unknown>[]).map((p) => schemaType(p, defs)).filter((t) => t !== "null").join(" | ");
  if (prop.type === "array") return `${schemaType((prop.items as Record<string, unknown>) ?? {}, defs)}[]`;
  return String(prop.type ?? "object");
}

function SchemaTable({ schema }: { schema: JsonSchema }) {
  const props = Object.entries(schema.properties ?? {});
  return (
    <table className="table" style={{ fontSize: 13 }}>
      <thead><tr><th>Поле</th><th>Тип</th><th>Описание</th></tr></thead>
      <tbody>
        {props.map(([name, p]) => (
          <tr key={name}>
            <td className="mono">{name}{schema.required?.includes(name) ? " *" : ""}</td>
            <td className="mono faint">{schemaType(p as Record<string, unknown>, schema.$defs)}</td>
            <td>{p.description ?? ""}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function ModuleDetails({ module, titleOf }: { module: ModuleInfo; titleOf: (id: string) => string }) {
  const [showSchemas, setShowSchemas] = useState(false);
  const guide = ENGINE_GUIDES[module.id];
  const favorite = module.engines.find((engine) => engine.id === guide?.favorite)
    ?? module.engines.find((engine) => engine.default);
  const engines = favorite ? [favorite, ...module.engines.filter((engine) => engine.id !== favorite.id)] : module.engines;
  return (
    <div className="stack">
      <div className="card">
        <div className="card-head"><h2>{module.title}</h2><span className="faint mono">{module.id}</span></div>
        <div className="card-body col" style={{ gap: 10 }}>
          <p>{module.description}</p>
          <div className="row wrap"><b>Использует:</b> {module.depends_on.length ? module.depends_on.map((d) => <Link key={d} to={`/modules/${d}`}><Badge kind="info">{titleOf(d)}</Badge></Link>) : <span className="faint">—</span>}</div>
          <div className="row wrap"><b>Используется в:</b> {module.used_by.length ? module.used_by.map((d) => <Link key={d} to={`/modules/${d}`}><Badge kind="info">{titleOf(d)}</Badge></Link>) : <span className="faint">—</span>}</div>
          <button className="btn ghost sm" style={{ alignSelf: "flex-start" }} onClick={() => setShowSchemas((v) => !v)}>
            {showSchemas ? <ChevronDown size={14} /> : <ChevronRight size={14} />} Входные и выходные данные
          </button>
          {showSchemas && (
            <div className="grid-2">
              <div className="table-scroll"><h3 style={{ marginBottom: 6 }}>Вход</h3><SchemaTable schema={module.input_schema} /></div>
              <div className="table-scroll"><h3 style={{ marginBottom: 6 }}>Выход</h3><SchemaTable schema={module.output_schema} /></div>
            </div>
          )}
        </div>
      </div>
      <div className="card">
        <div className="card-head"><h3>Способы реализации (движки)</h3></div>
        <div className="table-wrap" style={{ border: 0 }}>
          <table className="table" style={{ fontSize: 13 }}>
            <thead><tr><th>Движок</th><th>Плюсы</th><th>Минусы</th></tr></thead>
            <tbody>
              {engines.map((e) => (
                <tr key={e.id}>
                  <td style={{ width: "40%" }}>
                    <div className="row wrap">
                      <b>{e.title}</b><KindBadge kind={e.kind} />
                      {e.id === favorite?.id && <Badge kind="ok">Рекомендуем</Badge>}
                      {e.default && <Badge kind="info">По умолчанию</Badge>}
                      {!e.available && <Badge kind="warn">Недоступен</Badge>}
                    </div>
                    <div style={{ marginTop: 6, lineHeight: 1.5 }}>{guide?.details[e.id] ?? e.description}</div>
                    {e.id === favorite?.id && guide && <div style={{ marginTop: 6 }}><b>Почему рекомендуем.</b> {guide.reason}</div>}
                    {!e.available && e.unavailable_reason && <div className="faint" style={{ marginTop: 4 }}>{e.unavailable_reason}</div>}
                    <div className="faint" style={{ marginTop: 4 }}>Инструменты — {e.libraries.join(", ")}</div>
                  </td>
                  <td><ul style={{ margin: 0, paddingLeft: 16 }}>{e.pros.map((p) => <li key={p}>{p}</li>)}</ul></td>
                  <td><ul style={{ margin: 0, paddingLeft: 16 }}>{e.cons.map((p) => <li key={p}>{p}</li>)}</ul></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
      <ComparePanel key={module.id} module={module} />
    </div>
  );
}

interface VariantChoice { key: string; engine: string; provider_id: number | null; label: string; kind: string }

function ComparePanel({ module }: { module: ModuleInfo }) {
  const toast = useToast();
  const providers = useProviders();
  const [tasks, setTasks] = useState<TaskSummary[]>([]);
  const [taskId, setTaskId] = useState<number | null>(null);
  const [language, setLanguage] = useState("python");
  const [inputText, setInputText] = useState("");
  const [loadingInput, setLoadingInput] = useState(false);
  const [checked, setChecked] = useState<Record<string, boolean>>({});
  const [jobId, setJobId] = useState<string | null>(null);
  const { job, running } = useJob<Comparison>(jobId);

  useEffect(() => {
    api.tasks().then((ts) => { setTasks(ts); if (ts.length) setTaskId(ts[0].id); }).catch(() => undefined);
  }, []);

  const variants: VariantChoice[] = useMemo(() => {
    const out: VariantChoice[] = [];
    for (const e of module.engines) {
      if (e.kind === "ai") {
        for (const p of providers) out.push({ key: `${e.id}#${p.id}`, engine: e.id, provider_id: p.id, label: `${e.title} — ${p.name} (${p.model})`, kind: e.kind });
      } else {
        out.push({ key: e.id, engine: e.id, provider_id: null, label: e.title + (e.available ? "" : " (недоступен)"), kind: e.kind });
      }
    }
    return out;
  }, [module, providers]);

  useEffect(() => {
    const defaults: Record<string, boolean> = {};
    const defaultProvider = (providers.find((p) => p.is_default) ?? providers[0])?.id;
    for (const v of variants) {
      const engine = module.engines.find((e) => e.id === v.engine);
      defaults[v.key] = v.kind === "ai" ? v.provider_id === defaultProvider : !!engine?.available;
    }
    setChecked(defaults);
  }, [variants, module, providers]);

  const loadInput = async () => {
    if (!taskId) return;
    setLoadingInput(true);
    try {
      const data = await api.sampleInput(module.id, taskId, language);
      setInputText(JSON.stringify(data, null, 2));
    } catch (e) {
      toast(e instanceof Error ? e.message : String(e), "err");
    } finally {
      setLoadingInput(false);
    }
  };

  useEffect(() => { if (taskId) loadInput(); }, [taskId, language]); // eslint-disable-line react-hooks/exhaustive-deps

  const start = async () => {
    let input: Record<string, unknown>;
    try {
      input = JSON.parse(inputText);
    } catch {
      toast("Входные данные — некорректный JSON", "err");
      return;
    }
    const chosen = variants.filter((v) => checked[v.key]).map((v) => ({ engine: v.engine, provider_id: v.provider_id }));
    if (!chosen.length) {
      toast("Выберите хотя бы один вариант", "err");
      return;
    }
    try {
      const { job_id } = await api.compare(module.id, input, chosen);
      setJobId(job_id);
    } catch (e) {
      toast(e instanceof Error ? e.message : String(e), "err");
    }
  };

  return (
    <div className="card">
      <div className="card-head"><GitCompareArrows size={18} /><h3>Сравнение способов реализации</h3></div>
      <div className="card-body stack">
        <div className="row wrap">
          <span>Данные из задачи:</span>
          <select value={taskId ?? ""} onChange={(e) => setTaskId(Number(e.target.value))}>
            {tasks.map((t) => <option key={t.id} value={t.id}>№{t.number}. {t.title}</option>)}
          </select>
          {module.id === "code_translator" && (
            <select value={language} onChange={(e) => setLanguage(e.target.value)}>
              <option value="python">Python</option><option value="cpp">C++</option><option value="java">Java</option><option value="javascript">JavaScript</option>
            </select>
          )}
          <button className="btn sm" onClick={loadInput} disabled={loadingInput}>{loadingInput ? <Spinner /> : null} Обновить</button>
        </div>
        <details>
          <summary className="faint" style={{ cursor: "pointer" }}>Входные данные модуля (JSON, можно изменить)</summary>
          <textarea className="mono" rows={10} style={{ width: "100%", marginTop: 6 }} value={inputText} onChange={(e) => setInputText(e.target.value)} />
        </details>
        <div className="col" style={{ gap: 4 }}>
          <b>Варианты:</b>
          {variants.map((v) => (
            <label key={v.key} className="row">
              <input type="checkbox" checked={!!checked[v.key]} onChange={(e) => setChecked((c) => ({ ...c, [v.key]: e.target.checked }))} />
              <KindBadge kind={v.kind} /> {v.label}
            </label>
          ))}
          {module.engines.some((e) => e.kind === "ai") && providers.length === 0 && (
            <div className="faint">Чтобы сравнить с ИИ, подключите провайдера на странице <Link to="/providers">ИИ-провайдеры</Link>.</div>
          )}
        </div>
        <button className="btn primary" style={{ alignSelf: "flex-start" }} disabled={running || !inputText} onClick={start}>
          {running ? <Spinner /> : <GitCompareArrows size={16} />} Сравнить
        </button>
        {job && running && <JobProgress job={job} />}
        {job?.status === "failed" && <div className="alert err">{job.error}</div>}
        {job?.result && <ComparisonView cmp={job.result} />}
      </div>
    </div>
  );
}

const METRIC_TITLES: Record<string, string> = {
  ok: "Без ошибок", errors: "Ошибок", warnings: "Предупреждений", rules: "Нарушенные правила",
  highlighted_blocks: "Подсвечено блоков", lines: "Строк", statements: "Операторов",
  lines_linked_to_blocks: "Строк со связью с блоками", compiled: "Компилируется", tests_passed_percent: "Пройдено тестов, %",
  tests_verdict: "Вердикт тестов", tests_max_time_ms: "Макс. время теста, мс", tests: "Тестов", categories: "Категорий",
  unique_outputs: "Различных ответов", max_input_chars: "Макс. размер ввода, симв.", discarded: "Исключено",
  mutation_score: "Мутационный счёт", mutants_killed: "Убито мутантов", surviving_mutants: "Выжившие мутанты",
  variables: "Переменных", confidence: "Уверенность", verdict: "Вердикт", passed_percent: "Пройдено, %",
  max_time_ms: "Макс. время, мс", max_memory_kb: "Макс. память, КБ", elapsed_ms: "Время, мс",
  error_agreement_jaccard: "Совпадение найденных ошибок (коэф. Жаккара)", verdicts_ok: "Вердикт «ошибок нет»",
  verdicts_consistent: "Вердикты совпадают", fastest: "Самый быстрый", identical_text: "Тексты совпадают",
  input_overlap_jaccard: "Пересечение входных данных (коэф. Жаккара)", identical_specs: "Спецификации совпадают",
  variables_by_engine: "Переменные по движкам", same_verdicts: "Вердикты совпадают", languages: "Языки",
};
const title = (k: string) => METRIC_TITLES[k] ?? k;

function fmtValue(v: unknown): string {
  if (v === null || v === undefined) return "—";
  if (typeof v === "boolean") return v ? "да" : "нет";
  if (typeof v === "number") return Number.isInteger(v) ? String(v) : v.toFixed(3);
  if (Array.isArray(v)) return v.length ? v.map(fmtValue).join(", ") : "—";
  if (typeof v === "object") return Object.entries(v as Record<string, unknown>).map(([k, x]) => `${k}: ${fmtValue(x)}`).join("; ");
  return String(v);
}

function ComparisonView({ cmp }: { cmp: Comparison }) {
  const [open, setOpen] = useState<number | null>(null);
  const metricKeys = [...new Set(cmp.runs.flatMap((r) => Object.keys(r.metrics)))];
  const fastest = Math.min(...cmp.runs.filter((r) => r.ok).map((r) => r.elapsed_ms));
  return (
    <div className="col" style={{ gap: 10 }}>
      <div className="table-wrap">
        <table className="table" style={{ fontSize: 13 }}>
          <thead>
            <tr><th>Вариант</th><th>Статус</th><th className="num">Время</th>
              {metricKeys.map((k) => <th key={k}>{title(k)}</th>)}<th className="num">Токены ИИ</th></tr>
          </thead>
          <tbody>
            {cmp.runs.map((r, i) => (
              <tr key={i} className="clickable" onClick={() => setOpen(open === i ? null : i)}>
                <td><div className="row wrap"><KindBadge kind={r.kind} /><b>{r.title}</b></div>{r.provider && <div className="faint">{r.provider}</div>}</td>
                <td>{r.ok ? <CheckCircle2 size={16} color="var(--success)" /> : <span title={r.error ?? ""}><XCircle size={16} color="var(--danger)" /></span>}</td>
                <td className="num" style={{ fontWeight: r.ok && r.elapsed_ms === fastest ? 700 : 400 }}>{fmtMs(r.elapsed_ms)}</td>
                {metricKeys.map((k) => <td key={k} style={{ maxWidth: 220 }}>{fmtValue(r.metrics[k])}</td>)}
                <td className="num">{r.llm_usage.length ? r.llm_usage.reduce((s, u) => s + u.prompt_tokens + u.completion_tokens, 0) : "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {Object.keys(cmp.summary).length > 0 && (
        <div className="alert info"><b>Итог сравнения:</b>{" "}
          {Object.entries(cmp.summary).map(([k, v]) => <div key={k}><b>{title(k)}</b>: {fmtValue(v)}</div>)}
        </div>
      )}
      {open !== null && <RunOutput run={cmp.runs[open]} />}
      {open === null && <div className="faint">Щёлкните строку, чтобы увидеть результат варианта.</div>}
    </div>
  );
}

function RunOutput({ run }: { run: EngineRun }) {
  if (!run.ok) return <div className="alert err"><b>{run.title}:</b> {run.error}</div>;
  const out = run.output ?? {};
  let body: React.ReactNode;
  if (typeof out.text === "string") body = <pre className="codebox tall">{out.text as string}</pre>;
  else if (typeof out.code === "string") body = <CodeEditor value={out.code as string} language={String(out.language)} readOnly maxHeight="400px" />;
  else if (Array.isArray(out.issues)) {
    const issues = out.issues as { rule_id: string; severity: string; message: string }[];
    body = issues.length ? (
      <div className="col">{issues.map((i, k) => <div key={k} className={`issue ${i.severity}`}><b>{i.rule_id}</b> {i.message}</div>)}</div>
    ) : <div className="alert ok">Нарушений не найдено</div>;
  } else if (Array.isArray(out.tests)) {
    const tests = out.tests as { input: string; expected: string; category: string; description: string }[];
    body = (
      <div className="col">
        <pre className="codebox">{String(out.spec ?? "")}</pre>
        <div className="faint">{fmtValue(out.stats)}</div>
        <table className="table" style={{ fontSize: 12.5 }}><tbody>
          {tests.slice(0, 12).map((t, k) => <tr key={k}><td>{t.category}<div className="faint">{t.description}</div></td>
            <td><pre className="mono">{t.input.slice(0, 80)}</pre></td><td><pre className="mono">{t.expected.slice(0, 40)}</pre></td></tr>)}
        </tbody></table>
      </div>
    );
  } else if (typeof out.spec === "string") body = <pre className="codebox">{out.spec as string}</pre>;
  else body = <pre className="codebox">{JSON.stringify(out, null, 2).slice(0, 6000)}</pre>;
  return (
    <div className="card"><div className="card-head"><b>{run.title}</b>{run.provider && <span className="faint">{run.provider}</span>}</div>
      <div className="card-body">{body}</div></div>
  );
}

