"""栈码证明 核验服务（FastAPI，默认端口 13070）。"""
from __future__ import annotations

import os

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from . import coqtools, service
from .config import BUDGET_MS, PORT, ROOT

app = FastAPI(title="stackproof 核验服务", version="1.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


class StageBody(BaseModel):
    stage: str | None = None


class EvalBody(BaseModel):
    stage: str | None = None
    sample_id: str | None = None


def guard(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except service.UnknownStage as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.get("/api/health")
def health():
    return {
        "ok": True, "service": "stackproof", "port": PORT, "budget_ms": BUDGET_MS,
        "coq": {"available": coqtools.coq_available(), "version": coqtools.coq_version()},
        "defects": os.environ.get("STACKPROOF_DEFECTS", ""), "root": str(ROOT),
    }


@app.get("/api/state")
def state():
    return service.view_state()


@app.get("/api/stages")
def stages():
    return {"stages": service.view_state()["stages"]}


@app.get("/api/samples")
def samples():
    return {"samples": service.list_samples()}


@app.get("/api/trace")
def trace(stage: str | None = None, sample_id: str = Query(...)):
    t = guard(service.get_trace, stage, sample_id)
    if t is None:
        raise HTTPException(status_code=404, detail="未知样本")
    return t


@app.post("/api/evaluate/run")
def evaluate_run(body: EvalBody | None = None):
    body = body or EvalBody()
    return guard(service.run_compare, body.stage, body.sample_id)


@app.post("/api/proof/compile")
def proof_compile(body: StageBody | None = None):
    return guard(service.run_compile, (body or StageBody()).stage)


@app.post("/api/proof/check-deps")
def proof_check_deps(body: StageBody | None = None):
    return guard(service.run_check_deps, (body or StageBody()).stage)


@app.post("/api/regression/run")
def regression_run():
    return service.run_regression()


@app.post("/api/report/export")
def report_export():
    return service.export_report()


@app.post("/api/workspace/reload")
def workspace_reload():
    return service.reload_workspace()
