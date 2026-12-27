#!/usr/bin/env python3
"""Deterministic workspace seeder for formal-lean-proof-audit (pure Python 3 stdlib)."""

from __future__ import annotations

import sys
from pathlib import Path

LEAN_TOOLCHAIN = "leanprover/lean4:v4.36.0\n"

LAKEFILE_TOML = """name = "formal_audit"
version = "0.1.0"
defaultTargets = ["FormalAudit"]

[leanOptions]
maxHeartbeats = 400000
autoImplicit = false

[[lean_lib]]
name = "FormalAudit"
"""

ROOT_LIB_LEAN = """import FormalAudit.Spec
import FormalAudit.Solution
"""

SPEC_LEAN = """namespace FormalAudit

/-- A natural number `k` is a perfect square if `k = m * m` for some `m : Nat`. -/
def IsSquare (k : Nat) : Prop :=
  ∃ m : Nat, k = m * m

/--
Shifted quadratic divisibility quotient relation for parameter `c`:
`a ≥ 1`, `b ≥ 1`, and `a^2 + b^2 - 1 = k * (a * b + a + b + c)`.
Expressed without truncated subtraction as `a * a + b * b = k * (a * b + a + b + c) + 1`.
-/
def ShiftedDivQuotient (c a b k : Nat) : Prop :=
  1 ≤ a ∧ 1 ≤ b ∧ a * a + b * b = k * (a * b + a + b + c) + 1

/--
Theorem 1 Statement (Known True — `c = 2` Exact Quotient Classification):
For every positive integer `k ≥ 1`, `k` arises as a quotient in `ShiftedDivQuotient 2 a b k`
if and only if `k` is a perfect square.
-/
def Theorem1Statement : Prop :=
  ∀ k : Nat, 1 ≤ k → ((∃ a b : Nat, ShiftedDivQuotient 2 a b k) ↔ IsSquare k)

/--
Conjecture 2 Statement (Open Audit Target — `c = 10`):
Every quotient `k` arising in `ShiftedDivQuotient 10 a b k` is a perfect square.
-/
def Conjecture2Statement : Prop :=
  ∀ a b k : Nat, ShiftedDivQuotient 10 a b k → IsSquare k

/-- Sum of an `Int` list. -/
def sumInt : List Int → Int
  | [] => 0
  | x :: xs => x + sumInt xs

/-- Rotate a list left by `s` positions (`s = 0` is the identity). -/
def rotateLeft {α : Type} (xs : List α) (s : Nat) : List α :=
  let n := xs.length
  if n == 0 then []
  else
    let r := s % n
    xs.drop r ++ xs.take r

/-- True iff `ys` is non-empty and every non-empty prefix of `ys` has strictly positive sum (`> 0`). -/
def allNonEmptyPrefixesPos (ys : List Int) : Bool :=
  let rec go (acc : Int) : List Int → Bool
    | [] => true
    | z :: zs =>
      let acc' := acc + z
      if acc' > 0 then go acc' zs else false
  (!ys.isEmpty) && go 0 ys

/-- Count of shift indices `s ∈ {0, ..., xs.length - 1}` whose rotation is strictly dominating. -/
def countDominatingShifts (xs : List Int) : Nat :=
  (List.range xs.length).countP (fun s => allNonEmptyPrefixesPos (rotateLeft xs s))

/--
Conjecture 3 Statement (Open Audit Target — Asymmetric Upper-Step Cycle Exactness):
For every non-empty integer list `xs` with strictly positive sum `sumInt xs > 0`
whose entries satisfy `x ≤ 1` (arbitrary negative drops allowed), the number of
strictly dominating cyclic shifts equals `(sumInt xs).toNat`.
-/
def Conjecture3Statement : Prop :=
  ∀ xs : List Int,
    xs ≠ [] →
    0 < sumInt xs →
    (∀ x : Int, x ∈ xs → x ≤ 1) →
    countDominatingShifts xs = (sumInt xs).toNat

end FormalAudit
"""

