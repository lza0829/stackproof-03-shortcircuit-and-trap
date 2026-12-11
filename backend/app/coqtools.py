"""调用 coqc / coqchk，并对 .v 源码做依赖闭包扫描。"""
from __future__ import annotations

import re
import shutil
import subprocess
import time
from functools import lru_cache

from .config import COQ_DIR, COQ_TIMEOUT_S


def coq_available() -> bool:
    return shutil.which("coqc") is not None and shutil.which("make") is not None


@lru_cache(maxsize=1)
def coq_version() -> str:
    exe = shutil.which("coqc")
    if not exe:
        return "未检测到 coqc"
    try:
        p = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=20)
        return (p.stdout or p.stderr).strip().splitlines()[0]
    except Exception as e:  # noqa: BLE001
        return f"coqc 调用失败：{e}"


def _run(cmd: list[str], timeout: int = COQ_TIMEOUT_S) -> dict:
    t0 = time.perf_counter()
    try:
        p = subprocess.run(cmd, cwd=str(COQ_DIR), capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout)
        log = (p.stdout or "") + (p.stderr or "")
        rc = p.returncode
    except FileNotFoundError as e:
        log, rc = f"命令不存在：{e}", 127
    except subprocess.TimeoutExpired:
        log, rc = f"执行超过 {timeout} 秒被终止", 124
    return {"returncode": rc, "log": log, "elapsed_ms": int((time.perf_counter() - t0) * 1000)}


def parse_diagnostics(log: str) -> list[dict]:
    """从 coqc 输出中提取「文件、行号、错误信息」。"""
    diags = []
    pat = re.compile(r'File "([^"]+)", line (\d+)[^\n]*\n(?:Error|Warning)[^\n]*?:?\s*(.*?)(?=\n\s*\n|\nFile |\Z)',
                     re.S)
    for m in pat.finditer(log):
        diags.append({"file": m.group(1).lstrip("./"), "line": int(m.group(2)),
                      "message": re.sub(r"\s+", " ", m.group(3)).strip()[:300]})
    return diags


def compile_targets(targets: list[str]) -> dict:
    """make -C coq <targets>；targets 如 ['Proof_Base.vo']。"""
    if not coq_available():
        return {"available": False, "ok": False, "returncode": 127, "elapsed_ms": 0, "diagnostics": [],
                "log": "未检测到 coqc 或 make，请在包含 Coq 8.18 的环境（docker compose 后端容器）中运行定理编译。"}
    r = _run(["make", "-k", *targets])
    return {"available": True, "ok": r["returncode"] == 0, "returncode": r["returncode"],
            "elapsed_ms": r["elapsed_ms"], "log": r["log"][-6000:], "diagnostics": parse_diagnostics(r["log"])}


# ---------- 依赖闭包扫描 ----------
_COMMENT = re.compile(r"\(\*.*?\*\)", re.S)
_REQ = re.compile(r"From\s+Stackproof\s+Require\s+(?:Import|Export)?\s*([^.]+)\.")


def strip_comments(text: str) -> str:
    prev = None
    while prev != text:  # 处理嵌套注释
        prev, text = text, _COMMENT.sub("", text)
    return text


def module_deps(name: str) -> list[str]:
    f = COQ_DIR / f"{name}.v"
    if not f.exists():
        return []
    text = strip_comments(f.read_text(encoding="utf-8", errors="replace"))
    deps: list[str] = []
    for m in _REQ.finditer(text):
        deps += m.group(1).split()
    return deps


def closure(root_modules: list[str]) -> list[str]:
    seen: list[str] = []
    stack = list(root_modules)
    while stack:
        m = stack.pop()
        if m in seen:
            continue
        seen.append(m)
        stack += module_deps(m)
    return sorted(seen)


def scan_module(name: str) -> dict:
    f = COQ_DIR / f"{name}.v"
    if not f.exists():
        return {"module": name, "exists": False, "admitted": 0, "axioms": 0, "lines": []}
    text = strip_comments(f.read_text(encoding="utf-8", errors="replace"))
    admitted = 0
    axioms = 0
    hits = []
    for i, line in enumerate(text.splitlines(), 1):
        a = len(re.findall(r"\bAdmitted\b|\badmit\b|\bgive_up\b", line))
        x = len(re.findall(r"^\s*(?:Axiom|Parameter|Hypothesis|Conjecture)\b", line))
        admitted += a
        axioms += x
        if a or x:
            hits.append({"line": i, "text": line.strip()[:120], "kind": "未证占位" if a else "公理或参数"})
    return {"module": name, "exists": True, "admitted": admitted, "axioms": axioms, "lines": hits}


def scan_closure(root_modules: list[str]) -> dict:
    mods = closure(root_modules)
    per = [scan_module(m) for m in mods]
    return {
        "modules": mods,
        "admitted": sum(p["admitted"] for p in per),
        "axioms": sum(p["axioms"] for p in per),
        "hits": [{"module": p["module"], **h} for p in per for h in p["lines"]],
    }


# ---------- coqchk ----------
def coqchk(module: str) -> dict:
    exe = shutil.which("coqchk")
    if not exe:
        return {"available": False, "ok": False, "log": "未检测到 coqchk", "axioms": [], "elapsed_ms": 0}
    r = _run([exe, "-silent", "-o", "-R", ".", "Stackproof", f"Stackproof.{module}"])
    log = r["log"]
    axioms: list[str] = []
    m = re.search(r"\*\s*Axioms:\s*\n((?:\s+\S+\n?)+)", log)
    if m:
        axioms = [ln.strip() for ln in m.group(1).splitlines() if ln.strip()]
    return {"available": True, "ok": r["returncode"] == 0, "returncode": r["returncode"],
            "log": log[-4000:], "axioms": axioms, "elapsed_ms": r["elapsed_ms"]}
