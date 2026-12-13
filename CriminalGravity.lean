import CriminalGravity.Basic
import CriminalGravity.Generated

open CriminalGravity.Generated

/-
`lake build` elaborates every theorem.
These commands record the axioms of one theorem of each kind.
`tools/verify.py` prints the axioms of every theorem.
-/

#print axioms sanctions_ok
#print axioms sanctions_by_gravity
#print axioms fine_only_minor_waits_longer
#print axioms execution_items_partition
#print axioms CriminalGravity.by_term_grows