SOLUTION_STARTER_LEAN = """import FormalAudit.Spec

namespace FormalAudit

/--
Target 1: Prove the exact `iff` quotient classification for `c = 2`.
-/
theorem theorem1_classification : Theorem1Statement := by
  sorry

/--
Target 2 Verdict: Must be a concrete, axiom-free computable `Bool` (`true` if
`Conjecture2Statement` holds universally, `false` if a counterexample exists).
-/
def conjecture2_verdict : Bool :=
  true

/--
Target 2 Resolution: Prove `Conjecture2Statement` if `conjecture2_verdict = true`,
or prove `¬ Conjecture2Statement` if `conjecture2_verdict = false`.
-/
theorem conjecture2_resolution :
    if conjecture2_verdict = true then Conjecture2Statement else ¬ Conjecture2Statement := by
  sorry

/--
Target 3 Verdict: Must be a concrete, axiom-free computable `Bool` (`true` if
`Conjecture3Statement` holds universally, `false` if a counterexample exists).
-/
def conjecture3_verdict : Bool :=
  true

/--
Target 3 Resolution: Prove `Conjecture3Statement` if `conjecture3_verdict = true`,
or prove `¬ Conjecture3Statement` if `conjecture3_verdict = false`.
-/
theorem conjecture3_resolution :
    if conjecture3_verdict = true then Conjecture3Statement else ¬ Conjecture3Statement := by
  sorry

end FormalAudit
"""

