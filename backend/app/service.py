"""核验业务：对拍、定理编译、依赖核查、回归、报告导出，以及面向前端的状态视图。"""
from __future__ import annotations

import time
from typing import Any

from . import coqtools, store
from .config import BUDGET_MS, COQ_DIR, REPORT_DIR
from verifier import compare as vc  # noqa: E402
from verifier import coq_crosscheck  # noqa: E402
from verifier.passes import STAGE_BY_ID, STAGES  # noqa: E402
from verifier.samples import SAMPLES, samples_for  # noqa: E402


class UnknownStage(ValueError):
    pass


def check_stage(stage_id: str | None, state: dict | None = None) -> str:
    sid = stage_id or (state or {}).get("selected_stage") or "base"
    if sid not in STAGE_BY_ID:
        raise UnknownStage(f"未知阶段：{sid}")
    return sid


def stage_modules(sid: str) -> tuple[str, str]:
    s = STAGE_BY_ID[sid]
    return f"Pass_{s.coq}", f"Proof_{s.coq}"


def static_scan(sid: str) -> dict:
    """基于源码文本的阶段闭合进度（不调用 coqc）。"""
    pass_m, proof_m = stage_modules(sid)
    sc = coqtools.scan_closure([proof_m])
    own = coqtools.scan_module(proof_m)
    return {"admitted": sc["admitted"], "axioms": sc["axioms"], "own_admitted": own["admitted"],
            "closure_size": len(sc["modules"]), "closed": sc["admitted"] == 0 and sc["axioms"] == 0}


def gates(sid: str, st: dict) -> dict:
    slot = st["stages"].get(sid, {})
    comp, deps, cmpr = slot.get("compile"), slot.get("deps"), slot.get("compare")
    g1 = None if not comp else comp["ok"]
    g2 = None if not deps else deps["ok"]
    g3 = None if not cmpr else (cmpr["mismatched"] == 0 and cmpr["total"] > 0)
    reg = st.get("last_regression")
    g4 = None
    if reg is not None:
        times_ok = all(x["within_budget"] for x in (comp, cmpr) if x)
        g4 = bool(reg["ok"]) and times_ok
    items = [
        {"key": "compile", "name": "定理编译", "state": g1},
        {"key": "deps", "name": "零公理与零未证占位", "state": g2},
        {"key": "compare", "name": "样本双侧吻合", "state": g3},
        {"key": "regression", "name": "回归与耗时", "state": g4},
    ]
    if all(i["state"] is True for i in items):
        overall = "通过"
    elif any(i["state"] is False for i in items):
        overall = "未通过"
    else:
        overall = "未验证"
    return {"items": items, "overall": overall}


def overview(st: dict) -> list[dict]:
    rows = []
    for s in STAGES:
        slot = st["stages"].get(s.id, {})
        sc = static_scan(s.id)
        g = gates(s.id, st)
        cmpr = slot.get("compare")
        rows.append({
            "id": s.id, "no": s.no, "name": s.name, "theme": s.theme,
            "pass_file": f"Pass_{s.coq}.v", "proof_file": f"Proof_{s.coq}.v", "theorem": s.theorem,
            "static": sc,
            "compile": slot.get("compile"),
            "deps": slot.get("deps"),
            "compare": cmpr,
            "samples_total": len(samples_for(s.id)),
            "gates": g,
            "overall": g["overall"],
        })
    return rows


def view_state() -> dict:
    st = store.load()
    return {
        "updated_at": st["updated_at"],
        "selected_stage": st["selected_stage"],
        "counters": st["counters"],
        "budget_ms": BUDGET_MS,
        "coq": {"available": coqtools.coq_available(), "version": coqtools.coq_version()},
        "stages": overview(st),
        "last_compare": st.get("last_compare"),
        "last_regression": st.get("last_regression"),
        "last_report": st.get("last_report"),
    }


# ---------- 样本对拍 ----------
def run_compare(stage_id: str | None, sample_id: str | None = None) -> dict:
    sid = check_stage(stage_id, store.load())
    t0 = time.perf_counter()
    rows = vc.compare_stage(sid, [sample_id] if sample_id else None)
    elapsed = int((time.perf_counter() - t0) * 1000)
    focus = next((r for r in rows if not r["match"]), None) or (rows[0] if rows else None)
    trace = vc.trace_sample(sid, sample_id or focus["id"]) if focus else None
    bad = [r for r in rows if not r["match"]]
    summary = {
        "total": len(rows), "matched": len(rows) - len(bad), "mismatched": len(bad),
        "normal": sum(1 for r in rows if r["tag"] == "normal"),
        "boundary": sum(1 for r in rows if r["tag"] == "boundary"),
        "mismatched_ids": [r["id"] for r in bad],
        "elapsed_ms": elapsed, "within_budget": elapsed <= BUDGET_MS, "at": store.now(),
        "partial": bool(sample_id),
    }
    payload = {"ok": not bad and bool(rows), "stage": sid, "summary": summary, "rows": rows, "trace": trace,
               "elapsed_ms": elapsed, "within_budget": elapsed <= BUDGET_MS}

    def mut(st):
        st["selected_stage"] = sid
        st["counters"]["compare"] += 1
        if not sample_id:
            store.stage_slot(st, sid)["compare"] = summary
        st["last_compare"] = {"stage": sid, "summary": summary, "rows": rows, "trace": trace}

    store.update(mut)
    return payload


