"""核验状态持久化：单个 JSON 文件，原子写入，服务重启后重新读取。"""
from __future__ import annotations

import json
import os
import threading
import time
from typing import Any

from .config import STATE_FILE

_lock = threading.RLock()


def now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def fresh_state() -> dict[str, Any]:
    return {
        "version": 1,
        "created_at": now(),
        "updated_at": None,
        "selected_stage": "base",
        "counters": {"compare": 0, "compile": 0, "deps": 0, "regression": 0, "export": 0, "reload": 0},
        "stages": {},
        "last_compare": None,
        "last_regression": None,
        "last_report": None,
    }


def load() -> dict[str, Any]:
    with _lock:
        if STATE_FILE.exists():
            try:
                data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
                base = fresh_state()
                base.update(data)
                base["counters"] = {**fresh_state()["counters"], **data.get("counters", {})}
                return base
            except (json.JSONDecodeError, OSError):
                pass
        return fresh_state()


def save(state: dict[str, Any]) -> None:
    with _lock:
        state["updated_at"] = now()
        tmp = STATE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, STATE_FILE)


def update(mutator) -> dict[str, Any]:
    """读取—修改—写回，保证并发请求下计数不丢失。"""
    with _lock:
        st = load()
        mutator(st)
        save(st)
        return st


def stage_slot(state: dict[str, Any], stage_id: str) -> dict[str, Any]:
    return state["stages"].setdefault(stage_id, {})
