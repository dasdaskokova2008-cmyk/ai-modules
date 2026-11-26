import { useEffect, useRef, useState } from "react";
import { Check, ChevronDown, ChevronRight, Circle, X } from "lucide-react";
import type { Job } from "../types";
import { api } from "../api";
import { ProgressBar, Spinner, fmtMs } from "./ui";

/** Explicit visualisation of a background job: stages with timings, progress bar and log. */
export function JobProgress({ job, showLogs = true }: { job: Job; showLogs?: boolean }) {
  const [logsOpen, setLogsOpen] = useState(true);
  const logRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (logRef.current) logRef.current.scrollTop = logRef.current.scrollHeight;
  }, [job.logs.length]);

  const running = job.status === "queued" || job.status === "running";
  const barKind = job.status === "failed" ? "err" : job.status === "done" ? "ok" : "";

  return (
    <div className="col" style={{ gap: 12 }}>
      <div className="row">
        {running ? <Spinner /> : job.status === "done" ? <Check size={16} color="var(--success)" /> : <X size={16} color="var(--danger)" />}
        <strong className="grow">{job.title}</strong>
        <span className="faint">{fmtMs(job.elapsed_ms)}</span>
        {running && (
          <button className="btn sm" onClick={() => api.cancelJob(job.id)}>Отменить</button>
        )}
      </div>
      <div className="col" style={{ gap: 4 }}>
        <ProgressBar value={job.status === "done" ? 1 : job.progress} kind={barKind} />
        {running && job.message && <div className="faint">{job.message}</div>}
      </div>
      {job.stages.length > 0 && (
        <div className="stages">
          {job.stages.map((s) => (
            <div key={s.id} className={`stage ${s.status}`}>
              <span className="icon">
                {s.status === "running" ? <Spinner /> :
                  s.status === "done" ? <Check size={16} color="var(--success)" /> :
                  s.status === "failed" ? <X size={16} color="var(--danger)" /> :
                  <Circle size={10} color="var(--text-3)" />}
              </span>
              <span className="title">
                {s.title}
                {s.detail && <span className="faint"> — {s.detail}</span>}
              </span>
              <span className="time">{s.elapsed_ms !== null ? fmtMs(s.elapsed_ms) : ""}</span>
            </div>
          ))}
        </div>
      )}
      {job.status === "failed" && job.error && <div className="alert err" style={{ whiteSpace: "pre-wrap" }}>{job.error}</div>}
      {showLogs && job.logs.length > 0 && (
        <div className="col" style={{ gap: 4 }}>
          <button className="btn ghost sm" style={{ alignSelf: "flex-start" }} onClick={() => setLogsOpen((v) => !v)}>
            {logsOpen ? <ChevronDown size={14} /> : <ChevronRight size={14} />} Журнал ({job.logs.length})
          </button>
          {logsOpen && (
            <div className="logbox" ref={logRef}>
              {job.logs.map((l, i) => (
                <div key={i} className={l.level}>
                  <span className="faint">{l.t.toFixed(1)}s </span>
                  <span style={{ whiteSpace: "pre-wrap" }}>{l.message}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
