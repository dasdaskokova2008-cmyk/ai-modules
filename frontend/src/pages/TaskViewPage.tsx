import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { ArrowLeft, Pencil, PenTool, Plus, RefreshCw, Sparkles, Trash2 } from "lucide-react";
import { api } from "../api";
import type { Task, TestRow } from "../types";
import { CodeEditor } from "../components/CodeEditor";
import { EnginePicker } from "../components/EnginePicker";
import { JobProgress } from "../components/JobProgress";
import { useJob } from "../components/useJob";
import { Empty, Field, Modal, Spinner, TestsStatusBadge, fmtMs, useToast } from "../components/ui";

export function TaskViewPage() {
  const { id } = useParams();
  const taskId = Number(id);
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const toast = useToast();
  const [task, setTask] = useState<Task | null>(null);
  const [tests, setTests] = useState<TestRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [jobId, setJobId] = useState<string | null>(params.get("job"));
  const [engine, setEngine] = useState("hypothesis");
  const [providerId, setProviderId] = useState<number | null>(null);
  const [count, setCount] = useState(100);
  const [viewTest, setViewTest] = useState<TestRow | null>(null);
  const [adding, setAdding] = useState(false);

  const reload = useCallback(() => {
    api.task(taskId).then((t) => {
      setTask(t);
      if (t.tests_status === "generating" && t.tests_meta?.job_id && !jobId) setJobId(t.tests_meta.job_id);
    }).catch((e) => setError(e.message));
    api.tests(taskId).then(setTests).catch(() => setTests([]));
  }, [taskId, jobId]);

  useEffect(() => { reload(); }, [taskId]); // eslint-disable-line react-hooks/exhaustive-deps

  const { job } = useJob(jobId, (finished) => {
    reload();
    if (finished.status === "done") toast("Тесты сгенерированы и сохранены", "ok");
    if (params.get("job")) setParams({}, { replace: true });
  });

  const regenerate = async () => {
    try {
      const { job_id } = await api.generateTests(taskId, { engine, provider_id: providerId, spec_engine: "heuristic", count });
      setJobId(job_id);
      setTask((t) => (t ? { ...t, tests_status: "generating" } : t));
    } catch (e) {
      toast(e instanceof Error ? e.message : String(e), "err");
    }
  };

  const remove = async () => {
    if (!window.confirm(`Удалить задачу №${taskId} вместе с тестами и попытками?`)) return;
    await api.deleteTask(taskId);
    navigate("/tasks");
  };

  const openTest = async (row: TestRow) => {
    const full = (await api.tests(taskId, true)).find((t) => t.id === row.id);
    setViewTest(full ?? row);
  };

  if (error) return <div className="page"><div className="alert err">{error}</div></div>;
  if (!task) return <div className="page"><div className="row"><Spinner /> Загрузка…</div></div>;

  const meta = task.tests_meta;
  const byCategory = (meta?.stats?.by_category ?? {}) as Record<string, number>;
  const generating = task.tests_status === "generating" || (job && (job.status === "running" || job.status === "queued"));

  return (
    <div className="page">
      <div className="page-head">
        <Link to="/tasks" className="btn ghost"><ArrowLeft size={16} /></Link>
        <h1>№{task.number}. {task.title}</h1>
        <TestsStatusBadge status={task.tests_status} count={task.tests_count} />
        <span className="spacer" />
        <Link to={`/tasks/${taskId}/edit`} className="btn"><Pencil size={15} /> Изменить</Link>
        <Link to={`/practice/${taskId}`} className="btn primary"><PenTool size={15} /> Решать</Link>
        <button className="btn danger icon" title="Удалить задачу" onClick={remove}><Trash2 size={16} /></button>
      </div>

      <div className="grid-2">
        <div className="stack">
          <div className="card"><div className="card-head"><h3>Условие</h3></div>
            <div className="card-body statement">{task.statement}</div></div>
          <div className="card"><div className="card-head"><h3>Эталонное решение</h3>
            <span className="spacer" /><span className="faint">{task.reference_language} · {task.time_limit_ms} мс · {task.memory_limit_mb} МБ</span></div>
            <div className="card-body"><CodeEditor value={task.reference_code} language={task.reference_language} readOnly maxHeight="300px" minHeight="60px" /></div></div>
          <div className="card"><div className="card-head"><h3>Формат входных данных</h3><span className="spacer" />
            {task.input_spec_source && <span className="faint">источник: {task.input_spec_source}</span>}</div>
            <div className="card-body">
              {task.input_spec ? <pre className="codebox">{task.input_spec}</pre> : <span className="muted">не задан — определится при генерации</span>}
            </div></div>
        </div>

        <div className="stack">
          <div className="card">
            <div className="card-head"><h3>Генерация тестов</h3></div>
            <div className="card-body stack">
              {job && <JobProgress job={job} />}
              {!job && meta?.stats && (
                <div className="col">
                  <div className="row wrap">
                    <span className="badge ok">{task.tests_count} тестов</span>
                    <span className="faint">генератор: {meta.engine}{meta.provider ? ` (${meta.provider})` : ""} · формат: {meta.spec_engine}
                      · {fmtMs(Number(meta.stats.elapsed_ms))}</span>
                  </div>
                  {Object.keys(byCategory).length > 0 && (
                    <table className="table" style={{ fontSize: 13 }}>
                      <tbody>
                        {Object.entries(byCategory).map(([cat, n]) => (
                          <tr key={cat}><td>{cat}</td><td className="num">{n}</td></tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                  {meta.warnings?.map((w, i) => <div key={i} className="alert warn">{w}</div>)}
                </div>
              )}
              {task.tests_status === "outdated" && <div className="alert warn">Условие или эталон изменились — перегенерируйте тесты.</div>}
              <div className="row wrap" style={{ gap: 8 }}>
                <EnginePicker moduleId="test_generator" engine={engine} onEngine={setEngine} providerId={providerId} onProvider={setProviderId} />
                <input type="number" min={1} max={500} value={count} onChange={(e) => setCount(Number(e.target.value))} style={{ width: 80 }} title="Количество тестов" />
                <button className="btn primary" disabled={!!generating} onClick={regenerate}>
                  {generating ? <Spinner /> : task.tests_count ? <RefreshCw size={15} /> : <Sparkles size={15} />}
                  {task.tests_count ? "Перегенерировать" : "Сгенерировать"}
                </button>
              </div>
            </div>
          </div>

          <div className="card">
            <div className="card-head"><h3>Тесты</h3><span className="faint">{tests?.length ?? 0}</span><span className="spacer" />
              <button className="btn sm" onClick={() => setAdding(true)}><Plus size={14} /> Добавить вручную</button></div>
            {tests === null ? <div className="card-body"><Spinner /></div> : tests.length === 0 ? <Empty>Тестов пока нет</Empty> : (
              <div style={{ maxHeight: 520, overflow: "auto" }}>
                <table className="table">
                  <thead><tr><th className="num">#</th><th>Категория</th><th>Ввод</th><th>Ответ</th></tr></thead>
                  <tbody>
                    {tests.map((t) => (
                      <tr key={t.id} className="clickable" onClick={() => openTest(t)} title={t.description}>
                        <td className="num">{t.idx}</td>
                        <td style={{ maxWidth: 150 }}><div>{t.category}</div><div className="faint">{t.description}</div></td>
                        <td><pre className="mono" style={{ maxHeight: 60, overflow: "hidden" }}>{t.input.slice(0, 120)}</pre></td>
                        <td><pre className="mono" style={{ maxHeight: 60, overflow: "hidden" }}>{t.expected.slice(0, 60)}</pre></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      </div>

      {viewTest && (
        <Modal title={`Тест №${viewTest.idx} · ${viewTest.category}`} onClose={() => setViewTest(null)}
          actions={<button className="btn danger sm" onClick={async () => {
            await api.deleteTest(taskId, viewTest.id);
            setViewTest(null);
            reload();
          }}><Trash2 size={14} /> Удалить тест</button>}>
          {viewTest.description && <p className="muted">{viewTest.description}</p>}
          <div className="grid-2">
            <Field label={`Входные данные (${viewTest.input_size} симв.)`}><pre className="codebox">{viewTest.input}</pre></Field>
            <Field label="Ожидаемый вывод"><pre className="codebox">{viewTest.expected}</pre></Field>
          </div>
        </Modal>
      )}
      {adding && <AddTestModal taskId={taskId} onClose={() => setAdding(false)} onAdded={() => { setAdding(false); reload(); }} />}
    </div>
  );
}

function AddTestModal({ taskId, onClose, onAdded }: { taskId: number; onClose: () => void; onAdded: () => void }) {
  const [input, setInput] = useState("");
  const [expected, setExpected] = useState("");
  const [description, setDescription] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const toast = useToast();
  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      const res = await api.addTest(taskId, input, expected.trim() ? expected : undefined, description);
      toast(`Тест добавлен, ожидаемый вывод: ${res.expected.trim().slice(0, 40)}`, "ok");
      onAdded();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal title="Новый тест" onClose={onClose}>
      <div className="stack">
        <Field label="Входные данные"><textarea className="mono" rows={5} value={input} onChange={(e) => setInput(e.target.value)} /></Field>
        <Field label="Ожидаемый вывод" hint="Оставьте пустым — ответ вычислит эталонное решение">
          <textarea className="mono" rows={3} value={expected} onChange={(e) => setExpected(e.target.value)} />
        </Field>
        <Field label="Описание"><input value={description} onChange={(e) => setDescription(e.target.value)} /></Field>
        {error && <div className="alert err">{error}</div>}
        <div className="row"><span className="grow" /><button className="btn primary" disabled={busy || !input.trim()} onClick={submit}>
          {busy ? <Spinner /> : <Plus size={15} />} Добавить</button></div>
      </div>
    </Modal>
  );
}
