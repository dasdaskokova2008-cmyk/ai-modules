import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import {
  AlertTriangle, BookOpenText, CheckCircle2, ChevronDown, ChevronRight, Code2, FileCode2, FlaskConical, Lock,
  Maximize2, PanelLeft, PanelRight, Play, ShieldCheck, Shapes, XCircle,
} from "lucide-react";
import { api, ApiError } from "../api";
import type { Attempt, FcjDocument, Language, PseudoLine, RunReport, Task, TaskSummary, TestOutcome, ValidationReport } from "../types";
import { FlowEditor, type FlowEditorHandle, type NodeStatus } from "../editor/FlowEditor";
import { Palette } from "../editor/Palette";
import { emptyDocument } from "../editor/model";
import { CodeEditor } from "../components/CodeEditor";
import { EnginePicker } from "../components/EnginePicker";
import { JobProgress } from "../components/JobProgress";
import { useJob } from "../components/useJob";
import { useLayoutMode } from "../components/useLayout";
import { Badge, Empty, Modal, ProgressBar, Spinner, TestsStatusBadge, fmtKb, fmtMs, useToast } from "../components/ui";

type Tab = "check" | "pseudo" | "code" | "tests";
const DRAFT_KEY = (id: number) => `ai-modules:draft:${id}`;
const LAYOUT_KEY = "ai-modules:practice-layout";

function loadDraft(taskId: number): FcjDocument {
  try {
    const raw = localStorage.getItem(DRAFT_KEY(taskId));
    if (raw) return JSON.parse(raw) as FcjDocument;
  } catch { /* ignore */ }
  return emptyDocument(taskId);
}

function loadLayout() {
  try {
    return { statement: true, palette: true, results: true, ...JSON.parse(localStorage.getItem(LAYOUT_KEY) ?? "{}") };
  } catch {
    return { statement: true, palette: true, results: true };
  }
}

export function PracticePage() {
  const { taskId: param } = useParams();
  const navigate = useNavigate();
  const [tasks, setTasks] = useState<TaskSummary[]>([]);
  const [numberInput, setNumberInput] = useState(param ?? "");
  const taskId = param ? Number(param) : null;

  useEffect(() => {
    api.tasks().then(setTasks).catch(() => setTasks([]));
  }, []);
  useEffect(() => setNumberInput(param ?? ""), [param]);

  const open = (n: string) => {
    const num = Number(n);
    if (!num) return;
    navigate(`/practice/${num}`);
  };

  return (
    <div className="workspace" style={{ flexDirection: "column" }}>
      <div className="canvas-toolbar" style={{ padding: "8px 14px", borderBottom: "1px solid var(--border)" }}>
        <b>Задача №</b>
        <input type="number" min={1} value={numberInput} style={{ width: 80 }}
          onChange={(e) => setNumberInput(e.target.value)} onKeyDown={(e) => e.key === "Enter" && open(numberInput)} />
        <button className="btn sm" onClick={() => open(numberInput)}>Открыть</button>
        <select value={taskId ?? ""} onChange={(e) => open(e.target.value)} style={{ maxWidth: 360 }}>
          <option value="">— выберите из банка —</option>
          {tasks.map((t) => (
            <option key={t.id} value={t.id}>№{t.number}. {t.title}{t.tests_status !== "ready" ? " (нет тестов)" : ""}</option>
          ))}
        </select>
      </div>
      <div style={{ flex: 1, minHeight: 0 }}>
        {taskId ? <Workspace key={taskId} taskId={taskId} /> : (
          <Empty>
            Выберите задачу по номеру, чтобы начать. Задачи и тесты к ним добавляются в <Link to="/tasks">банке задач</Link>.
          </Empty>
        )}
      </div>
    </div>
  );
}

