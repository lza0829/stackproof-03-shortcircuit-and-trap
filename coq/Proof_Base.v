(** Proof_Base.v —— 冒烟闭环：基础数值、故障与基础算术编译的已闭合定理。
    本文件及其依赖闭包不得含 Admitted、Axiom、Parameter。 *)
From Coq Require Import Arith List Bool.
From Stackproof Require Import Types Env Expr StackMachine Compile Pass_Base.
Import ListNotations.

Theorem div_by_zero_faults : forall x, eval_binop OpDiv x 0 = Err FaultDivZero.
Proof.
  intros x. reflexivity.
Qed.

Theorem sub_underflow_faults : forall x y,
  x < y -> eval_binop OpSub x y = Err FaultArithUnderflow.
Proof.
  intros x y H. unfold eval_binop.
  apply Nat.ltb_lt in H. rewrite H. reflexivity.
Qed.

Theorem shift_wide_faults : forall x, eval_binop OpShl x word_bits = Err FaultShift.
Proof.
  intros x. reflexivity.
Qed.

Theorem const_compiles_and_runs : forall n,
  run 8 (compile_top (EConst n)) 0 [] [] = Ok [n].
Proof.
  intros n. reflexivity.
Qed.

Theorem add_consts_compile_and_run : forall a b,
  run 16 (compile_top (EBin OpAdd (EConst a) (EConst b))) 0 [] [] = Ok [a + b].
Proof.
  intros a b. reflexivity.
Qed.

Theorem base_pass_sound : forall g e, eval g (base_pass e) = eval g e.
Proof.
  intros g e. reflexivity.
Qed.

Example sample_sub_underflow :
  eval [] (EBin OpSub (EConst 2) (EConst 5)) = Err FaultArithUnderflow.
Proof. vm_compute. reflexivity. Qed.

Example sample_let_runs :
  run default_fuel (compile_top (ELet (EConst 3) (EBin OpAdd (EVar 0) (EVar 0)))) 0 [] []
  = Ok [6].
Proof. vm_compute. reflexivity. Qed.

Example sample_branch_runs :
  run default_fuel (compile_top (EIf (EBin OpLt (EConst 1) (EConst 2)) (EConst 10) (EConst 20))) 0 [] []
  = Ok [10].
Proof. vm_compute. reflexivity. Qed.

Example sample_shortcircuit_skips_fault :
  run default_fuel (compile_top (EAnd (EConst 0) (EBin OpDiv (EConst 1) (EConst 0)))) 0 [] []
  = Ok [0].
Proof. vm_compute. reflexivity. Qed.