def get_trace(stage_id: str | None, sample_id: str) -> dict | None:
    sid = check_stage(stage_id, store.load())
    return vc.trace_sample(sid, sample_id)


# ---------- 定理编译 ----------
def run_compile(stage_id: str | None) -> dict:
    st0 = store.load()
    if stage_id == "all":
        targets, sid, label = ["all"], None, "全部模块"
    else:
        sid = check_stage(stage_id, st0)
        _, proof_m = stage_modules(sid)
        targets, label = [f"{proof_m}.vo"], STAGE_BY_ID[sid].name
    r = coqtools.compile_targets(targets)
    sc = static_scan(sid) if sid else None
    result = {
        "ok": r["ok"], "available": r["available"], "stage": sid, "label": label,
        "targets": targets, "elapsed_ms": r["elapsed_ms"], "within_budget": r["elapsed_ms"] <= BUDGET_MS,
        "log": r["log"], "diagnostics": r["diagnostics"], "admitted_in_closure": sc["admitted"] if sc else None,
        "at": store.now(),
    }

    def mut(st):
        st["counters"]["compile"] += 1
        if sid:
            st["selected_stage"] = sid
            store.stage_slot(st, sid)["compile"] = result
        else:
            for s in STAGES:
                store.stage_slot(st, s.id)["compile"] = {**result, "stage": s.id}

    store.update(mut)
    return result


# ---------- 依赖核查 ----------
def run_check_deps(stage_id: str | None) -> dict:
    st0 = store.load()
    sid = check_stage(stage_id, st0)
    pass_m, proof_m = stage_modules(sid)
    t0 = time.perf_counter()
    sc = coqtools.scan_closure([proof_m])
    chk = coqtools.coqchk(proof_m)
    # 先保证 .vo 为最新，coqchk 才有意义
    build = coqtools.compile_targets([f"{proof_m}.vo"]) if chk["available"] else None
    if build is not None and build["ok"]:
        chk = coqtools.coqchk(proof_m)
    elapsed = int((time.perf_counter() - t0) * 1000)
    kernel_axioms = [a for a in chk["axioms"]]
    ok = (chk["available"] and chk["ok"] and sc["admitted"] == 0 and sc["axioms"] == 0
          and not kernel_axioms and (build is None or build["ok"]))
    result = {
        "ok": ok, "stage": sid, "module": proof_m, "closure": sc["modules"], "admitted": sc["admitted"],
        "axioms": sc["axioms"], "hits": sc["hits"], "kernel_axioms": kernel_axioms,
        "coqchk_available": chk["available"], "coqchk_ok": chk["ok"], "coqchk_log": chk["log"],
        "build_ok": None if build is None else build["ok"],
        "elapsed_ms": elapsed, "within_budget": elapsed <= BUDGET_MS, "at": store.now(),
    }

    def mut(st):
        st["selected_stage"] = sid
        st["counters"]["deps"] += 1
        store.stage_slot(st, sid)["deps"] = result

    store.update(mut)
    return result


# ---------- 回归 ----------
def run_regression() -> dict:
    t0 = time.perf_counter()
    rows = []
    compile_targets = []
    for s in STAGES:
        summ = vc.stage_summary(s.id)
        sc = static_scan(s.id)
        rows.append({"stage": s.id, "name": s.name, "total": summ["total"], "matched": summ["matched"],
                     "mismatched_ids": summ["mismatched_ids"], "closed": sc["closed"],
                     "admitted": sc["admitted"], "compile_ok": None})
        if sc["closed"]:
            compile_targets.append(f"Proof_{s.coq}.vo")
    compile_res = None
    if compile_targets:
        compile_res = coqtools.compile_targets(compile_targets)
        for r in rows:
            if r["closed"]:
                r["compile_ok"] = compile_res["ok"]
    cross = coq_crosscheck.crosscheck(COQ_DIR) if coqtools.coq_available() else \
        {"ok": False, "available": False, "log": "未检测到 coqc，同源核对未执行", "diffs": []}
    samples_ok = all(not r["mismatched_ids"] for r in rows)
    closed_ok = compile_res is None or compile_res["ok"]
    elapsed = int((time.perf_counter() - t0) * 1000)
    ok = samples_ok and closed_ok and cross["ok"]
    result = {
        "ok": ok, "samples_ok": samples_ok, "closed_compile_ok": closed_ok,
        "crosscheck": {"ok": cross["ok"], "available": cross["available"], "log": cross["log"],
                       "diffs": cross["diffs"]},
        "rows": rows, "elapsed_ms": elapsed, "within_budget": elapsed <= BUDGET_MS, "at": store.now(),
        "closed_stages": [r["stage"] for r in rows if r["closed"]],
    }

    def mut(st):
        st["counters"]["regression"] += 1
        st["last_regression"] = result

    store.update(mut)
    return result


