"""Backlog items 17-18: let the pre-match prior fade as the match is played.

Why ask: the in-play model gives the prior (pm_logit) one fixed weight per innings. What
the teams were rated before the toss should matter less with every ball the scoreboard
adds, most of all late in a chase. A linear model can only learn that through an
interaction term. Score-line inputs only, so the live bot can serve them.

Rule, fixed before running: the usual bar (tuning log loss lower by 0.001 with
P(better) >= 0.90); the exam seasons are looked at only for a change that passes.
"""
from harness import Bench
from iplquant.models import INN1, INN2


def fade(s):
    s = s.copy()
    s["pm_x_frac"] = s["pm_logit"] * s["frac"]
    s["pm_x_lb"] = s["pm_logit"] * s["lb"]
    s["tvp_x_lb"] = s["target_vs_par"] * s["lb"]
    return s


b = Bench()
b.run("17: prior fades in both innings", add=fade, exam=True,
      inn1=INN1 + ["pm_x_frac"], inn2=INN2 + ["pm_x_lb"])
b.run("17a: prior fades in the chase only", add=fade, exam=True, inn2=INN2 + ["pm_x_lb"])
b.run("17b: prior fades in the first innings only", add=fade, exam=True, inn1=INN1 + ["pm_x_frac"])
b.run("18: target against par matters less late in the chase", add=fade, exam=True,
      inn2=INN2 + ["tvp_x_lb"])