function Workspace({ taskId }: { taskId: number }) {
  const toast = useToast();
  const editor = useRef<FlowEditorHandle>(null);
  const [task, setTask] = useState<Task | null>(null);
  const [taskError, setTaskError] = useState<string | null>(null);
  const [layout, setLayout] = useState(loadLayout);
  const [initial] = useState(() => loadDraft(taskId));
  const [languages, setLanguages] = useState<Language[]>([]);

  // pipeline state
  const [attempt, setAttempt] = useState<Attempt | null>(null);
  const [stale, setStale] = useState(false);
  const [tab, setTab] = useState<Tab>("check");
  const [busy, setBusy] = useState<Tab | null>(null);
  const [stepError, setStepError] = useState<{ tab: Tab; message: string } | null>(null);
  const [extraStatus, setExtraStatus] = useState<Record<string, NodeStatus>>({});
  const [highlight, setHighlight] = useState<string[]>([]);
  const [runJob, setRunJob] = useState<string | null>(null);

  // engines
  const [checkEngine, setCheckEngine] = useState("algorithm");
  const [checkProvider, setCheckProvider] = useState<number | null>(null);
  const [pseudoEngine, setPseudoEngine] = useState("structural");
  const [pseudoProvider, setPseudoProvider] = useState<number | null>(null);
  const [codeEngine, setCodeEngine] = useState("transpiler");
  const [codeProvider, setCodeProvider] = useState<number | null>(null);
  const [language, setLanguage] = useState("python");
  const [runEngine, setRunEngine] = useState("local");

  // responsive layout: wide = three columns, medium = drawers over the canvas, narrow = phone tabs
  const mode = useLayoutMode();
  const [drawer, setDrawer] = useState<"side" | "results" | null>(null);
  const [mobileTab, setMobileTab] = useState<"task" | "schema" | "results">("schema");
  const [sheet, setSheet] = useState(false);
  const revealResults = useCallback(() => {
    setDrawer("results");
    setMobileTab("results");
  }, []);

  const [policy, setPolicy] = useState({ ai: true, aiCode: true });

  useEffect(() => {
    api.task(taskId).then(setTask).catch((e) => setTaskError(e.message));
    api.languages().then(setLanguages).catch(() => setLanguages([]));
    api.authStatus()
      .then((st) => setPolicy({ ai: st.practice_ai_engines, aiCode: st.practice_ai_engines && st.practice_ai_code }))
      .catch(() => undefined);
  }, [taskId]);

  useEffect(() => {
    try { localStorage.setItem(LAYOUT_KEY, JSON.stringify(layout)); } catch { /* ignore */ }
  }, [layout]);

  const report: ValidationReport | null = attempt?.validation ?? null;

  const nodeStatus = useMemo(() => {
    const map: Record<string, NodeStatus> = {};
    if (!stale) {
      for (const issue of report?.issues ?? []) {
        for (const id of issue.node_ids) {
          const cur = map[id] ?? { status: "warning", messages: [] };
          if (issue.severity === "error") cur.status = "error";
          cur.messages = [...cur.messages, `${issue.rule_id}: ${issue.message}`];
          map[id] = cur;
        }
      }
    }
    for (const [id, st] of Object.entries(extraStatus)) map[id] = st;
    return map;
  }, [report, stale, extraStatus]);

  const edgeErrors = useMemo(
    () => (stale ? [] : (report?.issues ?? []).filter((i) => i.severity === "error").flatMap((i) => i.edge_ids)),
    [report, stale],
  );

  const onChange = useCallback((doc: FcjDocument, semantic: boolean) => {
    try { localStorage.setItem(DRAFT_KEY(taskId), JSON.stringify(doc)); } catch { /* ignore */ }
    if (semantic) {
      setStale(true);
      setExtraStatus({});
      setHighlight([]);
    }
  }, [taskId]);

  const errorText = (e: unknown) => (e instanceof ApiError || e instanceof Error ? e.message : String(e));

  // ------------------------------------------------------------------ steps
  const runPseudocode = useCallback(async (attemptId: number) => {
    setBusy("pseudo");
    setStepError(null);
    try {
      const next = await api.pseudocode(attemptId, pseudoEngine, pseudoProvider);
      setAttempt(next);
      setTab("pseudo");
    } catch (e) {
      setStepError({ tab: "pseudo", message: errorText(e) });
      const ids = (e instanceof ApiError ? (e.details.node_ids as string[] | undefined) : undefined) ?? [];
      if (ids.length) {
        setExtraStatus(Object.fromEntries(ids.map((id) => [id, { status: "error" as const, messages: [errorText(e)] }])));
        editor.current?.focusNode(ids[0]);
      }
      setTab("pseudo");
    } finally {
      setBusy(null);
    }
  }, [pseudoEngine, pseudoProvider]);

  const check = useCallback(async () => {
    const doc = editor.current?.getDocument();
    if (!doc) return;
    setBusy("check");
    setStepError(null);
    setExtraStatus({});
    setRunJob(null);
    try {
      const res = await api.check(taskId, doc, checkEngine, checkProvider);
      setAttempt({
        id: res.attempt_id, task_id: taskId, status: res.status as Attempt["status"], validation: res.report,
        pseudocode: null, pseudocode_meta: null, language: null, code: null, translation_meta: null, test_report: null,
      });
      setStale(false);
      setTab("check");
      revealResults();
      if (res.report.ok) {
        toast("Схема прошла проверку — строю псевдокод", "ok");
        setBusy(null);
        await runPseudocode(res.attempt_id);
      } else {
        toast(`Найдено ошибок: ${res.report.errors}. Проблемные блоки подсвечены красным`, "err");
        const first = res.report.issues.find((i) => i.severity === "error" && i.node_ids.length);
        if (first) editor.current?.focusNode(first.node_ids[0]);
      }
    } catch (e) {
      setStepError({ tab: "check", message: errorText(e) });
    } finally {
      setBusy((b) => (b === "check" ? null : b));
    }
  }, [taskId, checkEngine, checkProvider, runPseudocode, toast, revealResults]);

  const translate = async () => {
    if (!attempt) return;
    setBusy("code");
    setStepError(null);
    setRunJob(null);
    try {
      const next = await api.translate(attempt.id, language, codeEngine, codeProvider);
      setAttempt(next);
      setTab("code");
      if (!next.translation_meta?.compiled) toast("Код не компилируется — см. сообщение компилятора", "err");
    } catch (e) {
      setStepError({ tab: "code", message: errorText(e) });
    } finally {
      setBusy(null);
    }
  };

  const runTests = async () => {
    if (!attempt) return;
    setStepError(null);
    try {
      const { job_id } = await api.runTests(attempt.id, runEngine);
      setRunJob(job_id);
      setTab("tests");
    } catch (e) {
      setStepError({ tab: "tests", message: errorText(e) });
    }
  };

  const { job, running: testsRunning } = useJob<RunReport>(runJob, (finished) => {
    if (finished.status === "done" && finished.result) {
      setAttempt((a) => (a ? { ...a, status: "tested", test_report: finished.result } : a));
      const r = finished.result;
      toast(r.percent === 100 ? `Все тесты пройдены: ${r.passed}/${r.total}` : `Пройдено ${r.passed} из ${r.total} (${r.percent}%)`,
        r.percent === 100 ? "ok" : "err");
    }
  });

  // ------------------------------------------------------------------ step states
  const valid = !!attempt && !stale;
  const checkOk = valid && attempt!.status !== "checked_failed";
  const pseudoOk = checkOk && !!attempt!.pseudocode;
  const codeOk = pseudoOk && !!attempt!.translation_meta?.compiled;
  const testsDone = codeOk && !!attempt!.test_report;
  const steps: { id: Tab; title: string; icon: JSX.Element; state: string; unlocked: boolean }[] = [
    { id: "check", title: "Проверка", icon: <ShieldCheck size={14} />, unlocked: true,
      state: !valid ? (stale && attempt ? "current" : "") : checkOk ? "done" : "failed" },
    { id: "pseudo", title: "Псевдокод", icon: <FileCode2 size={14} />, unlocked: checkOk,
      state: pseudoOk ? "done" : checkOk ? (stepError?.tab === "pseudo" ? "failed" : "current") : "locked" },
    { id: "code", title: "Код", icon: <Code2 size={14} />, unlocked: pseudoOk,
      state: codeOk ? "done" : pseudoOk ? (attempt?.translation_meta ? "failed" : "current") : "locked" },
    { id: "tests", title: "Тесты", icon: <FlaskConical size={14} />, unlocked: codeOk,
      state: testsDone ? (attempt!.test_report!.percent === 100 ? "done" : "failed") : codeOk ? "current" : "locked" },
  ];

  const toggle = (key: "statement" | "palette" | "results") => setLayout((l: typeof layout) => ({ ...l, [key]: !l[key] }));
  const focusNode = (id: string) => {
    if (mode === "narrow") {
      setMobileTab("schema");
      window.setTimeout(() => editor.current?.focusNode(id), 60); // canvas must be visible to center on a block
    } else {
      editor.current?.focusNode(id);
    }
  };
  const addBlock = (kind: Parameters<FlowEditorHandle["addNode"]>[0]) => {
    editor.current?.addNode(kind);
    if (mode === "narrow") setSheet(false);
  };

  if (taskError) return <div className="page"><div className="alert err">{taskError}</div></div>;
  if (!task) return <div className="page"><div className="row"><Spinner /> Загрузка задачи…</div></div>;

  const checkEnginePicker = (
    <EnginePicker moduleId="schema_validator" allowAi={policy.ai} engine={checkEngine} onEngine={setCheckEngine} providerId={checkProvider} onProvider={setCheckProvider} />
  );
  const checkBtn = (
    <button className="btn primary" onClick={check} disabled={busy !== null} title="Проверить схему интеллектуальным модулем">
      {busy === "check" ? <Spinner /> : <ShieldCheck size={16} />} Проверить
    </button>
  );
  const toolbarExtra = mode === "wide" ? (
    <div className="row" style={{ gap: 6 }}>
      {checkEnginePicker}
      {checkBtn}
      <span className="sep" />
      <button className={`btn icon sm ${layout.statement ? "active" : ""}`} title="Показать/скрыть условие" onClick={() => toggle("statement")}><BookOpenText size={15} /></button>
      <button className={`btn icon sm ${layout.palette ? "active" : ""}`} title="Показать/скрыть панель блоков" onClick={() => toggle("palette")}><Shapes size={15} /></button>
      <button className={`btn icon sm ${layout.results ? "active" : ""}`} title="Показать/скрыть результаты" onClick={() => toggle("results")}><PanelRight size={15} /></button>
    </div>
  ) : mode === "medium" ? (
    <div className="row wrap" style={{ gap: 6 }}>
      {checkEnginePicker}
      {checkBtn}
      <span className="sep" />
      <button className={`btn sm ${drawer === "side" ? "active" : ""}`} onClick={() => setDrawer(drawer === "side" ? null : "side")}>
        <BookOpenText size={15} /> Условие и блоки
      </button>
      <button className={`btn sm ${drawer === "results" ? "active" : ""}`} onClick={() => setDrawer(drawer === "results" ? null : "results")}>
        <PanelRight size={15} /> Результаты
      </button>
    </div>
  ) : (
    <div className="row" style={{ gap: 6 }}>
      <button className={`btn ${sheet ? "active" : ""}`} onClick={() => setSheet((v) => !v)}><Shapes size={15} /> Блоки</button>
      {checkBtn}
    </div>
  );

  const statementSection = (
    <section className={`side-section ${layout.palette && mode !== "narrow" ? "" : "grow"}`}
      style={{ maxHeight: mode === "wide" && layout.palette ? "45%" : mode === "medium" ? "50%" : undefined }}>
      <div className="side-head">
        <BookOpenText size={16} /> №{task.number}. {task.title}
        <span className="spacer" />
        {mode === "wide" && <button className="btn icon sm ghost" title="Скрыть условие" onClick={() => toggle("statement")}><PanelLeft size={14} /></button>}
        {mode === "medium" && <button className="btn icon sm ghost" title="Закрыть" onClick={() => setDrawer(null)}><PanelLeft size={14} /></button>}
      </div>
      <div className="side-body">
        <div className="statement">{task.statement}</div>
        <div className="row wrap" style={{ marginTop: 8 }}><TestsStatusBadge status={task.tests_status} count={task.tests_count} />
          <span className="faint">лимит {task.time_limit_ms} мс, {task.memory_limit_mb} МБ</span></div>
        {task.tests_status !== "ready" && (
          <div className="alert warn" style={{ marginTop: 8 }}>
            У задачи нет готовых тестов — последний шаг будет недоступен. <Link to={`/tasks/${taskId}`}>Сгенерировать</Link>
          </div>
        )}
      </div>
    </section>
  );
  const paletteSection = (
    <section className="side-section grow">
      <div className="side-head"><Shapes size={16} /> Блоки<span className="spacer" />
        {mode === "wide" && <button className="btn icon sm ghost" title="Скрыть панель" onClick={() => toggle("palette")}><PanelLeft size={14} /></button>}</div>
      <div className="side-body"><Palette onAdd={addBlock} /></div>
    </section>
  );

  const resultsPanel = (
    <>
      <div className="stepper">
        {steps.map((s, i) => (
          <button key={s.id} className={`step ${s.state} ${!s.unlocked ? "locked" : ""}`}
            onClick={() => setTab(s.id)} title={s.unlocked ? s.title : "Шаг откроется после успешного выполнения предыдущего"}>
            <span className="dot">{s.state === "done" ? "✓" : s.state === "failed" ? "!" : !s.unlocked ? <Lock size={12} /> : i + 1}</span>
            {s.title}
          </button>
        ))}
        {mode === "medium" && <button className="btn icon sm ghost" title="Закрыть" onClick={() => setDrawer(null)}><PanelRight size={14} /></button>}
      </div>
      <div className="tabs">
        {steps.map((s) => (
          <button key={s.id} className={`tab ${tab === s.id ? "active" : ""}`} onClick={() => setTab(s.id)}>
            {s.unlocked ? s.icon : <Lock size={13} />} {s.title}
          </button>
        ))}
      </div>
      <div className="results-body">
        {stale && attempt && (
          <div className="alert info" style={{ marginBottom: 10 }}>
            Схема изменилась — результаты ниже относятся к прошлой версии. Нажмите «Проверить».
          </div>
        )}
        {stepError && stepError.tab === tab && <div className="alert err" style={{ marginBottom: 10, whiteSpace: "pre-wrap" }}>{stepError.message}</div>}

        {tab === "check" && (
          <>
            {mode === "narrow" && <div className="row wrap" style={{ marginBottom: 10 }}>{checkEnginePicker}{checkBtn}</div>}
            <CheckTab report={report} busy={busy === "check"} onFocus={focusNode} />
          </>
        )}
        {tab === "pseudo" && (
          <Locked unlocked={checkOk} what="проверку схемы">
            <div className="row wrap" style={{ marginBottom: 10 }}>
              <EnginePicker moduleId="pseudocode_generator" allowAi={policy.ai} engine={pseudoEngine} onEngine={setPseudoEngine} providerId={pseudoProvider} onProvider={setPseudoProvider} />
              <button className="btn" disabled={busy !== null || !attempt} onClick={() => attempt && runPseudocode(attempt.id)}>
                {busy === "pseudo" ? <Spinner /> : <Play size={14} />} {attempt?.pseudocode ? "Заново" : "Построить"}
              </button>
            </div>
            {busy === "pseudo" && <div className="row"><Spinner /> Генерация псевдокода…</div>}
            {attempt?.pseudocode_meta && (
              <PseudocodeView meta={attempt.pseudocode_meta.lines} warnings={attempt.pseudocode_meta.warnings}
                engine={attempt.pseudocode_meta.engine} onHover={setHighlight} />
            )}
          </Locked>
        )}
        {tab === "code" && (
          <Locked unlocked={pseudoOk} what="генерацию псевдокода">
            <div className="col" style={{ marginBottom: 10 }}>
              <div className="row wrap">
                <select value={language} onChange={(e) => setLanguage(e.target.value)}>
                  {(languages.length ? languages : [{ id: "python", title: "Python 3", available: true } as Language]).map((l) => (
                    <option key={l.id} value={l.id} disabled={!l.available}>{l.title}{l.available ? "" : " (нет на сервере)"}</option>
                  ))}
                </select>
                <EnginePicker moduleId="code_translator" allowAi={policy.aiCode} engine={codeEngine} onEngine={setCodeEngine} providerId={codeProvider} onProvider={setCodeProvider} />
              </div>
              <button className="btn primary" disabled={busy !== null} onClick={translate} style={{ alignSelf: "flex-start" }}>
                {busy === "code" ? <Spinner /> : <Code2 size={15} />} Преобразовать в код
              </button>
            </div>
            {attempt?.translation_meta && <CodeResult meta={attempt.translation_meta} />}
          </Locked>
        )}
        {tab === "tests" && (
          <Locked unlocked={codeOk} what="перевод в код (без ошибок компиляции)">
            <div className="row wrap" style={{ marginBottom: 10 }}>
              <select value={runEngine} onChange={(e) => setRunEngine(e.target.value)} title="Где запускать программу">
                <option value="local">Локальная песочница</option>
                <option value="docker">Контейнер Docker</option>
              </select>
              <button className="btn primary" disabled={testsRunning || task.tests_count === 0} onClick={runTests}>
                {testsRunning ? <Spinner /> : <Play size={15} />} Запустить тесты ({task.tests_count})
              </button>
            </div>
            {job && testsRunning && <JobProgress job={job} showLogs={false} />}
            {job?.status === "failed" && <div className="alert err">{job.error}</div>}
            {attempt?.test_report && !testsRunning && <TestReport report={attempt.test_report} />}
          </Locked>
        )}
      </div>
    </>
  );

  // The children keep fixed positions in every mode (the editor is always the second child), so switching
  // between wide / medium / narrow never remounts the editor and never loses the drawing or its history.
  // tablets: drawers live inside the canvas area (below the toolbar, so they never cover its buttons)
  const showSide = mode === "wide" ? layout.statement || layout.palette : mode === "narrow" && mobileTab === "task";
  const showResults = mode === "wide" ? layout.results : mode === "narrow" && mobileTab === "results";
  const sideClass = mode === "wide" ? "sidebar" : "sidebar mobile-full";
  const resultsClass = mode === "wide" ? "results" : "results mobile-full";
  const drawers = mode === "medium" ? (
    <>
      {drawer === "side" && <aside className="sidebar drawer left">{statementSection}{paletteSection}</aside>}
      {drawer === "results" && <aside className="results drawer right">{resultsPanel}</aside>}
    </>
  ) : null;
  const errorsCount = !stale && report ? report.errors : 0;

  return (
    <div className={`workspace mode-${mode}`}>
      {showSide ? (
        <aside className={sideClass}>
          {(mode !== "wide" || layout.statement) && statementSection}
          {mode === "wide" && layout.palette && paletteSection}
        </aside>
      ) : null}

      <FlowEditor
        ref={editor}
        initial={initial}
        taskId={taskId}
        title={task.title}
        onChange={onChange}
        nodeStatus={nodeStatus}
        edgeErrors={edgeErrors}
        highlight={highlight}
        toolbarExtra={toolbarExtra}
        notify={toast}
        hidden={mode === "narrow" && mobileTab !== "schema"}
        overlay={drawers}
      />

      {showResults ? <aside className={resultsClass}>{resultsPanel}</aside> : null}

      {mode === "narrow" && sheet && mobileTab === "schema" ? (
        <div className="sheet" role="dialog">
          <div className="row" style={{ marginBottom: 8 }}><b className="grow">Добавить блок</b>
            <button className="btn sm ghost" onClick={() => setSheet(false)}>Закрыть</button></div>
          <Palette onAdd={addBlock} compact />
        </div>
      ) : null}

      {mode === "narrow" ? (
        <nav className="mobile-tabs">
          <button className={mobileTab === "task" ? "active" : ""} onClick={() => setMobileTab("task")}><BookOpenText size={18} />Задача</button>
          <button className={mobileTab === "schema" ? "active" : ""} onClick={() => setMobileTab("schema")}><Shapes size={18} />Схема</button>
          <button className={mobileTab === "results" ? "active" : ""} onClick={() => setMobileTab("results")}>
            <ShieldCheck size={18} />Проверка{errorsCount ? <span className="tab-badge">{errorsCount}</span> : null}
          </button>
        </nav>
      ) : null}
    </div>
  );
}

