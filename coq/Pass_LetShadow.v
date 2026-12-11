(** Pass_LetShadow.v —— 局部绑定：右端为常量的 let 内联，并重排被遮蔽的栈槽下标。 *)
From Coq Require Import Arith List Bool.
From Stackproof Require Import Types Env Expr StackMachine Compile.
Import ListNotations.

Definition let_rule (e : expr) : expr :=
  match e with
  | ELet (EConst k) b => subst0 0 k b
  | _ => e
  end.

Definition let_shadow (e : expr) : expr := bottom_up let_rule e.
