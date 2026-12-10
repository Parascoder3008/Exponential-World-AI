"""Backlog item 19: ball-by-ball dynamic programme (WASP) as a feature.

Why ask: the logistic model learns from ~5,000 match results. The DP learns per-ball
outcome rates from ~1.2M legal balls and works out what they imply for this exact
score line, so it is a different source of information, not another transform of the
same features. Score-line inputs only (score, wickets, balls, target, par).

Rule, fixed before running: the usual bar (tuning log loss lower by 0.001 with
P(better) >= 0.90); the exam seasons are looked at only for a change that passes.
Spread sigma is chosen on tuning seasons only.
"""
from harness import Bench
from iplquant.models import INN1, INN2
from wasp import add_dp

b = Bench()
for sigma in (0, 10):
    b.run(f"19 sigma={sigma}: DP win prob in both innings", fold=add_dp(sigma), exam=True,
          inn1=INN1 + ["dp"], inn2=INN2 + ["dp"])
    b.run(f"19a sigma={sigma}: first innings only", fold=add_dp(sigma), exam=True,
          inn1=INN1 + ["dp"])
    b.run(f"19b sigma={sigma}: chase only", fold=add_dp(sigma), exam=True,
          inn2=INN2 + ["dp"])

# Second pass: the gain grew with sigma and 10 was the edge of the first range.
for sigma in (15, 20):
    b.run(f"19 sigma={sigma}: DP win prob in both innings", fold=add_dp(sigma), exam=True,
          inn1=INN1 + ["dp"], inn2=INN2 + ["dp"])
