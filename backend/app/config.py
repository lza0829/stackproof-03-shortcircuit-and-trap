"""运行配置：工程根目录、Coq 目录、持久化目录与耗时门槛。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(os.environ.get("STACKPROOF_ROOT", Path(__file__).resolve().parents[2])).resolve()
COQ_DIR = ROOT / "coq"
DATA_DIR = Path(os.environ.get("STACKPROOF_DATA", ROOT / "data")).resolve()
STATE_FILE = DATA_DIR / "verify_state.json"
REPORT_DIR = DATA_DIR / "reports"
BUDGET_MS = int(os.environ.get("STACKPROOF_BUDGET_MS", "15000"))
COQ_TIMEOUT_S = int(os.environ.get("STACKPROOF_COQ_TIMEOUT", "180"))
PORT = int(os.environ.get("STACKPROOF_PORT", "13070"))

DATA_DIR.mkdir(parents=True, exist_ok=True)
REPORT_DIR.mkdir(parents=True, exist_ok=True)

# 让 verifier 包可被导入（verifier 位于工程根目录下）
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
