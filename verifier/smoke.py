"""命令行样本对拍：python -m verifier.smoke [--stage 阶段编号] [--all]

默认只对「基础算术编译」阶段做对拍，任何不吻合都使退出码为 1。
"""
from __future__ import annotations

import argparse
import sys

from .compare import compare_stage
from .passes import STAGES


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", default="base")
    ap.add_argument("--all", action="store_true", help="对全部阶段做对拍")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)

    stage_ids = [s.id for s in STAGES] if args.all else [args.stage]
    failed = 0
    for sid in stage_ids:
        rows = compare_stage(sid)
        bad = [r for r in rows if not r["match"]]
        failed += len(bad)
        print(f"[{sid}] 样本 {len(rows)} 条，吻合 {len(rows) - len(bad)} 条")
        for r in rows:
            if bad and r in bad or args.verbose:
                flag = "吻合" if r["match"] else "不吻合"
                print(f"  {r['id']} {r['title']}: 源端={r['src']['text']} 栈机={r['vm']['text']} -> {flag} {r['reason']}")
    print("对拍结论：" + ("全部吻合" if failed == 0 else f"存在 {failed} 条不吻合"))
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
