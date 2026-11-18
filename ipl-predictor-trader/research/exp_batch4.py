"""Backlog items 14 (Big Bash power surge) and 15 (more matches: T20 internationals
between full members and four more domestic T20 competitions).

Needs the raw Cricsheet files under leagues/ (`ipl refresh` fetches the 11 leagues;
the extra archives are fetched here on first run).

    python exp_batch4.py            both parts
    python exp_batch4.py 14         power surge only (14c-14e: is it the surge or the era?)
    python exp_batch4.py 14 exam    also score the chosen variant on the exam seasons
"""
import gc
import json
import sys
import time
from pathlib import Path

import numpy as np

from harness import EXAM, HERE, MIN_GAIN, MIN_PROB, TUNE, Bench
from iplquant import ingest
from iplquant.models import INN1, INN2

LEAGUES_DIR = HERE.parent / "leagues"
EXTRA = {"t20s_male": "T20 internationals", "sma": "Syed Mushtaq Ali Trophy",
         "msl": "Mzansi Super League", "ctc": "CSA T20 Challenge", "npl": "Nepal Premier League"}
FULL_MEMBERS = {"Australia", "England", "India", "Pakistan", "South Africa", "New Zealand",
                "Sri Lanka", "West Indies", "Bangladesh", "Afghanistan", "Ireland", "Zimbabwe"}


def log(res: dict) -> None:
    res["accepted"] = res["delta"] <= -MIN_GAIN and res["p_better"] >= MIN_PROB
    with open(HERE / "results.jsonl", "a") as fh:
        fh.write(json.dumps(res) + "\n")
    print(f"[{'ACCEPT' if res['accepted'] else 'reject'}] {res['name']}: tuning {res['base']:.4f} -> "
          f"{res['new']:.4f} (delta {res['delta']:+.4f}, P(better) {res['p_better']:.2f}) | "
          f"IPL {res['base_ipl']:.4f}->{res['new_ipl']:.4f}  BBL {res['base_bbl']:.4f}->{res['new_bbl']:.4f}")


# ---- 14: power surge ---------------------------------------------------------------
# Since December 2020 the Big Bash powerplay is 4 overs plus a 2-over "power surge" the
# batting side calls any time from the 11th over. Cricsheet records it as a powerplay
# of type "batting". Does knowing how much of it is still unused sharpen the forecast?
def surge_windows() -> dict:
    out = {}
    for f in (LEAGUES_DIR / "bbl").glob("*.json"):
        doc = json.loads(f.read_text(encoding="utf-8"))
        innings = [i for i in doc.get("innings", []) if not i.get("super_over")][:2]
        for n, inn in enumerate(innings, 1):
            for pp in inn.get("powerplays", []):
                if pp.get("type") == "batting":
                    out[(f"bbl-{f.stem}", n)] = (int(pp["from"]), int(pp["to"]))
    return out


def add_surge(s, windows):
    s = s.copy()
    era = ((s["league"] == "bbl") & (s["date"] >= "2020-12-01")).to_numpy()
    w = [windows.get(k, (99, 99)) for k in zip(s["match_id"], s["innings"])]
    a, b = np.array([x[0] for x in w]), np.array([x[1] for x in w])
    over = s["over"].to_numpy()
    in_over = (s.groupby(["match_id", "innings", "over"])["legal"].cumsum() - s["legal"]).to_numpy()
    left = np.where(over < a, 12.0, np.where(over <= b, np.clip((b - over + 1) * 6 - in_over, 0, 12), 0.0))
    s["surge_left"] = np.where(era, left, 0.0)
    s["surge_on"] = np.where(era & (over >= a) & (over <= b), 1.0, 0.0)
    # Controls that need no live input: the rule's era, and the part of the innings in
    # which the surge cannot have been called yet (it is allowed from the 11th over).
    s["surge_era"] = era.astype(float)
    s["surge_era_early"] = np.where(era & (over < 10), 1.0, 0.0)
    return s


bench = Bench()
windows = surge_windows()
print(f"power surge recorded for {len(windows)} Big Bash innings")
add = lambda s: add_surge(s, windows)          # noqa: E731
bench.run("14a: Big Bash power surge balls unused", add=add,
          inn1=INN1 + ["surge_left"], inn2=INN2 + ["surge_left"])
bench.run("14b: surge balls unused + surge in progress", add=add,
          inn1=INN1 + ["surge_left", "surge_on"], inn2=INN2 + ["surge_left", "surge_on"])
# Is 14a the surge itself, or just "Big Bash since 2020 plays differently"?
ERA = ["surge_era", "surge_era_early"]
c = bench.run("14c: surge-era terms only (no live input needed)", add=add, inn1=INN1 + ERA, inn2=INN2 + ERA)
bench.run("14d: surge-era terms + surge balls unused", add=add,
          inn1=INN1 + ERA + ["surge_left"], inn2=INN2 + ERA + ["surge_left"])
d_vs_c = Bench.compare(bench.predictions(TUNE, add=add, inn1=INN1 + ERA + ["surge_left"],
                                         inn2=INN2 + ERA + ["surge_left"]),
                       bench.predictions(TUNE, add=add, inn1=INN1 + ERA, inn2=INN2 + ERA))
print(f"    14d against 14c (what the surge state adds beyond the era): delta {d_vs_c['delta']:+.4f}, "
      f"P(better) {d_vs_c['p_better']:.2f}, BBL {d_vs_c['base_bbl']:.4f}->{d_vs_c['new_bbl']:.4f}")
if "exam" in sys.argv:
    # Chosen before looking: the era-only variant if it passed on tuning (it needs no
    # live input), otherwise 14a.
    cols = ERA if c["accepted"] else ["surge_left"]
    ex = Bench.compare(bench.predictions(EXAM, add=add, inn1=INN1 + cols, inn2=INN2 + cols), bench.baseline(EXAM))
    print(f"    EXAM 2023-2026 with {cols}: {ex['base']:.4f} -> {ex['new']:.4f} (delta {ex['delta']:+.4f}, "
          f"P(better) {ex['p_better']:.2f}) | IPL {ex['base_ipl']:.4f}->{ex['new_ipl']:.4f}  "
          f"BBL {ex['base_bbl']:.4f}->{ex['new_bbl']:.4f}")
base = bench.baseline(TUNE)
del bench
gc.collect()
if "14" in sys.argv:
    sys.exit(0)

# ---- 15: more matches -------------------------------------------------------------
missing = [c for c in EXTRA if not any((LEAGUES_DIR / c).glob("*.json"))]
if missing:
    ingest.download(LEAGUES_DIR, missing)
plus_dir = HERE.parent / "leagues" / "_data_plus"
if not (plus_dir / "matches.csv").exists():
    matches, balls = [], []
    for code in list(ingest.LEAGUES) + list(EXTRA):
        m, b = [], []
        ingest._read_dir(LEAGUES_DIR / code, code, m, b)
        if code == "t20s_male":
            keep = {x["match_id"] for x in m if x["team1"] in FULL_MEMBERS and x["team2"] in FULL_MEMBERS}
            m, b = [x for x in m if x["match_id"] in keep], [x for x in b if x["match_id"] in keep]
        print(f"  {code}: {len(m)} matches")
        matches += m
        balls += b
    ingest._write(matches, balls, plus_dir)
    del matches, balls
    gc.collect()

t = time.time()
plus = Bench(plus_dir)
res = Bench.compare(plus.predictions(TUNE), base)
res.update(name="15: + T20Is (full members), SMAT, MSL, CSA T20, Nepal PL", note="", seconds=round(time.time() - t))
log(res)
sys.exit(0)
