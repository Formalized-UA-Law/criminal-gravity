/-
Gravity of an offence and what the Criminal Code hangs on it.

Terms are whole years, fines are non-taxable minimums. A sanction is known by
the fine that opens it and by the highest term of imprisonment it sets, if any.
Nothing here says how a court sorts a real case: the functions repeat the
numbers and the order of the items in articles 12, 49, 80 and 89.
-/

namespace CriminalGravity

inductive Crime where
  | minor
  | grave
  | especiallyGrave
deriving Repr, DecidableEq, BEq

inductive Gravity where
  | misdemeanor
  | crime (c : Crime)
deriving Repr, DecidableEq, BEq

def rank : Gravity → Nat
  | .misdemeanor => 0
  | .crime .minor => 1
  | .crime .grave => 2
  | .crime .especiallyGrave => 3

/-- The numbers of article 12: fines up to which an offence is a misdemeanor, a
minor crime, a grave crime; terms up to which a crime is minor, grave. -/
structure Classes where
  fineMisdemeanor : Nat
  fineMinor : Nat
  fineGrave : Nat
  termMinor : Nat
  termGrave : Nat
deriving Repr, DecidableEq

/-- Imprisonment makes the offence a crime; the term picks the class. -/
def byTerm (c : Classes) (years : Nat) : Gravity :=
  if years ≤ c.termMinor then .crime .minor
  else if years ≤ c.termGrave then .crime .grave
  else .crime .especiallyGrave

def byFine (c : Classes) (fine : Nat) : Gravity :=
  if fine ≤ c.fineMisdemeanor then .misdemeanor
  else if fine ≤ c.fineMinor then .crime .minor
  else if fine ≤ c.fineGrave then .crime .grave
  else .crime .especiallyGrave

/-- `term = 0`: the sanction sets no imprisonment. `fineLow = none`: the fine is
written with an upper end only. -/
structure Sanction where
  line : Nat
  fineLow : Option Nat
  fineHigh : Nat
  term : Nat
deriving Repr, DecidableEq, BEq

/-- Article 12 with its part 7: where imprisonment is set, the term decides. -/
def gravity (c : Classes) (s : Sanction) : Gravity :=
  if s.term = 0 then byFine c s.fineHigh else byTerm c s.term

/-- A court may impose a fine up to `small` under this sanction. -/
def smallFinePossible (small : Nat) (s : Sanction) : Bool :=
  match s.fineLow with
  | none => true
  | some low => decide (low ≤ small)

/-- For every term: a longer term never gives a lower class. -/
theorem by_term_grows (c : Classes) (a b : Nat) (h : a ≤ b) :
    rank (byTerm c a) ≤ rank (byTerm c b) := by
  unfold byTerm
  repeat' split
  all_goals first | decide | omega

/-- For every fine: a higher fine never gives a lower class. -/
theorem by_fine_grows (c : Classes) (a b : Nat) (h : a ≤ b) :
    rank (byFine c a) ≤ rank (byFine c b) := by
  unfold byFine
  repeat' split
  all_goals first | decide | omega

/-- Article 49 part 1 for crimes. `shortTerm`: the term of imprisonment up to
which a minor crime takes the shorter period `short`. -/
structure Prosecution where
  shortTerm : Nat
  short : Nat
  minor : Nat
  grave : Nat
  especiallyGrave : Nat
  evasionCap : Nat
deriving Repr, DecidableEq

/-- Years after which a person is released from liability. `term` is the highest
term of imprisonment in the sanction, 0 if it sets none. -/
def prosecutionYears (p : Prosecution) (c : Crime) (term : Nat) : Nat :=
  match c with
  | .minor => if 0 < term ∧ term ≤ p.shortTerm then p.short else p.minor
  | .grave => p.grave
  | .especiallyGrave => p.especiallyGrave

/-- Article 80 part 1, items 3 to 5: years, and the terms at which the items split
grave and especially grave crimes. -/
structure Execution where
  third : Nat
  fourth : Nat
  fifth : Nat
  graveSplit : Nat
  especiallyGraveSplit : Nat
deriving Repr, DecidableEq

/-- Item 3: imprisonment for a minor crime, or up to the split for a grave one. -/
def third (e : Execution) (c : Crime) (term : Nat) : Prop :=
  c = .minor ∨ (c = .grave ∧ term ≤ e.graveSplit)

/-- Item 4: above the split for a grave crime, or up to the split for an
especially grave one. -/
def fourth (e : Execution) (c : Crime) (term : Nat) : Prop :=
  (c = .grave ∧ e.graveSplit < term) ∨ (c = .especiallyGrave ∧ term ≤ e.especiallyGraveSplit)

/-- Item 5: above the split for an especially grave crime. -/
def fifth (e : Execution) (c : Crime) (term : Nat) : Prop :=
  c = .especiallyGrave ∧ e.especiallyGraveSplit < term

end CriminalGravity
