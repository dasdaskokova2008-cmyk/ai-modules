import { lazy, Suspense, useEffect, useState } from "react";
import { NavLink, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { BookOpen, Boxes, Cpu, LibraryBig, Menu, PenTool, X } from "lucide-react";
import { Spinner } from "./components/ui";

// pages are loaded on demand: the flowchart editor and CodeMirror are only fetched where needed
const TasksPage = lazy(() => import("./pages/TasksPage").then((m) => ({ default: m.TasksPage })));
const TaskEditPage = lazy(() => import("./pages/TaskEditPage").then((m) => ({ default: m.TaskEditPage })));
const TaskViewPage = lazy(() => import("./pages/TaskViewPage").then((m) => ({ default: m.TaskViewPage })));
const PracticePage = lazy(() => import("./pages/PracticePage").then((m) => ({ default: m.PracticePage })));
const ModulesPage = lazy(() => import("./pages/ModulesPage").then((m) => ({ default: m.ModulesPage })));
const ProvidersPage = lazy(() => import("./pages/ProvidersPage").then((m) => ({ default: m.ProvidersPage })));
const HelpPage = lazy(() => import("./pages/HelpPage").then((m) => ({ default: m.HelpPage })));

export function App() {
  const [menuOpen, setMenuOpen] = useState(false);
  const location = useLocation();
  useEffect(() => setMenuOpen(false), [location.pathname]);
  return (
    <div className="app">
      <header className="topbar">
        <NavLink to="/practice" className="brand">
          <img src="/favicon.svg" width={24} height={24} alt="" />
          <span className="brand-text">Тренажёр блок-схем</span>
        </NavLink>
        <nav className={`nav ${menuOpen ? "open" : ""}`}>
          <NavLink to="/tasks"><LibraryBig size={16} /> Банк задач</NavLink>
          <NavLink to="/practice"><PenTool size={16} /> Практика</NavLink>
          <NavLink to="/modules"><Boxes size={16} /> Модули</NavLink>
          <NavLink to="/providers"><Cpu size={16} /> ИИ-провайдеры</NavLink>
          <NavLink to="/help"><BookOpen size={16} /> Справка</NavLink>
        </nav>
        <span className="spacer" />
        <button className="btn ghost icon burger" aria-label="Меню" aria-expanded={menuOpen} onClick={() => setMenuOpen((v) => !v)}>
          {menuOpen ? <X size={20} /> : <Menu size={20} />}
        </button>
      </header>
      <main className="main">
        <Suspense fallback={<div className="page"><div className="row"><Spinner /> Загрузка…</div></div>}>
        <Routes>
          <Route path="/" element={<Navigate to="/practice" replace />} />
          <Route path="/tasks" element={<TasksPage />} />
          <Route path="/tasks/new" element={<TaskEditPage />} />
          <Route path="/tasks/:id" element={<TaskViewPage />} />
          <Route path="/tasks/:id/edit" element={<TaskEditPage />} />
          <Route path="/practice" element={<PracticePage />} />
          <Route path="/practice/:taskId" element={<PracticePage />} />
          <Route path="/modules" element={<ModulesPage />} />
          <Route path="/modules/:moduleId" element={<ModulesPage />} />
          <Route path="/providers" element={<ProvidersPage />} />
          <Route path="/help" element={<HelpPage />} />
          <Route path="*" element={<Navigate to="/practice" replace />} />
        </Routes>
        </Suspense>
      </main>
    </div>
  );
}