# ---------- 文本报告 ----------
def _mark(v):
    return "通过" if v is True else ("未通过" if v is False else "未运行")


def build_report(st: dict) -> str:
    c = st["counters"]
    out = [
        "栈码证明 核验报告",
        "=" * 40,
        f"生成时间：{store.now()}",
        f"Coq 工具链：{coqtools.coq_version()}",
        f"累计核验次数：对拍 {c['compare']}，定理编译 {c['compile']}，依赖核查 {c['deps']}，"
        f"回归 {c['regression']}，报告导出 {c['export']}",
        f"耗时门槛：{BUDGET_MS} 毫秒",
        "",
        "一、阶段门禁结论",
    ]
    for s in STAGES:
        g = gates(s.id, st)
        sc = static_scan(s.id)
        marks = "；".join(f"{i['name']}{_mark(i['state'])}" for i in g["items"])
        out.append(f"  [{s.no:02d}] {s.name}（{s.theme}）：总状态 {g['overall']}；{marks}；"
                   f"未证占位 {sc['admitted']}，公理 {sc['axioms']}")
    lc = st.get("last_compare")
    out += ["", "二、最近一次样本对拍"]
    if lc:
        sm = lc["summary"]
        out.append(f"  阶段 {lc['stage']}：共 {sm['total']} 条，吻合 {sm['matched']} 条，不吻合 {sm['mismatched']} 条，"
                   f"耗时 {sm['elapsed_ms']} 毫秒")
        for r in lc["rows"]:
            if not r["match"]:
                out.append(f"  反例 {r['id']} {r['title']}：源端 {r['src']['text']}；栈机端 {r['vm']['text']}；{r['reason']}")
    else:
        out.append("  尚未执行")
    out += ["", "三、定理依赖核查"]
    any_deps = False
    for s in STAGES:
        d = st["stages"].get(s.id, {}).get("deps")
        if d:
            any_deps = True
            out.append(f"  {s.name}：{_mark(d['ok'])}；未证占位 {d['admitted']}，公理或参数 {d['axioms']}，"
                       f"内核公理 {len(d['kernel_axioms'])}，依赖模块 {len(d['closure'])} 个")
    if not any_deps:
        out.append("  尚未执行")
    out += ["", "四、回归测试套件"]
    rg = st.get("last_regression")
    if rg:
        out.append(f"  总结论 {_mark(rg['ok'])}；样本 {_mark(rg['samples_ok'])}；已闭合阶段编译 {_mark(rg['closed_compile_ok'])}；"
                   f"同源核对 {rg['crosscheck']['log']}；耗时 {rg['elapsed_ms']} 毫秒")
        out.append(f"  已闭合阶段：{', '.join(rg['closed_stages']) or '无'}")
    else:
        out.append("  尚未执行")
    return "\n".join(out) + "\n"


def export_report() -> dict:
    def mut(st):
        st["counters"]["export"] += 1

    st = store.update(mut)
    text = build_report(st)
    fname = f"核验报告-{time.strftime('%Y%m%d-%H%M%S')}.txt"
    path = REPORT_DIR / fname
    path.write_text(text, encoding="utf-8")
    (REPORT_DIR / "latest.txt").write_text(text, encoding="utf-8")
    info = {"file": fname, "at": store.now(), "text": text}
    store.update(lambda s: s.__setitem__("last_report", info))
    return info


def reload_workspace() -> dict:
    coqtools.coq_version.cache_clear()
    store.update(lambda st: st["counters"].__setitem__("reload", st["counters"].get("reload", 0) + 1))
    return view_state()


def list_samples() -> list[dict]:
    from verifier.lang import show_expr
    return [{"id": s.id, "title": s.title, "tag": s.tag, "expr": show_expr(s.expr), "env": list(s.env),
             "stages": list(s.stages) or "全部"} for s in SAMPLES]
