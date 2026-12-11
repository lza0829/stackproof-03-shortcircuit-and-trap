"""源表达式求值、基础编译与栈式虚拟机执行。

本模块逐条对应 coq/ 下的 Types.v、Env.v、Expr.v、StackMachine.v、Compile.v，
不含任何预设结果：源端求值与字节码运行都是真实计算。

表达式（元组表示）::

    ('const', n)  ('var', i)  ('bin', op, a, b)  ('let', a, b)
    ('if', c, t, f)  ('and', a, b)  ('or', a, b)  ('not', a)

指令（元组表示）::

    ('push', k) ('bin', op) ('not',) ('load', i) ('bind',) ('unbind',)
    ('dup',) ('pop',) ('swap',) ('label', l) ('jmp', l) ('jz', l)

结果：('ok', 值) 或 ('err', 故障名)，故障名与 Coq 构造子同名。
"""
from __future__ import annotations

WORD_BITS = 32
DEFAULT_FUEL = 10000

FAULTS = (
    "FaultArithUnderflow",
    "FaultStackUnderflow",
    "FaultDivZero",
    "FaultUnbound",
    "FaultBadJump",
    "FaultFuel",
    "FaultShift",
    "FaultScratch",
)

FAULT_TEXT = {
    "FaultArithUnderflow": "无符号减法下溢",
    "FaultStackUnderflow": "操作数栈深度不足",
    "FaultDivZero": "除数为零",
    "FaultUnbound": "变量未绑定",
    "FaultBadJump": "跳转标号不存在",
    "FaultFuel": "执行步数用尽",
    "FaultShift": "位移量不小于位宽",
    "FaultScratch": "暂存槽下标越界",
}

BINOPS = ("add", "sub", "mul", "div", "mod", "lt", "le", "eq", "shl", "shr")
COQ_OP = {
    "add": "OpAdd", "sub": "OpSub", "mul": "OpMul", "div": "OpDiv", "mod": "OpMod",
    "lt": "OpLt", "le": "OpLe", "eq": "OpEq", "shl": "OpShl", "shr": "OpShr",
}
OP_SYMBOL = {
    "add": "+", "sub": "-", "mul": "*", "div": "/", "mod": "%",
    "lt": "<", "le": "<=", "eq": "==", "shl": "<<", "shr": ">>",
}

Result = tuple  # ('ok', v) | ('err', fault)


def ok(v):
    return ("ok", v)


def err(f):
    return ("err", f)


def b2n(b: bool) -> int:
    return 1 if b else 0


# ---- 构造辅助 ----
def C(n):
    return ("const", n)


def V(i):
    return ("var", i)


def B(op, a, b):
    return ("bin", op, a, b)


def LET(a, b):
    return ("let", a, b)


def IF(c, t, f):
    return ("if", c, t, f)


def AND(a, b):
    return ("and", a, b)


def OR(a, b):
    return ("or", a, b)


def NOT(a):
    return ("not", a)


