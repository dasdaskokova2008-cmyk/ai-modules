import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import type { Job, JobLog } from "../types";

/** Polls a background job until it finishes; accumulates logs incrementally. */
export function useJob<R = unknown>(jobId: string | null, onFinish?: (job: Job<R>) => void) {
  const [job, setJob] = useState<Job<R> | null>(null);
  const [error, setError] = useState<string | null>(null);
  const logs = useRef<JobLog[]>([]);
  const finishRef = useRef(onFinish);
  finishRef.current = onFinish;

  useEffect(() => {
    if (!jobId) {
      setJob(null);
      return;
    }
    let stopped = false;
    let timer: number | undefined;
    logs.current = [];
    setError(null);
    const tick = async () => {
      try {
        const next = await api.job<R>(jobId, logs.current.length);
        if (stopped) return;
        logs.current = [...logs.current, ...next.logs];
        const merged = { ...next, logs: logs.current };
        setJob(merged);
        if (next.status === "done" || next.status === "failed" || next.status === "cancelled") {
          finishRef.current?.(merged);
          return;
        }
      } catch (e) {
        if (stopped) return;
        setError(e instanceof Error ? e.message : String(e));
        return;
      }
      timer = window.setTimeout(tick, 400);
    };
    tick();
    return () => {
      stopped = true;
      if (timer) window.clearTimeout(timer);
    };
  }, [jobId]);

  return { job, error, running: !!job && (job.status === "queued" || job.status === "running") };
}
