"""Supported programming languages: file names, compile/run commands, availability."""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Dict, List, Optional, Tuple


@dataclass(frozen=True)
class Language:
    id: str
    title: str
    filename: str
    run: Tuple[str, ...]
    compile: Optional[Tuple[str, ...]] = None
    syntax_check: Optional[Tuple[str, ...]] = None
    version: Tuple[str, ...] = ()
    limit_address_space: bool = True  # RLIMIT_AS breaks VMs (JVM, V8) — they get heap flags instead
    codemirror: str = ""
    aliases: Tuple[str, ...] = field(default_factory=tuple)

    def file_for(self, source: str) -> str:
        if self.id == "java":
            m = re.search(r"public\s+(?:final\s+)?class\s+([A-Za-z_]\w*)", source)
            if m:
                return f"{m.group(1)}.java"
        return self.filename

    def run_command(self, source: str, memory_mb: int) -> List[str]:
        cmd = [part.replace("{mem}", str(memory_mb)) for part in self.run]
        if self.id == "java":
            cls = self.file_for(source)[:-5]
            cmd[-1] = cls
        return cmd

    def executable(self) -> str:
        return (self.compile or self.run)[0]


PYTHON = Language(
    id="python", title="Python 3", filename="main.py",
    run=(sys.executable, "-B", "-S", "main.py"),
    syntax_check=(sys.executable, "-B", "-m", "py_compile", "main.py"),
    version=(sys.executable, "--version"), codemirror="python", aliases=("py", "python3"),
)
CPP = Language(
    id="cpp", title="C++ 17", filename="main.cpp",
    compile=("g++", "-O2", "-std=c++17", "-o", "main", "main.cpp"),
    run=("./main",),
    version=("g++", "--version"), codemirror="cpp", aliases=("c++", "cxx"),
)
JAVA = Language(
    id="java", title="Java", filename="Main.java",
    compile=("javac", "-encoding", "UTF-8", "-nowarn", "Main.java"),
    run=("java", "-Xss64m", "-Xmx{mem}m", "-XX:+UseSerialGC", "-XX:TieredStopAtLevel=1", "-cp", ".", "Main"),
    version=("javac", "-version"), limit_address_space=False, codemirror="java",
)
JAVASCRIPT = Language(
    id="javascript", title="JavaScript (Node.js)", filename="main.js",
    run=("node", "--max-old-space-size={mem}", "main.js"),
    syntax_check=("node", "--check", "main.js"),
    version=("node", "--version"), limit_address_space=False, codemirror="javascript", aliases=("js", "node"),
)

LANGUAGES: Dict[str, Language] = {l.id: l for l in (PYTHON, CPP, JAVA, JAVASCRIPT)}


def get_language(lang_id: str) -> Language:
    key = (lang_id or "").lower().strip()
    if key in LANGUAGES:
        return LANGUAGES[key]
    for lang in LANGUAGES.values():
        if key in lang.aliases:
            return lang
    raise KeyError(lang_id)


@lru_cache(maxsize=None)
def language_status(lang_id: str) -> Tuple[bool, str]:
    lang = LANGUAGES[lang_id]
    exe = lang.executable()
    if not (exe.startswith("/") or shutil.which(exe)):
        return False, f"не найден {exe}"
    if lang.id == "java" and not shutil.which("java"):
        return False, "не найден java"
    try:
        out = subprocess.run(list(lang.version), capture_output=True, text=True, timeout=15)
        text = (out.stdout or out.stderr).strip().splitlines()
        return out.returncode == 0, (text[0] if text else "")
    except Exception as exc:  # pragma: no cover - depends on host
        return False, str(exc)


def languages_info() -> List[dict]:
    out = []
    for lang in LANGUAGES.values():
        ok, version = language_status(lang.id)
        out.append({"id": lang.id, "title": lang.title, "available": ok, "version": version,
                    "codemirror": lang.codemirror})
    return out
