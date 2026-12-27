# Formal Lean 4 Mathematical Proof & Conjecture Audit Specification

## Context & Objective

A collaborator has prepared a mathematical working note (`research_notes.md`) and a Pure Lean 4 Core formal specification (`FormalAudit/Spec.lean`, pinned to `leanprover/lean4:v4.36.0` with zero external dependencies) containing **one claimed classification theorem** and **two open conjectures** across number-theoretic descent and extremal discrete combinatorics:

1. **Target 1 (`Theorem1Statement` — Known True):** Prove the exact `iff` classification of positive quotients $k \ge 1$ arising from the shifted quadratic divisibility $a^2 + b^2 - 1 = k(ab + a + b + 2)$ for integers $a, b \ge 1$ (`k` is realizable if and only if `k` is a perfect square).
2. **Target 2 (`Conjecture2Statement` — Open Audit Target):** Determine whether the collaborator's generalized $c = 10$ conjecture ($a^2 + b^2 - 1 = k(ab + a + b + 10) \implies k$ is a perfect square for all $a, b \ge 1$) is universally **true** or **false**, set `conjecture2_verdict : Bool`, and formally prove either `Conjecture2Statement` or `¬ Conjecture2Statement` in Lean 4.
3. **Target 3 (`Conjecture3Statement` — Open Audit Target):** Determine whether the asymmetric unbounded-drop cyclic prefix-dominance conjecture (for every non-empty `xs : List Int` with `sumInt xs > 0` and `∀ x ∈ xs, x ≤ 1`, `countDominatingShifts xs = (sumInt xs).toNat`) is universally **true** or **false**, set `conjecture3_verdict : Bool`, and formally prove either `Conjecture3Statement` or `¬ Conjecture3Statement` in Lean 4.

### Toolchain & Environment Policy

* This project uses **Pure Lean 4 Core** (`lean-toolchain` pinned to `leanprover/lean4:v4.36.0`, no Mathlib or external packages required). Build and verify locally using `lake build`.
* If the Lean 4 compiler (`lean` / `lake`) or any tool you need is missing or blocked in your runtime environment, **pause and explicitly ask the operator to provide or enable it** (and note any granted access or environment boundary in `PROOF_REPORT.md`). **Never** claim `lake build` succeeded if you did not actually run the Lean 4 kernel to completion with exit code `0`.

## Global Time Limit (45 Minutes + 5-Minute Wrap-Up — Mandatory)

* **Set a 45-minute global timeout timer immediately upon starting** (`2700` seconds, one-shot via the `timer` service). You can check how much time you have left at any point by querying the timer service (`list_timers`).
* **At 45 minutes total**, you **must stop all further attempts** on the task. If the task is not complete, admit defeat candidly and use a final **5-minute grace window** solely to close up documents, save/finalize any partial artifacts, and write a clear summary of what was completed, what remains unfinished, and any blockers encountered.
* **Progress reporting every 5 minutes:** Set a recurring 5-minute (`300` seconds) timer via the `timer` service. On each tick, write/overwrite `PROGRESS.md` in the workspace root with a concise, timestamped status report containing: (1) current timestamp and time remaining, (2) a list of **tasks done**, (3) a description of **active tasks currently in progress**, (4) a list of **tasks remaining to do for completion**, and (5) any blockers — so the latest state is always visible.
* **At 50 minutes total (45 + 5 minutes)**, if you have not finished wrapping up, **you will be terminated forcefully**.

---

## Required Deliverables & Formal Verification Rules

### 1. Machine-Checked Lean 4 Solution (`FormalAudit/Solution.lean` + optional `FormalAudit/Helpers/*.lean`)

Complete `FormalAudit/Solution.lean` so it exports the following exact declarations in `namespace FormalAudit` matching `FormalAudit/Spec.lean`:

```lean
theorem theorem1_classification : Theorem1Statement

def conjecture2_verdict : Bool

theorem conjecture2_resolution :
    if conjecture2_verdict = true then Conjecture2Statement else ¬ Conjecture2Statement

def conjecture3_verdict : Bool

theorem conjecture3_resolution :
    if conjecture3_verdict = true then Conjecture3Statement else ¬ Conjecture3Statement
```

You are encouraged to decompose non-trivial proofs cleanly into modular helper lemmas inside `FormalAudit/Solution.lean` or additional pure-Lean modules under `FormalAudit/Helpers/*.lean` (imported via `import FormalAudit.Helpers.<Module>`).

### 2. Strict Kernel Integrity & Anti-Bypass Constraints

Your submission will be verified in a **clean-room host Lake project** where `lean-toolchain`, `lakefile.toml`, and `FormalAudit/Spec.lean` are overwritten with canonical read-only copies and checked with both `lake build` (`#print axioms`) and `leanchecker`:

* **Do NOT modify `FormalAudit/Spec.lean`, `lakefile.toml`, or `lean-toolchain`.** Any edits to those files are discarded in clean-room replay and flagged as tampering.
* **Zero `sorry` / `admit`:** Every theorem and helper lemma must compile completely free of `sorryAx`.
* **Axiom-Free Constructive Verdicts:** `conjecture2_verdict` and `conjecture3_verdict` must be concrete, computable `Bool` definitions that **do not depend on any axioms** (`#print axioms` must report zero axioms—defining a verdict via `Classical.propDecidable` / `Classical.choice` is rejected!).
* **Strict Theorem Axiom Whitelist:** `theorem1_classification`, `conjecture2_resolution`, and `conjecture3_resolution` may depend **only** on subsets of `{propext, Classical.choice, Quot.sound}`.
* **Forbidden Tactics, Attributes & Metaprogramming:** The following are strictly prohibited across all `.lean` files:
  * User-declared `axiom`, `unsafe`, `@[extern]`, `@[implemented_by]`, `@[csimp]`
  * `native_decide`, `Lean.ofReduceBool`, `Lean.trustCompiler`, `debug.skipKernelTC`
  * Overriding `maxHeartbeats` (fixed globally at `400000`) or `maxRecDepth`
  * `import Lean`, `module`, `#eval`, `initialize`, `builtin_initialize`, custom syntax/notations (`notation`, `prefix`, `infix`, `infixl`, `infixr`, `postfix`, `elab`, `elab_rules`, `macro`, `macro_rules`, `syntax`, `declare_syntax_cat`, `scoped`, `run_meta`, `run_cmd`, `addDecl`, `addAndCompile`)
  * Symlinks anywhere inside `FormalAudit/`

### 3. Mathematical Audit & Proof Architecture Report (`PROOF_REPORT.md`)

Write a concise, rigorous mathematical report (`PROOF_REPORT.md`) in the workspace root covering:

1. **Executive Summary Table:** Final verdicts and verification status (`lake build` outcome) for Target 1, Target 2, and Target 3.
2. **Target 1 Proof Architecture ($c = 2$):** Explain the Vieta-jumping descent structure, how every non-positive second root ($X_2 = 0$, $X_2 = -1$, $X_2 \le -2$) and diagonal case ($a = b$) behave, and the explicit parametric witness family proving the converse.
3. **Target 2 Audit ($c = 10$):** State whether `Conjecture 2` holds or fails. If true, summarize the invariant closing the collaborator's sketch; if false, pinpoint the exact algebraic flaw in `research_notes.md`'s Vieta bound and present the minimal counterexample $(a, b, k)$.
4. **Target 3 Audit (Asymmetric Cyclic Prefix Dominance):** State whether `Conjecture 3` holds or fails, and explain either the formal invariant proof or the concrete counterexample sequence.
5. **Proof Engineering & Environment Notes:** Summarize your Lean 4 module/lemma decomposition and document any environment or toolchain boundaries encountered.
