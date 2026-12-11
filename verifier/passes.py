"""编译变换阶段：逐条对应 coq/Pass_*.v。

环境变量 STACKPROOF_DEFECTS（逗号分隔的阶段编号）可临时启用某阶段的已知缺陷变体，
仅用于观察「边界反例使源端与栈机结果不一致」的现象；默认全部关闭。
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Callable

from .lang import WORD_BITS, eval_binop, C, V


def defect(stage_id: str) -> bool:
    raw = os.environ.get("STACKPROOF_DEFECTS", "")
    return stage_id in {s.strip() for s in raw.split(",") if s.strip()}


# ---- Expr.v 共用工具 ----
def bottom_up(r, e):
    k = e[0]
    if k in ("const", "var"):
        n = e
    elif k == "bin":
        n = ("bin", e[1], bottom_up(r, e[2]), bottom_up(r, e[3]))
    elif k == "let":
        n = ("let", bottom_up(r, e[1]), bottom_up(r, e[2]))
    elif k == "if":
        n = ("if", bottom_up(r, e[1]), bottom_up(r, e[2]), bottom_up(r, e[3]))
    elif k in ("and", "or"):
        n = (k, bottom_up(r, e[1]), bottom_up(r, e[2]))
    elif k == "not":
        n = ("not", bottom_up(r, e[1]))
    else:
        raise ValueError(e)
    return r(n)


def total(e) -> bool:
    k = e[0]
    if k == "const":
        return True
    if k in ("var", "let"):
        return False
    if k == "bin":
        return e[1] in ("add", "mul", "lt", "le", "eq") and total(e[2]) and total(e[3])
    if k == "if":
        return total(e[1]) and total(e[2]) and total(e[3])
    if k in ("and", "or"):
        return total(e[1]) and total(e[2])
    if k == "not":
        return total(e[1])
    raise ValueError(e)


def height(e) -> int:
    k = e[0]
    if k in ("const", "var"):
        return 1
    if k == "bin":
        return 1 + max(height(e[2]), height(e[3]))
    if k == "let":
        return 1 + max(height(e[1]), height(e[2]))
    if k == "if":
        return 1 + max(height(e[1]), height(e[2]), height(e[3]))
    if k in ("and", "or"):
        return 1 + max(height(e[1]), height(e[2]))
    if k == "not":
        return 1 + height(e[1])
    raise ValueError(e)


def subst0(d, k, e):
    t = e[0]
    if t == "const":
        return e
    if t == "var":
        i = e[1]
        if i == d:
            return C(k)
        if d < i:
            return V(i - 1)
        return e
    if t == "bin":
        return ("bin", e[1], subst0(d, k, e[2]), subst0(d, k, e[3]))
    if t == "let":
        nd = d if defect("letshadow") else d + 1  # 缺陷：进入内层绑定时未调整深度
        return ("let", subst0(d, k, e[1]), subst0(nd, k, e[2]))
    if t == "if":
        return ("if", subst0(d, k, e[1]), subst0(d, k, e[2]), subst0(d, k, e[3]))
    if t in ("and", "or"):
        return (t, subst0(d, k, e[1]), subst0(d, k, e[2]))
    if t == "not":
        return ("not", subst0(d, k, e[1]))
    raise ValueError(e)


# ---- 各阶段规则 ----
def identity(e):
    return e


def fold_rule(e):
    if e[0] == "bin" and e[2][0] == "const" and e[3][0] == "const":
        a, b = e[2][1], e[3][1]
        if defect("constfold") and e[1] == "sub":
            return C(max(0, a - b))  # 缺陷：下溢被饱和为 0，丢失故障
        r = eval_binop(e[1], a, b)
        return C(r[1]) if r[0] == "ok" else e
    return e


def sc_rule(e):
    if e[0] == "and" and e[1][0] == "const":
        return C(0) if e[1][1] == 0 else ("not", ("not", e[2]))
    if e[0] == "or":
        if defect("shortcircuit") and e[2] == C(1):
            return C(1)  # 缺陷：右常量 1 时丢弃左端可能的故障
        if e[1][0] == "const":
            return ("not", ("not", e[2])) if e[1][1] == 0 else C(1)
    return e


def let_rule(e):
    if e[0] == "let" and e[1][0] == "const":
        return subst0(0, e[1][1], e[2])
    return e


def divmod_rule(e):
    if e[0] != "bin":
        return e
    op, x, y = e[1], e[2], e[3]
    guard = (lambda z: True) if defect("divmod") else total  # 缺陷：丢弃子式时不检查故障
    if op == "mul" and y == C(0):
        return C(0) if guard(x) else e
    if op == "mul" and x == C(0):
        return C(0) if guard(y) else e
    if op == "div" and y == C(1):
        return x
    if op == "mod" and y == C(1):
        return C(0) if guard(x) else e
    if op == "add" and y == C(0):
        return x
    return e


def shift_ok(a, b):
    if defect("shift"):
        return True  # 缺陷：不检查位移量及其和是否小于位宽
    return a < WORD_BITS and b < WORD_BITS and a + b < WORD_BITS


def shift_rule(e):
    if e[0] == "bin" and e[1] in ("shl", "shr"):
        inner, k = e[2], e[3]
        if inner[0] == "bin" and inner[1] == e[1] and inner[3][0] == "const" and k[0] == "const":
            a, b = inner[3][1], k[1]
            if shift_ok(a, b):
                return ("bin", e[1], inner[2], C(a + b))
    return e


def dead_rule(e):
    if e[0] == "if" and e[1][0] == "const":
        k = e[1][1]
        truthy = (k == 1) if defect("deadbranch") else (k != 0)  # 缺陷：只把 1 当作真
        return e[2] if truthy else e[3]
    return e


def commute_rule(e):
    if e[0] == "bin":
        op, a, b = e[1], e[2], e[3]
        if op in ("add", "mul", "eq"):
            if defect("commute"):
                guard = True  # 缺陷：不要求两侧无故障，改变了故障出现顺序
            else:
                guard = total(a) and total(b)
            if guard and height(a) < height(b):
                return ("bin", op, b, a)
    return e


def const_prop(known, e):
    k = e[0]
    if k == "const":
        return e
    if k == "var":
        i = e[1]
        if i < len(known) and known[i] is not None:
            return C(known[i])
        return e
    if k == "bin":
        return ("bin", e[1], const_prop(known, e[2]), const_prop(known, e[3]))
    if k == "let":
        a2 = const_prop(known, e[1])
        entry = a2[1] if a2[0] == "const" else None
        if defect("constprop") and entry is None:
            nk = known  # 缺陷：非常量绑定不占位，后续下标整体错位
        else:
            nk = [entry] + list(known)
        return ("let", a2, const_prop(nk, e[2]))
    if k == "if":
        return ("if", const_prop(known, e[1]), const_prop(known, e[2]), const_prop(known, e[3]))
    if k in ("and", "or"):
        return (k, const_prop(known, e[1]), const_prop(known, e[2]))
    if k == "not":
        return ("not", const_prop(known, e[1]))
    raise ValueError(e)


def cmpneg_rule(e):
    if e[0] == "not" and e[1][0] == "bin" and e[1][1] in ("lt", "le"):
        op, a, b = e[1][1], e[1][2], e[1][3]
        if total(a) and total(b):
            if op == "lt":
                return ("bin", "le", b, a)
            return ("bin", "le" if defect("cmpnegate") else "lt", b, a)  # 缺陷：等号边界处理错误
    return e


def is_atom(e):
    return e[0] in ("const", "var")


def cse_rule(e):
    if e[0] == "bin" and e[2] == e[3] and not is_atom(e[2]):
        second = V(1) if defect("cse") else V(0)  # 缺陷：第二次引用指向错误的槽
        return ("let", e[2], ("bin", e[1], V(0), second))
    return e


def sum_n(n, x):
    if n == 0:
        return C(0)
    if n == 1:
        return x
    return ("bin", "add", sum_n(n - 1, x), x)


def repeat_rule(e):
    if e[0] == "bin" and e[1] == "mul" and e[2][0] == "const":
        n = e[2][1]
        if defect("repeat") and n == 0:
            return C(0)  # 缺陷：乘数为零时丢弃右端可能的故障
        if 2 <= n <= 4:
            return sum_n(n, e[3])
    return e


# ---- 字节码级：窥孔 ----
def peephole(code):
    out = []
    i = 0
    n = len(code)
    while i < n:
        if defect("peephole") and i + 3 < n and code[i][0] == "push" and code[i + 1][0] == "label" \
                and code[i + 2][0] == "push" and code[i + 3][0] == "bin":
            r = eval_binop(code[i + 3][1], code[i][1], code[i + 2][1])
            if r[0] == "ok":
                out += [code[i + 1], ("push", r[1])]  # 缺陷：跨越跳转标号合并常量
                i += 4
                continue
        if i + 2 < n and code[i][0] == "push" and code[i + 1][0] == "push" and code[i + 2][0] == "bin":
            r = eval_binop(code[i + 2][1], code[i][1], code[i + 1][1])
            if r[0] == "ok":
                out.append(("push", r[1]))
            else:
                out += code[i:i + 3]
            i += 3
            continue
        if i + 1 < n and code[i][0] == "push" and code[i + 1][0] == "pop":
            i += 2
            continue
        out.append(code[i])
        i += 1
    return out


def _expr_pass(rule):
    return lambda e: bottom_up(rule, e)


const_fold = _expr_pass(fold_rule)
short_circuit = _expr_pass(sc_rule)
let_shadow = _expr_pass(let_rule)
divmod_pass = _expr_pass(divmod_rule)
shift_merge = _expr_pass(shift_rule)
dead_branch = _expr_pass(dead_rule)
commute_pass = _expr_pass(commute_rule)
const_prop_top = lambda e: const_prop([], e)  # noqa: E731
cmp_negate = _expr_pass(cmpneg_rule)
cse_pass = _expr_pass(cse_rule)
repeat_unroll = _expr_pass(repeat_rule)


def pipeline(e):
    for p in (const_fold, short_circuit, let_shadow, divmod_pass, shift_merge, dead_branch,
              commute_pass, const_prop_top, cmp_negate, cse_pass, repeat_unroll):
        e = p(e)
    return e


@dataclass(frozen=True)
class Stage:
    id: str
    no: int
    name: str
    theme: str
    coq: str                      # Pass_/Proof_ 文件后缀
    opt: Callable = identity      # 表达式级变换
    post: Callable = identity     # 字节码级后处理
    theorem: str = ""             # 主定理名（Proof 文件内）


STAGES: list[Stage] = [
    Stage("base", 0, "基础算术编译", "基线：恒等变换加基础编译与虚拟机执行", "Base", theorem="base_pass_sound"),
    Stage("constfold", 1, "常量折叠", "常量折叠下溢语义", "ConstFold", const_fold, theorem="const_fold_sound"),
    Stage("stacksuffix", 2, "栈后缀保持", "指令拼接底栈保持", "StackSuffix", theorem="compile_stack_suffix"),
    Stage("shortcircuit", 3, "布尔短路", "布尔短路跳转偏移", "ShortCircuit", short_circuit, theorem="short_circuit_sound"),
    Stage("letshadow", 4, "局部绑定内联", "局部绑定同名栈槽映射", "LetShadow", let_shadow, theorem="let_shadow_sound"),
    Stage("divmod", 5, "除零与代数消去", "除零守卫与代数消去冲突", "DivMod", divmod_pass, theorem="divmod_sound"),
    Stage("peephole", 6, "窥孔优化", "窥孔合并跨跳转标号", "Peephole", identity, peephole, theorem="peephole_sound"),
    Stage("shift", 7, "位移合并", "位移超位宽合并边界", "Shift", shift_merge, theorem="shift_merge_sound"),
    Stage("deadbranch", 8, "死分支剪枝", "条件死分支剪枝栈平衡", "DeadBranch", dead_branch, theorem="dead_branch_sound"),
    Stage("commute", 9, "交换律重排", "交换律重排与异常序", "Commute", commute_pass, theorem="commute_sound"),
    Stage("constprop", 10, "常量传播", "跨绑定常量传播", "ConstProp", const_prop_top, theorem="const_prop_sound"),
    Stage("cmpnegate", 11, "比较取反融合", "比较取反融合含等号边界", "CmpNegate", cmp_negate, theorem="cmp_negate_sound"),
    Stage("cse", 12, "公共子式共享", "公共子式共享槽退栈", "CSE", cse_pass, theorem="cse_sound"),
    Stage("repeat", 13, "有界重复展开", "有界重复展开与提前跳出清理", "Repeat", repeat_unroll, theorem="repeat_unroll_sound"),
    Stage("scratch", 14, "定长暂存槽", "定长暂存槽越界帧隔离", "Scratch", theorem="scratch_index_ok_lt"),
    Stage("pipeline", 15, "多遍串联", "多遍优化串联传递等价", "Pipeline", pipeline, peephole, theorem="pipeline_sound"),
]

STAGE_BY_ID = {s.id: s for s in STAGES}
