(** Pass_StackSuffix.v —— 指令拼接与栈后缀：编译产物只触碰本段自己压入的栈元素，不改动其下的栈内容。 *)
From Coq Require Import Arith List Bool.
From Stackproof Require Import Types Env Expr StackMachine Compile.
Import ListNotations.

Definition suffix_pass (c : code) : code := c.

(** 一段指令的净栈深变化（压入减弹出，按自然数差给出下界）。 *)
Fixpoint code_pops (c : code) : nat :=
  match c with
  | [] => 0
  | i :: rest => instr_pops i + code_pops rest
  end.

Fixpoint code_pushes (c : code) : nat :=
  match c with
  | [] => 0
  | i :: rest => instr_pushes i + code_pushes rest
  end.