# ---- Types.v: eval_binop ----
def eval_binop(op: str, x: int, y: int) -> Result:
    if op == "add":
        return ok(x + y)
    if op == "sub":
        return err("FaultArithUnderflow") if x < y else ok(x - y)
    if op == "mul":
        return ok(x * y)
    if op == "div":
        return err("FaultDivZero") if y == 0 else ok(x // y)
    if op == "mod":
        return err("FaultDivZero") if y == 0 else ok(x % y)
    if op == "lt":
        return ok(b2n(x < y))
    if op == "le":
        return ok(b2n(x <= y))
    if op == "eq":
        return ok(b2n(x == y))
    if op == "shl":
        return err("FaultShift") if WORD_BITS <= y else ok(x * 2 ** y)
    if op == "shr":
        return err("FaultShift") if WORD_BITS <= y else ok(x // 2 ** y)
    raise ValueError(f"未知运算 {op}")


# ---- Expr.v: eval ----
def lookup(g, i):
    return ok(g[i]) if 0 <= i < len(g) else err("FaultUnbound")


def eval_expr(e, g=()):
    """源端求值：g 为局部环境，下标 0 为最内层绑定。"""
    g = tuple(g)
    k = e[0]
    if k == "const":
        return ok(e[1])
    if k == "var":
        return lookup(g, e[1])
    if k == "bin":
        x = eval_expr(e[2], g)
        if x[0] == "err":
            return x
        y = eval_expr(e[3], g)
        if y[0] == "err":
            return y
        return eval_binop(e[1], x[1], y[1])
    if k == "let":
        x = eval_expr(e[1], g)
        if x[0] == "err":
            return x
        return eval_expr(e[2], (x[1],) + g)
    if k == "if":
        c = eval_expr(e[1], g)
        if c[0] == "err":
            return c
        return eval_expr(e[3] if c[1] == 0 else e[2], g)
    if k == "and":
        x = eval_expr(e[1], g)
        if x[0] == "err" or x[1] == 0:
            return x if x[0] == "err" else ok(0)
        y = eval_expr(e[2], g)
        return y if y[0] == "err" else ok(b2n(y[1] != 0))
    if k == "or":
        x = eval_expr(e[1], g)
        if x[0] == "err":
            return x
        if x[1] != 0:
            return ok(1)
        y = eval_expr(e[2], g)
        return y if y[0] == "err" else ok(b2n(y[1] != 0))
    if k == "not":
        x = eval_expr(e[1], g)
        return x if x[0] == "err" else ok(b2n(x[1] == 0))
    raise ValueError(f"未知表达式 {e!r}")


# ---- Compile.v ----
def compile_expr(e, n=0):
    """返回 (字节码, 新标号计数器)。"""
    k = e[0]
    if k == "const":
        return [("push", e[1])], n
    if k == "var":
        return [("load", e[1])], n
    if k == "bin":
        ca, n1 = compile_expr(e[2], n)
        cb, n2 = compile_expr(e[3], n1)
        return ca + cb + [("bin", e[1])], n2
    if k == "let":
        ca, n1 = compile_expr(e[1], n)
        cb, n2 = compile_expr(e[2], n1)
        return ca + [("bind",)] + cb + [("unbind",)], n2
    if k == "not":
        ca, n1 = compile_expr(e[1], n)
        return ca + [("not",)], n1
    if k == "if":
        cc, n1 = compile_expr(e[1], n)
        ct, n2 = compile_expr(e[2], n1)
        cf, n3 = compile_expr(e[3], n2)
        return (cc + [("jz", n3)] + ct + [("jmp", n3 + 1), ("label", n3)] + cf
                + [("label", n3 + 1)]), n3 + 2
    if k == "and":
        ca, n1 = compile_expr(e[1], n)
        cb, n2 = compile_expr(e[2], n1)
        return (ca + [("jz", n2)] + cb
                + [("not",), ("not",), ("jmp", n2 + 1), ("label", n2), ("push", 0), ("label", n2 + 1)]
                ), n2 + 2
    if k == "or":
        ca, n1 = compile_expr(e[1], n)
        cb, n2 = compile_expr(e[2], n1)
        return (ca + [("jz", n2), ("push", 1), ("jmp", n2 + 1), ("label", n2)] + cb
                + [("not",), ("not",), ("label", n2 + 1)]), n2 + 2
    raise ValueError(f"未知表达式 {e!r}")


def compile_top(e):
    return compile_expr(e, 0)[0]


# ---- StackMachine.v ----
def find_label(code, l):
    for idx, ins in enumerate(code):
        if ins[0] == "label" and ins[1] == l:
            return idx
    return None


def run_vm(code, stack=(), loc=(), fuel=DEFAULT_FUEL, trace=None):
    """执行字节码。stack 以栈顶在表头的顺序给出（与 Coq 一致）。

    返回 ('ok', 最终栈) 或 ('err', 故障)。若传入 trace 列表，则逐拍追加步进记录。
    """
    stk = list(stack)
    lo = list(loc)
    pc = 0
    n = len(code)

    def rec(pc_, ins, fault=None):
        if trace is not None:
            trace.append({
                "step": len(trace) + 1, "pc": pc_, "instr": show_instr(ins),
                "stack": list(stk), "depth": len(stk), "top": stk[0] if stk else None,
                "locals": len(lo), "fault": fault,
            })

    while True:
        if fuel == 0:
            return err("FaultFuel")
        fuel -= 1
        if pc == n:
            return ok(list(stk))
        if pc > n:
            return err("FaultBadJump")
        ins = code[pc]
        k = ins[0]
        if k == "push":
            stk.insert(0, ins[1])
        elif k == "load":
            if ins[1] >= len(lo):
                rec(pc, ins, "FaultUnbound")
                return err("FaultUnbound")
            stk.insert(0, lo[ins[1]])
        elif k == "bin":
            if len(stk) < 2:
                rec(pc, ins, "FaultStackUnderflow")
                return err("FaultStackUnderflow")
            y, x = stk[0], stk[1]
            r = eval_binop(ins[1], x, y)
            if r[0] == "err":
                rec(pc, ins, r[1])
                return r
            del stk[0:2]
            stk.insert(0, r[1])
        elif k == "not":
            if not stk:
                rec(pc, ins, "FaultStackUnderflow")
                return err("FaultStackUnderflow")
            stk[0] = b2n(stk[0] == 0)
        elif k == "bind":
            if not stk:
                rec(pc, ins, "FaultStackUnderflow")
                return err("FaultStackUnderflow")
            lo.insert(0, stk.pop(0))
        elif k == "unbind":
            if not lo:
                rec(pc, ins, "FaultUnbound")
                return err("FaultUnbound")
            lo.pop(0)
        elif k == "dup":
            if not stk:
                rec(pc, ins, "FaultStackUnderflow")
                return err("FaultStackUnderflow")
            stk.insert(0, stk[0])
        elif k == "pop":
            if not stk:
                rec(pc, ins, "FaultStackUnderflow")
                return err("FaultStackUnderflow")
            stk.pop(0)
        elif k == "swap":
            if len(stk) < 2:
                rec(pc, ins, "FaultStackUnderflow")
                return err("FaultStackUnderflow")
            stk[0], stk[1] = stk[1], stk[0]
        elif k == "label":
            pass
        elif k == "jmp":
            t = find_label(code, ins[1])
            if t is None:
                rec(pc, ins, "FaultBadJump")
                return err("FaultBadJump")
            rec(pc, ins)
            pc = t
            continue
        elif k == "jz":
            if not stk:
                rec(pc, ins, "FaultStackUnderflow")
                return err("FaultStackUnderflow")
            c = stk.pop(0)
            if c == 0:
                t = find_label(code, ins[1])
                if t is None:
                    rec(pc, ins, "FaultBadJump")
                    return err("FaultBadJump")
                rec(pc, ins)
                pc = t
                continue
        else:
            raise ValueError(f"未知指令 {ins!r}")
        rec(pc, ins)
        pc += 1


# ---- 文本显示 ----
def show_expr(e) -> str:
    k = e[0]
    if k == "const":
        return str(e[1])
    if k == "var":
        return f"#{e[1]}"
    if k == "bin":
        return f"({show_expr(e[2])} {OP_SYMBOL[e[1]]} {show_expr(e[3])})"
    if k == "let":
        return f"令 #0 = {show_expr(e[1])} 于 {show_expr(e[2])}"
    if k == "if":
        return f"若 {show_expr(e[1])} 则 {show_expr(e[2])} 否则 {show_expr(e[3])}"
    if k == "and":
        return f"({show_expr(e[1])} 且 {show_expr(e[2])})"
    if k == "or":
        return f"({show_expr(e[1])} 或 {show_expr(e[2])})"
    if k == "not":
        return f"非 {show_expr(e[1])}"
    raise ValueError(e)


def show_instr(ins) -> str:
    k = ins[0]
    names = {
        "push": "压入", "load": "读局部", "bind": "绑定", "unbind": "解绑", "dup": "复制",
        "pop": "弹出", "swap": "交换", "label": "标号", "jmp": "跳转", "jz": "为零跳转", "not": "逻辑非",
    }
    if k == "bin":
        return f"二元运算 {OP_SYMBOL[ins[1]]}"
    if len(ins) > 1:
        return f"{names[k]} {ins[1]}"
    return names[k]


def stack_depths(code):
    """按线性顺序估计每条指令执行后的静态栈深（跳转处按顺序流估计，仅用于对照展示）。"""
    pops = {"push": 0, "bin": 2, "not": 1, "load": 0, "bind": 1, "unbind": 0, "dup": 1,
            "pop": 1, "swap": 2, "label": 0, "jmp": 0, "jz": 1}
    pushes = {"push": 1, "bin": 1, "not": 1, "load": 1, "bind": 0, "unbind": 0, "dup": 2,
              "pop": 0, "swap": 2, "label": 0, "jmp": 0, "jz": 0}
    d = 0
    out = []
    for ins in code:
        d = max(0, d - pops[ins[0]]) + pushes[ins[0]]
        out.append(d)
    return out


def fmt_result(r) -> str:
    if r[0] == "ok":
        v = r[1]
        return f"值 {v}" if isinstance(v, int) else f"栈 {v}"
    return f"故障 {FAULT_TEXT.get(r[1], r[1])}"


def coq_expr(e) -> str:
    """生成 Coq 源码形式的表达式，供同源核对使用。"""
    k = e[0]
    if k == "const":
        return f"(EConst {e[1]})"
    if k == "var":
        return f"(EVar {e[1]})"
    if k == "bin":
        return f"(EBin {COQ_OP[e[1]]} {coq_expr(e[2])} {coq_expr(e[3])})"
    if k == "let":
        return f"(ELet {coq_expr(e[1])} {coq_expr(e[2])})"
    if k == "if":
        return f"(EIf {coq_expr(e[1])} {coq_expr(e[2])} {coq_expr(e[3])})"
    if k == "and":
        return f"(EAnd {coq_expr(e[1])} {coq_expr(e[2])})"
    if k == "or":
        return f"(EOr {coq_expr(e[1])} {coq_expr(e[2])})"
    if k == "not":
        return f"(ENot {coq_expr(e[1])})"
    raise ValueError(e)
