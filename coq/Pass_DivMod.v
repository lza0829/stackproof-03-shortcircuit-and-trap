(** Pass_DivMod.v —— 除零守卫与代数消去：仅在被消去的子式不会产生故障时才允许丢弃它。 *)
From Coq Require Import Arith List Bool.
From Stackproof Require Import Types Env Expr StackMachine Compile.
Import ListNotations.

Definition divmod_rule (e : expr) : expr :=
  match e with
  | EBin OpMul x (EConst 0) => if total x then EConst 0 else e
  | EBin OpMul (EConst 0) x => if total x then EConst 0 else e
  | EBin OpDiv x (EConst 1) => x
  | EBin OpMod x (EConst 1) => if total x then EConst 0 else e
  | EBin OpAdd x (EConst 0) => x
  | _ => e
  end.

Definition divmod_pass (e : expr) : expr := bottom_up divmod_rule e.
