import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ArrowLeft, Save, Sparkles, Wand2 } from "lucide-react";
import { api, ApiError } from "../api";
import { CodeEditor } from "../components/CodeEditor";
import { EnginePicker } from "../components/EnginePicker";
import { Field, Spinner, useToast } from "../components/ui";

const SPEC_HINT = "Одна строка спецификации — одна строка ввода. Пример:\nn: int [1..10^5]\na: int[n] [-10^9..10^9]";

export function TaskEditPage() {
  const { id } = useParams();
  const editing = id !== undefined;
  const navigate = useNavigate();
  const toast = useToast();

  const [title, setTitle] = useState("");
  const [statement, setStatement] = useState("");
  const [code, setCode] = useState("");
  const [language, setLanguage] = useState("python");
  const [spec, setSpec] = useState("");
  const [timeLimit, setTimeLimit] = useState(2000);
  const [memoryLimit, setMemoryLimit] = useState(256);
  const [number, setNumber] = useState("");
  const [specState, setSpecState] = useState<{ ok: boolean; error?: string } | null>(null);
  const [inferring, setInferring] = useState(false);
  const [specEngine, setSpecEngine] = useState("heuristic");
  const [specProvider, setSpecProvider] = useState<number | null>(null);
  const [genEngine, setGenEngine] = useState("hypothesis");
  const [genProvider, setGenProvider] = useState<number | null>(null);
  const [count, setCount] = useState(100);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [loaded, setLoaded] = useState(!editing);

  useEffect(() => {
    if (!editing) return;
    api.task(Number(id)).then((t) => {
      setTitle(t.title);
      setStatement(t.statement);
      setCode(t.reference_code);
      setLanguage(t.reference_language);
      setSpec(t.input_spec ?? "");
      setTimeLimit(t.time_limit_ms);
      setMemoryLimit(t.memory_limit_mb);
      setLoaded(true);
    }).catch((e) => setError(e.message));
  }, [editing, id]);

  // live validation of the spec
  useEffect(() => {
    if (!spec.trim()) {
      setSpecState(null);
      return;
    }
    const timer = window.setTimeout(() => {
      api.validateSpec(spec).then(setSpecState).catch(() => setSpecState(null));
    }, 400);
    return () => window.clearTimeout(timer);
  }, [spec]);

  const infer = async () => {
    if (!statement.trim() || !code.trim()) {
      toast("Сначала заполните условие и эталонное решение", "err");
      return;
    }
    setInferring(true);
    try {
      const res = await api.inferSpecDraft({ statement, reference_code: code, reference_language: language, engine: specEngine, provider_id: specProvider });
      setSpec(res.spec);
      toast(`Формат определён (уверенность ${Math.round(res.confidence * 100)}%)${res.notes.length ? ": " + res.notes[0] : ""}`, "ok");
    } catch (e) {
      toast(e instanceof Error ? e.message : String(e), "err");
    } finally {
      setInferring(false);
    }
  };

  const save = useCallback(async (generate: boolean) => {
    setError(null);
    if (!title.trim() || !statement.trim() || !code.trim()) {
      setError("Заполните название, условие и эталонное решение");
      return;
    }
    if (specState && !specState.ok) {
      setError("Исправьте ошибку в спецификации входных данных или очистите поле");
      return;
    }
    setSaving(true);
    const payload = {
      title, statement, reference_code: code, reference_language: language, input_spec: spec.trim() || null,
      time_limit_ms: timeLimit, memory_limit_mb: memoryLimit,
      ...(editing ? {} : { number: number ? Number(number) : null }),
    };
    try {
      const task = editing ? await api.updateTask(Number(id), payload) : await api.createTask(payload);
      if (generate) {
        const { job_id } = await api.generateTests(task.id, {
          engine: genEngine, provider_id: genProvider, spec_engine: specEngine, count,
        });
        navigate(`/tasks/${task.id}?job=${job_id}`);
      } else {
        toast("Задача сохранена", "ok");
        navigate(`/tasks/${task.id}`);
      }
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  }, [title, statement, code, language, spec, timeLimit, memoryLimit, number, editing, id, genEngine, genProvider, specEngine, count, specState, navigate, toast]);

  if (!loaded) return <div className="page"><div className="row"><Spinner /> Загрузка…</div></div>;

  return (
    <div className="page">
      <div className="page-head">
        <Link to={editing ? `/tasks/${id}` : "/tasks"} className="btn ghost"><ArrowLeft size={16} /></Link>
        <h1>{editing ? `Задача №${id}: редактирование` : "Новая задача"}</h1>
      </div>
      <div className="stack">
        <div className="card"><div className="card-body stack">
          <div className="row wrap" style={{ gap: 16, alignItems: "flex-start" }}>
            <div className="grow">
              <Field label="Название">
                <input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Например: Сумма чисел от 1 до n" />
              </Field>
            </div>
            {!editing && (
              <div style={{ width: 140 }}>
                <Field label="Номер в банке" hint="пусто — следующий">
                  <input type="number" min={1} value={number} onChange={(e) => setNumber(e.target.value)} />
                </Field>
              </div>
            )}
          </div>
          <Field label="Условие задачи" hint="Укажите формат входных данных и ограничения (например «1 ≤ n ≤ 10^5») — их используют генераторы тестов">
            <textarea rows={7} value={statement} onChange={(e) => setStatement(e.target.value)}
              placeholder="Дано натуральное n (1 ≤ n ≤ 10^5) и n целых чисел… Выведите…" />
          </Field>
          <div className="row wrap" style={{ gap: 16, alignItems: "flex-end" }}>
            <Field label="Язык эталона">
              <select value={language} onChange={(e) => setLanguage(e.target.value)}>
                <option value="python">Python 3</option>
                <option value="cpp">C++ 17</option>
                <option value="java">Java</option>
                <option value="javascript">JavaScript (Node.js)</option>
              </select>
            </Field>
            <Field label="Лимит времени, мс"><input type="number" min={100} max={20000} value={timeLimit} onChange={(e) => setTimeLimit(Number(e.target.value))} /></Field>
            <Field label="Лимит памяти, МБ"><input type="number" min={16} max={2048} value={memoryLimit} onChange={(e) => setMemoryLimit(Number(e.target.value))} /></Field>
          </div>
          <Field label="Эталонное решение" hint="Читает данные из стандартного ввода и печатает ответ. Ожидаемые ответы тестов вычисляются запуском этого кода.">
            <CodeEditor value={code} onChange={setCode} language={language} minHeight="180px" />
          </Field>
        </div></div>

        <div className="card">
          <div className="card-head"><h3>Формат входных данных</h3><span className="spacer" />
            <EnginePicker moduleId="spec_analyzer" engine={specEngine} onEngine={setSpecEngine} providerId={specProvider} onProvider={setSpecProvider} />
            <button className="btn" onClick={infer} disabled={inferring}>{inferring ? <Spinner /> : <Wand2 size={16} />} Определить автоматически</button>
          </div>
          <div className="card-body">
            <Field label="Спецификация (InputSpec)" hint={<>Необязательно: если оставить пустым, формат определится при генерации тестов. <Link to="/help#spec">Справка по формату</Link></>}
              error={specState && !specState.ok ? specState.error : undefined}>
              <textarea className="mono" rows={4} value={spec} onChange={(e) => setSpec(e.target.value)} placeholder={SPEC_HINT} />
            </Field>
            {specState?.ok && <div className="faint" style={{ color: "var(--success)", marginTop: 4 }}>✓ спецификация корректна</div>}
          </div>
        </div>

        <div className="card">
          <div className="card-head"><h3>Генерация тестов</h3></div>
          <div className="card-body row wrap" style={{ gap: 16 }}>
            <EnginePicker moduleId="test_generator" label="Генератор:" engine={genEngine} onEngine={setGenEngine} providerId={genProvider} onProvider={setGenProvider} />
            <div className="row"><span className="faint">Количество:</span>
              <input type="number" min={1} max={500} value={count} onChange={(e) => setCount(Number(e.target.value))} style={{ width: 90 }} />
            </div>
          </div>
        </div>

        {error && <div className="alert err">{error}</div>}
        <div className="row wrap">
          <span className="grow" />
          <button className="btn lg" onClick={() => save(false)} disabled={saving}><Save size={16} /> Сохранить</button>
          <button className="btn lg primary" onClick={() => save(true)} disabled={saving}>
            {saving ? <Spinner /> : <Sparkles size={16} />} Сохранить и сгенерировать тесты
          </button>
        </div>
      </div>
    </div>
  );
}
