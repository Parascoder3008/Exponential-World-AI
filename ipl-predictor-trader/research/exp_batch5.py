"""Backlog item 16: does last-18-balls momentum (l18, l18w) earn its place?

Why ask: the live bot reads a scoreboard, not deliveries, and served the model with
momentum blank. Either the bot rebuilds momentum from successive readings, or the
model does not use it.

Rule, fixed before running: momentum stays only if it passes the same bar as any other
feature (tuning log loss lower by 0.001 with P(better) >= 0.90). If it does not, the
simpler model ships, provided the exam seasons do not get worse by more than 0.001.

Outcome: it did not pass, so models.INN1/INN2 no longer contain it. This script now
tests it the usual way round, as a feature to add.
"""
import numpy as np

from harness import EXAM, Bench
from iplquant.models import INN1, INN2

MOM = ["l18", "l18w"]


def blank(train, test):
    """What the bot did before: a model trained with momentum, served the default fill."""
    bowled = 120 - test["balls_left"]
    test["l18"] = test["par"] / 20.0 * 3.0 * np.minimum(bowled, 18) / 18.0
    test["l18w"] = 0.0
    return train, test


b = Bench()
b.run("16: momentum over the last 18 balls", inn1=INN1 + MOM, inn2=INN2 + MOM)
b.run("16a: momentum in the chase only", inn2=INN2 + MOM)
b.run("16b: momentum in the first innings only", inn1=INN1 + MOM)
b.run("16c: trained with momentum, served without (the old live bot)",
      inn1=INN1 + MOM, inn2=INN2 + MOM, fold=blank)
for name, kw in (("16", {}), ("16c", {"fold": blank})):
    ex = b.compare(b.predictions(EXAM, inn1=INN1 + MOM, inn2=INN2 + MOM, **kw), b.baseline(EXAM))
    print(f"    EXAM 2023-2026, {name}: {ex['base']:.4f} -> {ex['new']:.4f} (delta {ex['delta']:+.4f}, "
          f"P(better) {ex['p_better']:.2f}) | IPL {ex['base_ipl']:.4f}->{ex['new_ipl']:.4f}  "
          f"BBL {ex['base_bbl']:.4f}->{ex['new_bbl']:.4f}")
