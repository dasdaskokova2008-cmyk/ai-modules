import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { PenTool, Plus, RefreshCw } from "lucide-react";
import { api } from "../api";
import type { TaskSummary } from "../types";
import { Empty, Spinner, TestsStatusBadge, fmtDate } from "../components/ui";

const LANG_TITLES: Record<string, string> = { python: "Python", cpp: "C++", java: "Java", javascript: "JavaScript" };

export function TasksPage() {
  const [tasks, setTasks] = useState<TaskSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const navigate = useNavigate();

  const load = () => {
    setError(null);
    api.tasks().then(setTasks).catch((e) => setError(e.message));
  };
  useEffect(() => {
    load();
    const timer = window.setInterval(() => {
      // refresh while some tests are being generated
      setTasks((current) => {
        if (current?.some((t) => t.tests_status === "generating")) api.tasks().then(setTasks).catch(() => undefined);
        return current;
      });
    }, 2000);
    return () => window.clearInterval(timer);
  }, []);

  return (
    <div className="page">
      <div className="page-head">
        <h1>Банк задач</h1>
        <span className="faint">{tasks ? `${tasks.length} задач` : ""}</span>
        <span className="spacer" />
        <button className="btn ghost" onClick={load} title="Обновить"><RefreshCw size={16} /></button>
        <Link to="/tasks/new" className="btn primary"><Plus size={16} /> Добавить задачу</Link>
      </div>
      {error && <div className="alert err">{error}</div>}
      {!tasks && !error && <div className="row"><Spinner /> Загрузка…</div>}
      {tasks && tasks.length === 0 && (
        <div className="card"><Empty>
          В банке пока нет задач. <Link to="/tasks/new">Добавьте первую</Link>: условие и эталонное решение — тесты
          сгенерируются автоматически.
        </Empty></div>
      )}
      {tasks && tasks.length > 0 && (
        <div className="table-wrap card">
          <table className="table">
            <thead>
              <tr>
                <th className="num" style={{ width: 60 }}>№</th>
                <th>Название</th>
                <th className="hide-sm">Эталон</th>
                <th>Тесты</th>
                <th className="hide-sm">Обновлена</th>
                <th style={{ width: 120 }} />
              </tr>
            </thead>
            <tbody>
              {tasks.map((t) => (
                <tr key={t.id} className="clickable" onClick={() => navigate(`/tasks/${t.id}`)}>
                  <td className="num"><b>{t.number}</b></td>
                  <td>{t.title}</td>
                  <td className="muted hide-sm">{LANG_TITLES[t.reference_language] ?? t.reference_language}</td>
                  <td><TestsStatusBadge status={t.tests_status} count={t.tests_count} /></td>
                  <td className="faint hide-sm">{fmtDate(t.updated_at)}</td>
                  <td onClick={(e) => e.stopPropagation()}>
                    <Link to={`/practice/${t.id}`} className="btn sm"><PenTool size={14} /> Решать</Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
