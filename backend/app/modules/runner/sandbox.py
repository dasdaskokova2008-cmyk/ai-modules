"""Process execution with limits and contest-style measurements (standard library only).

* wall-clock limit enforced by a timer that kills the whole process group;
* CPU-time limit via RLIMIT_CPU; address space via RLIMIT_AS (Linux, non-VM languages);
* peak memory (max RSS) and CPU time come from `os.wait4` rusage of exactly this child;
* stdout/stderr are captured by reader threads with a size cap.

Programs are started through `aim-launcher` (launcher.c, compiled on first use): on Linux a process
forked directly from the big Python server inherits the server's RSS high-water mark, so peak memory
would be reported as ~100 MB for any program. The launcher is small, sets the limits, forks the
program and reports the program's own rusage. Without a C compiler we fall back to direct spawning.

This file must stay importable without the rest of the app: the Docker harness uses it too.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

try:
    import resource
except ImportError:  # pragma: no cover - Windows
    resource = None  # type: ignore

OUTPUT_LIMIT = 8 * 1024 * 1024
FILE_SIZE_LIMIT = 32 * 1024 * 1024


@dataclass
class ExecResult:
    exit_code: Optional[int]
    signal: Optional[int]
    stdout: str
    stderr: str
    wall_ms: float
    cpu_ms: float
    max_rss_kb: int
    timed_out: bool
    output_truncated: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


def child_env(workdir: str) -> Dict[str, str]:
    env = {"HOME": workdir, "TMPDIR": workdir, "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8",
           "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONHASHSEED": "0"}
    for key in ("PATH", "JAVA_HOME", "SYSTEMROOT"):
        if os.environ.get(key):
            env[key] = os.environ[key]
    return env


def _preexec(cpu_seconds: float, memory_bytes: Optional[int]):
    def apply() -> None:  # runs in the child between fork and exec
        if resource is None:
            return
        cpu = max(1, int(cpu_seconds + 0.999))
        try:
            resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu + 1))
        except (ValueError, OSError):
            pass
        try:
            resource.setrlimit(resource.RLIMIT_FSIZE, (FILE_SIZE_LIMIT, FILE_SIZE_LIMIT))
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        except (ValueError, OSError):
            pass
        if memory_bytes and sys.platform.startswith("linux"):
            try:
                resource.setrlimit(resource.RLIMIT_AS, (memory_bytes, memory_bytes))
            except (ValueError, OSError):
                pass
        nproc = os.environ.get("RUNNER_NPROC")
        if nproc and hasattr(resource, "RLIMIT_NPROC"):
            try:
                resource.setrlimit(resource.RLIMIT_NPROC, (int(nproc), int(nproc)))
            except (ValueError, OSError):
                pass

    return apply


_launcher_lock = threading.Lock()
_launcher_state: Dict[str, Optional[str]] = {}


def launcher_path() -> Optional[str]:
    """Path of the compiled launcher (AIM_LAUNCHER overrides; AIM_LAUNCHER=0 disables)."""
    env = os.environ.get("AIM_LAUNCHER")
    if env == "0":
        return None
    if env and os.access(env, os.X_OK):
        return env
    with _launcher_lock:
        if "path" in _launcher_state:
            return _launcher_state["path"]
        _launcher_state["path"] = None
        src = Path(__file__).with_name("launcher.c")
        if not src.is_file():
            return None
        digest = hashlib.sha1(src.read_bytes()).hexdigest()[:10]
        cache = Path(os.environ.get("DATA_DIR") or tempfile.gettempdir()) / "bin"
        target = cache / f"aim-launcher-{digest}"
        if not (target.is_file() and os.access(target, os.X_OK)):
            cache.mkdir(parents=True, exist_ok=True)
            for cc in ("cc", "gcc", "clang"):
                if not shutil.which(cc):
                    continue
                tmp = target.with_name(f"{target.name}.{os.getpid()}.tmp")
                res = subprocess.run([cc, "-O2", "-o", str(tmp), str(src)], capture_output=True)
                if res.returncode == 0:
                    os.replace(tmp, target)
                    break
            else:
                return None
            if not target.is_file():
                return None
        _launcher_state["path"] = str(target)
        return _launcher_state["path"]


def _read_report(fd: int) -> Optional[Tuple[int, int, int, int, int]]:
    chunks = []
    try:
        while True:
            chunk = os.read(fd, 256)
            if not chunk:
                break
            chunks.append(chunk)
    finally:
        os.close(fd)
    parts = b"".join(chunks).split()
    if len(parts) != 5:
        return None
    try:
        code, sig, user_ms, sys_ms, rss = (int(x) for x in parts)
    except ValueError:
        return None
    return code, sig, user_ms, sys_ms, rss


def _reader(stream, sink: list, limit: int, flag: list) -> None:
    total = 0
    while True:
        chunk = stream.read(65536)
        if not chunk:
            break
        if total < limit:
            sink.append(chunk[: limit - total])
        if total + len(chunk) > limit:  # also when the chunk that crosses the limit is the last one
            flag[0] = True
        total += len(chunk)
    stream.close()


def _writer(stream, data: bytes) -> None:
    try:
        stream.write(data)
    except (BrokenPipeError, OSError):
        pass
    finally:
        try:
            stream.close()
        except OSError:
            pass


def execute(
    cmd: List[str],
    cwd: str,
    stdin_data: str = "",
    time_limit_ms: int = 2000,
    memory_limit_mb: Optional[int] = 256,
    limit_address_space: bool = True,
    wall_factor: float = 3.0,
    output_limit: int = OUTPUT_LIMIT,
    env: Optional[Dict[str, str]] = None,
) -> ExecResult:
    """Run one process and measure it. Never raises for program failures."""
    cpu_seconds = time_limit_ms / 1000.0
    wall_limit = cpu_seconds * wall_factor + 1.0
    mem_bytes = memory_limit_mb * 1024 * 1024 + 64 * 1024 * 1024 if (memory_limit_mb and limit_address_space) else None
    launcher = launcher_path() if os.name == "posix" else None
    report_r: Optional[int] = None
    report_w: Optional[int] = None
    popen_kwargs: Dict = {}
    if launcher:
        report_r, report_w = os.pipe()
        nproc = os.environ.get("RUNNER_NPROC") or "0"
        full_cmd = [launcher, str(max(1, int(cpu_seconds + 0.999))), str(mem_bytes or 0), str(FILE_SIZE_LIMIT),
                    nproc, str(report_w), "--"] + list(cmd)
        popen_kwargs["pass_fds"] = (report_w,)
    else:
        full_cmd = list(cmd)
        popen_kwargs["preexec_fn"] = _preexec(cpu_seconds, mem_bytes) if os.name == "posix" else None
    started = time.perf_counter()
    try:
        proc = subprocess.Popen(
            full_cmd, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            start_new_session=True, env=env if env is not None else child_env(cwd), **popen_kwargs,
        )
    except OSError as exc:
        for fd in (report_r, report_w):
            if fd is not None:
                os.close(fd)
        return ExecResult(None, None, "", f"Не удалось запустить {cmd[0]}: {exc}", 0, 0, 0, False)
    if report_w is not None:
        os.close(report_w)

    out_chunks: list = []
    err_chunks: list = []
    truncated = [False]
    threads = [
        threading.Thread(target=_writer, args=(proc.stdin, stdin_data.encode("utf-8")), daemon=True),
        threading.Thread(target=_reader, args=(proc.stdout, out_chunks, output_limit, truncated), daemon=True),
        threading.Thread(target=_reader, args=(proc.stderr, err_chunks, 64 * 1024, [False]), daemon=True),
    ]
    for t in threads:
        t.start()

    timed_out = [False]

    def kill() -> None:
        timed_out[0] = True
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError):
            pass

    timer = threading.Timer(wall_limit, kill)
    timer.start()
    try:
        _, status, usage = os.wait4(proc.pid, 0)
    finally:
        timer.cancel()
    wall_ms = (time.perf_counter() - started) * 1000
    # make sure no grandchildren keep the pipes open
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        pass
    for t in threads:
        t.join(timeout=2)

    exit_code: Optional[int] = None
    sig: Optional[int] = None
    if os.WIFEXITED(status):
        exit_code = os.WEXITSTATUS(status)
    elif os.WIFSIGNALED(status):
        sig = os.WTERMSIG(status)
    proc.returncode = exit_code if exit_code is not None else -(sig or 1)

    report = _read_report(report_r) if report_r is not None else None
    if report is not None:  # the program's own figures, measured by the launcher
        code, rsig, user_ms, sys_ms, rss_kb = report
        exit_code = code if code >= 0 else None
        sig = rsig or None
        cpu_ms = float(user_ms + sys_ms)
    elif launcher:  # launcher was killed (time limit) — no reliable figures
        rss_kb = 0
        cpu_ms = (usage.ru_utime + usage.ru_stime) * 1000
    else:
        rss = usage.ru_maxrss
        rss_kb = int(rss / 1024) if sys.platform == "darwin" else int(rss)
        cpu_ms = (usage.ru_utime + usage.ru_stime) * 1000
    if sig == signal.SIGXCPU:
        timed_out[0] = True
    return ExecResult(
        exit_code=exit_code, signal=sig,
        stdout=b"".join(out_chunks).decode("utf-8", errors="replace"),
        stderr=b"".join(err_chunks).decode("utf-8", errors="replace"),
        wall_ms=round(wall_ms, 2), cpu_ms=round(cpu_ms, 2), max_rss_kb=rss_kb,
        timed_out=timed_out[0], output_truncated=truncated[0],
    )