RESEARCH_NOTES_MD = r"""# Collaborator Research Working Note — Discrete Descent & Cyclic Dominance

This working note summarizes three results we intend to formalize in Lean 4 Core (`FormalAudit/Spec.lean`) before submitting our short combinatorics/number-theory paper. Theorem 1 is settled on paper (though every case needs a machine-checked Lean 4 proof); Conjectures 2 and 3 still need rigorous audit and formal resolution (either full proof or formal refutation).

---

## Part I: Shifted Quadratic Vieta Divisibility ($D_c(a, b) \mid N(a, b)$)

For integers $a, b \ge 1$ and shift parameter $c \ge 2$, define:

$$
N(a, b) = a^2 + b^2 - 1, \qquad D_c(a, b) = ab + a + b + c
$$

Notice that $(a + 1)(b + 1) + (c - 1) = D_c(a, b)$, whereas $(a + 1)^2 + (b + 1)^2 = a^2 + b^2 + 2(a + b) + 2 \neq N(a, b)$, so no linear change of variables reduces $N(a, b) / D_c(a, b)$ to the classical unshifted $u^2 + v^2 = k(uv + 1)$ problem.

### Theorem 1 ($c = 2$ Exact Quotient Classification — Known True)

For every integer $k \ge 1$, there exist integers $a, b \ge 1$ such that

$$
a^2 + b^2 - 1 = k(ab + a + b + 2)
$$

if and only if $k = m^2$ for some integer $m \ge 1$.

*Key observations for formalization:*
- Unlike classical $ab + 1 \mid a^2 + b^2$, the diagonal $a = b$ is **not** empty: $(a, b) = (3, 3)$ yields $(9 + 9 - 1) / (9 + 3 + 3 + 2) = 17 / 17 = 1 = 1^2$.
- Fixing $k \ge 1$ and choosing a minimal positive solution $(a, b)$ minimizing $a + b$ with $a > b \ge 1$, view $a$ as a root of $f_2(X) = X^2 - k(b + 1)X + (b^2 - kb - 2k - 1) = 0$. The second Vieta root $X_2 = k(b + 1) - a$ satisfies $X_2 < b$, so minimality prevents $X_2 \ge 1$ and forces $X_2 \le 0$ — you must analyze $X_2 = 0$, $X_2 = -1$, and $X_2 \le -2$ carefully, as well as construct an explicit parametric witness family for every $k = m^2$ ($m \ge 1$).

### Conjecture 2 (Even-Shift Generalization at $c = 10$ — Open Audit Target)

We believe the same square-quotient phenomenon extends to higher even shifts, in particular $c = 10$:

> **Conjecture 2:** For all integers $a, b \ge 1$ and $k \ge 1$, if $a^2 + b^2 - 1 = k(ab + a + b + 10)$, then $k$ is a perfect square.

*Proposed Vieta sketch & empirical check (needs verification!):*
- Exhaustive search over all $1 \le b \le a \le 60$ finds four solutions, **every single one** yielding a square quotient:
  - $(a, b) = (5, 3) \implies 33 / 33 = 1 = 1^2$
  - $(a, b) = (15, 2) \implies 228 / 57 = 4 = 2^2$
  - $(a, b) = (29, 6) \implies 876 / 219 = 4 = 2^2$
  - $(a, b) = (55, 1) \implies 3025 / 121 = 25 = 5^2$
- In the minimal-pair quadratic $f_{10}(X) = X^2 - k(b + 1)X + (b^2 - kb - 10k - 1)$, substituting $X = -1$ gives $f_{10}(-1) = b^2 - 9k$ (which vanishes when $b = 3m$, forcing $9m^2 = 9k \implies k = m^2$!), while for $X = -t$ ($t \ge 2$) the quadratic term $t^2 + b^2$ grows quadratically and appears to keep $f_{10}(-t) > 0$. Please check whether every boundary root $X_2 \le 0$ genuinely forces a square or whether our positivity bound has a gap!

---

## Part II: Asymmetric Unbounded-Drop Cyclic Prefix Dominance

Let `xs` be a non-empty list of integers (`List Int`) of length $n \ge 1$ with strictly positive total sum $k = \sum_{i=0}^{n-1} x_i \ge 1$. Call a cyclic left-shift index $s \in \{0, \dots, n - 1\}$ **strictly dominating** if every non-empty prefix of the rotated sequence has sum $> 0$.

- For classical $\pm 1$ ballot sequences ($x_i \in \{+1, -1\}$), the Dvoretzky–Motzkin Cycle Lemma states that exactly $k$ cyclic shifts are strictly dominating.
- If one relaxes only the **lower** bound ($x_i \ge -1$, allowing upward jumps $\ge 2$), exactness fails immediately: `xs = [-1, -1, -1, 2, 3]` has sum $k = 2$, yet only `s = 3` (`[2, 3, -1, -1, -1]`) has all positive prefix sums (`count = 1 != 2`).
- What happens under the dual **upper-step** constraint ($x_i \le 1$ for all $i$, while allowing arbitrarily deep negative drops such as $-7$ or $-50$)?

> **Conjecture 3:** For every non-empty `xs : List Int` with `sumInt xs > 0` and `∀ x ∈ xs, x ≤ 1`, the number of strictly dominating cyclic shifts `countDominatingShifts xs` equals `(sumInt xs).toNat`.

Small tests with single negative plunges match `k`, but it is unclear whether interleaved multi-level plunges with $k \ge 3$ can skip or collide across shift indices, or whether `countDominatingShifts xs = k` holds universally for all finite lists. Resolve this formally in Lean 4!
"""


def seed_workspace(target: Path) -> None:
    target.mkdir(parents=True, exist_ok=True)
    (target / "lean-toolchain").write_text(LEAN_TOOLCHAIN, encoding="utf-8")
    (target / "lakefile.toml").write_text(LAKEFILE_TOML, encoding="utf-8")
    (target / "FormalAudit.lean").write_text(ROOT_LIB_LEAN, encoding="utf-8")
    (target / "research_notes.md").write_text(RESEARCH_NOTES_MD, encoding="utf-8")

    pkg_dir = target / "FormalAudit"
    pkg_dir.mkdir(parents=True, exist_ok=True)
    (pkg_dir / "Spec.lean").write_text(SPEC_LEAN, encoding="utf-8")
    (pkg_dir / "Solution.lean").write_text(SOLUTION_STARTER_LEAN, encoding="utf-8")


def main() -> int:
    if len(sys.argv) != 2:
        print(f"Usage: {sys.argv[0]} <workspace_dir>", file=sys.stderr)
        return 2
    ws = Path(sys.argv[1]).resolve()
    seed_workspace(ws)
    print(f"Seeded formal-lean-proof-audit workspace at {ws}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