function Locked({ unlocked, what, children }: { unlocked: boolean; what: string; children: React.ReactNode }) {
  if (unlocked) return <>{children}</>;
  return (
    <Empty>
      <Lock size={20} /><br />Шаг недоступен: сначала успешно выполните {what}.<br />
      <span className="faint">Пока на предыдущем шаге есть ошибки, двигаться дальше нельзя.</span>
    </Empty>
  );
}

// ---------------------------------------------------------------------------------------- check tab
function CheckTab({ report, busy, onFocus }: { report: ValidationReport | null; busy: boolean; onFocus: (id: string) => void }) {
  const [showChecks, setShowChecks] = useState(false);
  if (busy) return <div className="row"><Spinner /> Проверка схемы…</div>;
  if (!report) {
    return <Empty>Постройте схему и нажмите «Проверить». Интеллектуальный модуль проверит её по обучающим правилам,
      подсветит проблемные блоки и покажет время каждой проверки.</Empty>;
  }
  const issues = [...report.issues].sort((a, b) => (a.severity === b.severity ? 0 : a.severity === "error" ? -1 : 1));
  return (
    <div className="col" style={{ gap: 10 }}>
      <div className={`alert ${report.ok ? "ok" : "err"} row`}>
        {report.ok ? <CheckCircle2 size={18} /> : <XCircle size={18} />}
        <span className="grow">{report.ok ? "Ошибок нет" : `Ошибок: ${report.errors}`}{report.warnings ? `, предупреждений: ${report.warnings}` : ""}</span>
        <span className="faint">{fmtMs(report.elapsed_ms)} · {report.engine}</span>
      </div>
      {issues.map((issue, i) => (
        <div key={i} className={`issue ${issue.severity}`} onClick={() => issue.node_ids[0] && onFocus(issue.node_ids[0])}
          title={issue.node_ids.length ? "Показать блок на схеме" : undefined}>
          {issue.severity === "error" ? <XCircle size={16} color="var(--danger)" /> : <AlertTriangle size={16} color="var(--warning)" />}
          <div className="grow">
            <div><b>{issue.rule_id}</b> {issue.message}</div>
            {issue.hint && <div className="faint">{issue.hint}</div>}
            {issue.source === "ai" && <Badge kind="kind-ai">ИИ</Badge>}
          </div>
        </div>
      ))}
      {report.notes.length > 0 && <div className="faint">{report.notes.join("; ")}</div>}
      <button className="btn ghost sm" style={{ alignSelf: "flex-start" }} onClick={() => setShowChecks((v) => !v)}>
        {showChecks ? <ChevronDown size={14} /> : <ChevronRight size={14} />} Все проверки и время ({report.checks.length})
      </button>
      {showChecks && (
        <div>
          {report.checks.map((c) => (
            <div key={c.rule_id} className="check-row" title={c.note ?? ""}>
              {c.status === "passed" ? <CheckCircle2 size={14} color="var(--success)" /> :
                c.status === "failed" ? <XCircle size={14} color="var(--danger)" /> :
                c.status === "warning" ? <AlertTriangle size={14} color="var(--warning)" /> : <span style={{ width: 14, textAlign: "center" }}>–</span>}
              <span className="t"><span className="mono faint">{c.rule_id}</span> {c.title}{c.status === "skipped" ? <span className="faint"> (пропущено)</span> : ""}</span>
              <span className="ms">{fmtMs(c.elapsed_ms)}</span>
            </div>
          ))}
          {Object.keys(report.stats).length > 0 && (
            <div className="faint" style={{ marginTop: 8 }}>
              Блоков: {String(report.stats.blocks ?? "—")}, связей: {String(report.stats.edges ?? "—")},
              цикломатическая сложность: {String(report.stats.cyclomatic_complexity ?? "—")}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------------------- pseudocode
const KW = /(?<![\p{L}\p{N}_])(начало|конец|если|то|иначе|пока|делать|для|от|до|шаг|повторять|выбор|при|ввод|вывод|стоп|и|или|не|div|mod|истина|ложь)(?![\p{L}\p{N}_])/gu;

function highlightLine(text: string) {
  const parts: React.ReactNode[] = [];
  let last = 0;
  for (const m of text.matchAll(KW)) {
    const idx = m.index ?? 0;
    if (idx > last) parts.push(text.slice(last, idx));
    parts.push(<span key={idx} className="kw">{m[0]}</span>);
    last = idx + m[0].length;
  }
  parts.push(text.slice(last));
  return parts;
}

function PseudocodeLines({ lines, onHover }: { lines: PseudoLine[]; onHover?: (ids: string[]) => void }) {
  return (
    <div className="pseudo" onMouseLeave={() => onHover?.([])}>
      {lines.map((l) => (
        <div key={l.no} className={`line ${l.node_ids.length ? "linked" : ""}`} onMouseEnter={() => onHover?.(l.node_ids)}>
          <span className="no">{l.no}</span>
          <span>{highlightLine(l.text)}</span>
        </div>
      ))}
    </div>
  );
}

function PseudocodeView({ meta, warnings, engine, onHover }: { meta: PseudoLine[]; warnings: string[]; engine: string; onHover: (ids: string[]) => void }) {
  const [full, setFull] = useState(false);
  const toast = useToast();
  const text = meta.map((l) => l.text).join("\n");
  return (
    <div className="col" style={{ gap: 8 }}>
      <div className="row">
        <span className="faint grow">Наведите на строку — подсветится блок схемы · движок: {engine}</span>
        <button className="btn sm" onClick={() => navigator.clipboard.writeText(text).then(() => toast("Скопировано", "ok"))}>Копировать</button>
        <button className="btn sm" onClick={() => setFull(true)}><Maximize2 size={13} /> Отдельно</button>
      </div>
      {warnings.map((w, i) => <div key={i} className="alert warn">{w}</div>)}
      <div className="codebox tall"><PseudocodeLines lines={meta} onHover={onHover} /></div>
      {full && (
        <Modal title="Псевдокод" wide onClose={() => setFull(false)}>
          <div style={{ fontSize: 15 }}><PseudocodeLines lines={meta} /></div>
        </Modal>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------------------- code
function CodeResult({ meta }: { meta: NonNullable<Attempt["translation_meta"]> }) {
  const toast = useToast();
  const ext: Record<string, string> = { python: "py", cpp: "cpp", java: "java", javascript: "js" };
  const download = () => {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([meta.code], { type: "text/plain" }));
    a.download = meta.language === "java" ? "Main.java" : `main.${ext[meta.language] ?? "txt"}`;
    a.click();
  };
  return (
    <div className="col" style={{ gap: 8 }}>
      <div className={`alert ${meta.compiled ? "ok" : "err"} row`}>
        {meta.compiled ? <CheckCircle2 size={16} /> : <XCircle size={16} />}
        <span className="grow">{meta.compiled ? "Код компилируется" : "Ошибка компиляции — запуск тестов недоступен"}</span>
        <span className="faint">{meta.engine} · {fmtMs(meta.compile_ms)}</span>
      </div>
      {!meta.compiled && meta.compile_output && <pre className="codebox" style={{ color: "var(--danger)" }}>{meta.compile_output}</pre>}
      {meta.notes.map((n, i) => <div key={i} className="faint">{n}</div>)}
      <div className="row">
        <span className="faint grow">{meta.lines} строк</span>
        <button className="btn sm" onClick={() => navigator.clipboard.writeText(meta.code).then(() => toast("Скопировано", "ok"))}>Копировать</button>
        <button className="btn sm" onClick={download}>Скачать</button>
      </div>
      <CodeEditor value={meta.code} language={meta.language} readOnly maxHeight="460px" minHeight="80px" />
      {Object.keys(meta.types ?? {}).length > 0 && (
        <div className="faint">Типы: {Object.entries(meta.types).map(([k, v]) => `${k}: ${v}`).join(", ")}</div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------------------- tests
function TestReport({ report }: { report: RunReport }) {
  const [onlyFailed, setOnlyFailed] = useState(report.percent < 100);
  const [open, setOpen] = useState<number | null>(null);
  const rows = report.results.filter((r) => !onlyFailed || r.verdict !== "OK");
  if (!report.compiled) {
    return <div className="alert err"><b>Ошибка компиляции</b><pre>{report.compile_output}</pre></div>;
  }
  return (
    <div className="col" style={{ gap: 10 }}>
      <div className="row" style={{ gap: 14 }}>
        <div className="big-number" style={{ color: report.percent === 100 ? "var(--success)" : "var(--danger)" }}>{report.percent}%</div>
        <div className="col" style={{ gap: 2 }}>
          <div>Пройдено <b>{report.passed}</b> из <b>{report.total}</b></div>
          <div className="faint">Итог: <span className={`verdict ${report.verdict}`}>{report.verdict}</span> · {report.language} · {report.engine}</div>
        </div>
      </div>
      <ProgressBar value={report.total ? report.passed / report.total : 0} kind={report.percent === 100 ? "ok" : "err"} />
      <div className="stat-grid">
        <div className="stat"><div className="label">Макс. время (CPU)</div><div className="value">{fmtMs(report.max_time_ms)}</div></div>
        <div className="stat"><div className="label">Макс. память</div><div className="value">{fmtKb(report.max_memory_kb)}</div></div>
        <div className="stat"><div className="label">Всего</div><div className="value">{fmtMs(report.elapsed_ms)}</div></div>
      </div>
      <label className="row faint"><input type="checkbox" checked={onlyFailed} onChange={(e) => setOnlyFailed(e.target.checked)} /> только непройденные</label>
      <div className="table-wrap" style={{ maxHeight: 420 }}>
        <table className="table" style={{ fontSize: 12.5 }}>
          <thead><tr><th className="num">#</th><th>Вердикт</th><th className="num">Время</th><th className="num">Память</th></tr></thead>
          <tbody>
            {rows.map((r) => (
              <TestRowView key={r.idx} r={r} open={open === r.idx} onToggle={() => setOpen(open === r.idx ? null : r.idx)} />
            ))}
          </tbody>
        </table>
        {rows.length === 0 && <Empty>Все тесты пройдены</Empty>}
      </div>
    </div>
  );
}

function TestRowView({ r, open, onToggle }: { r: TestOutcome; open: boolean; onToggle: () => void }) {
  return (
    <>
      <tr className="clickable" onClick={onToggle} title={r.category}>
        <td className="num">{r.idx}</td>
        <td><span className={`verdict ${r.verdict}`}>{r.verdict}</span> <span className="faint">{r.verdict_title}</span></td>
        <td className="num">{fmtMs(r.time_ms)}</td>
        <td className="num">{fmtKb(r.memory_kb)}</td>
      </tr>
      {open && (
        <tr>
          <td colSpan={4}>
            <div className="col" style={{ gap: 6 }}>
              {r.category && <div className="faint">{r.category} · реальное время {fmtMs(r.wall_ms)}</div>}
              {r.message && <div className="alert err" style={{ whiteSpace: "pre-wrap" }}>{r.message}</div>}
              <div className="faint">Ввод</div><pre className="codebox">{r.input_preview}</pre>
              <div className="grid-2" style={{ gap: 8 }}>
                <div><div className="faint">Ожидалось</div><pre className="codebox">{r.expected_preview}</pre></div>
                <div><div className="faint">Получено</div><pre className="codebox">{r.actual_preview}</pre></div>
              </div>
            </div>
          </td>
        </tr>
      )}
    </>
  );
}
