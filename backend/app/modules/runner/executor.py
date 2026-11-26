"""Compile once, run many: the judge used by the runner module and by the test generator."""
from __future__ import annotations

import math
import shutil
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from app.core.languages import Language

from .sandbox import ExecResult, execute

VERDICT_TITLES = {
    "OK": "Принято",
    "WA": "Неверный ответ",
    "TLE": "Превышено время",
    "MLE": "Превышена память",
    "RE": "Ошибка выполнения",
    "CE": "Ошибка компиляции",
    "SE": "Системная ошибка",
}

_BOOL = {"true": "true", "false": "false", "истина": "true", "ложь": "false"}


def _num(tok: str) -> Optional[float]:
    try:
        value = float(tok)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def compare_output(expected: str, actual: str, eps: float = 1e-6) -> Tuple[bool, str]:
    """Token-wise comparison; numbers compared with absolute/relative tolerance."""
    exp, act = expected.split(), actual.split()
    for i, (x, y) in enumerate(zip(exp, act)):
        if x == y or _BOOL.get(x.lower(), x) == _BOOL.get(y.lower(), y):
            continue
        fx, fy = _num(x), _num(y)
        if fx is not None and fy is not None and abs(fx - fy) <= eps * max(1.0, abs(fx)):
            continue
        return False, f"Значение №{i + 1}: ожидалось «{x[:60]}», получено «{y[:60]}»"
    if len(exp) != len(act):
        return False, f"Ожидалось значений: {len(exp)}, выведено: {len(act)}"
    return True, ""


def verdict_for(res: ExecResult, expected: Optional[str], time_limit_ms: int, memory_limit_mb: int) -> Tuple[str, str]:
    if res.exit_code is None and res.signal is None:
        return "SE", res.stderr[-300:]
    if res.timed_out or res.cpu_ms > time_limit_ms:
        return "TLE", f"Время работы больше {time_limit_ms} мс"
    if memory_limit_mb and res.max_rss_kb > memory_limit_mb * 1024:
        return "MLE", f"Использовано {res.max_rss_kb // 1024} МБ при лимите {memory_limit_mb} МБ"
    if res.signal or res.exit_code != 0:
        tail = "\n".join(res.stderr.strip().splitlines()[-6:])
        what = f"сигнал {res.signal}" if res.signal else f"код возврата {res.exit_code}"
        lowered = res.stderr.lower()
        if "memoryerror" in lowered or "outofmemoryerror" in lowered or "bad_alloc" in lowered or "heap out of memory" in lowered:
            return "MLE", tail or what
        return "RE", (f"{what}: {tail}" if tail else what)
    if res.output_truncated:
        return "WA", "Слишком большой вывод"
    if expected is None:
        return "OK", ""
    ok, msg = compare_output(expected, res.stdout)
    return ("OK", "") if ok else ("WA", msg)


@dataclass
class CompileResult:
    ok: bool
    output: str
    elapsed_ms: float


class Program:
    """A source file in a private temporary directory, compiled once."""

    def __init__(self, language: Language, source: str):
        self.language = language
        self.source = source
        self.workdir = tempfile.mkdtemp(prefix=f"run-{language.id}-")
        self.filename = language.file_for(source)
        Path(self.workdir, self.filename).write_text(source, encoding="utf-8")

    def __enter__(self) -> "Program":
        return self

    def __exit__(self, *exc) -> None:
        self.cleanup()

    def cleanup(self) -> None:
        shutil.rmtree(self.workdir, ignore_errors=True)

    def compile(self) -> CompileResult:
        lang = self.language
        cmd = lang.compile or lang.syntax_check
        if cmd is None:
            return CompileResult(True, "", 0.0)
        cmd = [c.replace(lang.filename, self.filename) for c in cmd]
        res = execute(cmd, self.workdir, "", time_limit_ms=60000, memory_limit_mb=None, wall_factor=1.0)
        output = (res.stderr + res.stdout).strip()
        output = output.replace(self.workdir + "/", "").replace(self.workdir, "")
        ok = res.exit_code == 0 and not res.timed_out
        if res.timed_out:
            output = "Компиляция заняла слишком много времени"
        return CompileResult(ok, output[-4000:], res.wall_ms)

    def run(self, stdin: str, time_limit_ms: int, memory_limit_mb: int) -> ExecResult:
        cmd = self.language.run_command(self.source, memory_limit_mb)
        return execute(
            cmd, self.workdir, stdin, time_limit_ms=time_limit_ms, memory_limit_mb=memory_limit_mb,
            limit_address_space=self.language.limit_address_space,
        )


def run_many(
    program: Program, inputs: List[str], time_limit_ms: int, memory_limit_mb: int, workers: int = 4,
    on_done: Optional[Callable[[int, ExecResult], None]] = None,
) -> List[ExecResult]:
    results: List[Optional[ExecResult]] = [None] * len(inputs)

    def task(i: int) -> None:
        res = program.run(inputs[i], time_limit_ms, memory_limit_mb)
        results[i] = res
        if on_done:
            on_done(i, res)

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        list(pool.map(task, range(len(inputs))))
    return results  # type: ignore[return-value]
