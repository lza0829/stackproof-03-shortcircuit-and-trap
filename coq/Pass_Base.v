(** Pass_Base.v —— 基础阶段：恒等变换，作为其余阶段的对照基线。 *)
From Coq Require Import Arith List Bool.
From Stackproof Require Import Types Env Expr StackMachine Compile.
Import ListNotations.

Definition base_pass (e : expr) : expr := e.
