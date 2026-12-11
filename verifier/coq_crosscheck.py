"""同源核对：把全部样本交给 Coq 的 vm_compute 求值，并与 Python 评估器逐条比较。

用于防止 Python 评估器偏离 coq/ 下的真实定义。需要 coqc 与已编译的 Compile.vo。
用法：python -m verifier.coq_crosscheck [--coq-dir coq]
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .lang import DEFAULT_FUEL, compile_top, coq_expr, eval_expr, run_vm
from .samples import SAMPLES

HEADER = """From Coq Require Import List.
From Stackproof Require Import Types Env Expr StackMachine Compile.
Import ListNotations.
"""


def py_text(r) -> str:
    if r[0] == "ok":
        v = r[1]
        if isinstance(v, list):
            return "Ok [" + "; ".join(str(x) for x in v) + "]"
        return f"Ok {v}"
    return f"Err {r[1]}"


def coq_env(env) -> str:
    return "[" + "; ".join(str(x) for x in env) + "]"


def build_source() -> str:
    lines = [HEADER]
    for s in SAMPLES:
        e = coq_expr(s.expr)
        lines.append(f"Eval vm_compute in (eval {coq_env(s.env)} {e}).")
        lines.append(f"Eval vm_compute in (run {DEFAULT_FUEL} (compile_top {e}) 0 [] {coq_env(s.env)}).")
    return "\n".join(lines) + "\n"


def parse_outputs(text: str) -> list[str]:
    outs = []
    for m in re.finditer(r"^\s*=\s*(.*?)\s*\n\s*:\s", text, re.S | re.M):
        outs.append(re.sub(r"\s+", " ", m.group(1)))
    return outs


def crosscheck(coq_dir: Path, timeout: int = 120) -> dict:
    coqc = shutil.which("coqc")
    if not coqc:
        return {"ok": False, "available": False, "log": "未检测到 coqc，无法做同源核对", "diffs": []}
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "Crosscheck.v"
        f.write_text(build_source(), encoding="utf-8")
        p = subprocess.run([coqc, "-R", str(coq_dir), "Stackproof", str(f)], capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=timeout)
    if p.returncode != 0:
        return {"ok": False, "available": True, "log": (p.stdout + p.stderr)[-3000:], "diffs": []}
    outs = parse_outputs(p.stdout)
    if len(outs) != 2 * len(SAMPLES):
        return {"ok": False, "available": True, "diffs": [],
                "log": f"Coq 输出条数 {len(outs)} 与预期 {2 * len(SAMPLES)} 不符"}
    diffs = []
    for i, s in enumerate(SAMPLES):
        src = py_text(eval_expr(s.expr, s.env))
        vm = py_text(run_vm(compile_top(s.expr), [], s.env))
        for what, py, cq in (("源端求值", src, outs[2 * i]), ("栈机执行", vm, outs[2 * i + 1])):
            if py != cq:
                diffs.append({"sample": s.id, "side": what, "python": py, "coq": cq})
    return {"ok": not diffs, "available": True, "checked": len(SAMPLES) * 2, "diffs": diffs,
            "log": f"共核对 {len(SAMPLES) * 2} 项，不一致 {len(diffs)} 项"}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--coq-dir", default=str(Path(__file__).resolve().parent.parent / "coq"))
    args = ap.parse_args(argv)
    r = crosscheck(Path(args.coq_dir))
    print("同源核对：" + r["log"])
    for d in r["diffs"]:
        print(f"  {d['sample']} {d['side']}: Python={d['python']} Coq={d['coq']}")
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
