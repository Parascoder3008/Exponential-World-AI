"""Write web/model.json: the in-play model as plain numbers, for the web page.

    python web/build.py          (after `ipl train` or `ipl refresh`)

The in-play model is a scaled logistic regression per innings, so the page can run it
exactly with a few lines of JavaScript and no server. `node web/check.js` compares the
page's arithmetic with this model on the test rows written here.
"""
import itertools
import json
from pathlib import Path

from iplquant.models import Bundle

LEAGUE_NAMES = {"ipl": "IPL", "bbl": "Big Bash", "psl": "PSL", "cpl": "CPL", "sat": "SA20",
                "ilt": "ILT20", "mlc": "MLC", "bpl": "BPL", "lpl": "LPL", "ntb": "Vitality Blast",
                "ssm": "Super Smash"}


def main() -> None:
    b = Bundle.load()
    m, st = b.inplay, b.state
    out = {"trained_through": str(b.trained_through), "leagues": list(m.leagues),
           "league_names": LEAGUE_NAMES, "innings": {}, "venues": {}, "league_par": {}}
    for inn in (1, 2):
        scaler, lr = m.models[inn][0], m.models[inn][1]
        out["innings"][inn] = {"cols": m.cols(inn), "mean": scaler.mean_.tolist(),
                               "scale": scaler.scale_.tolist(), "coef": lr.coef_[0].tolist(),
                               "intercept": float(lr.intercept_[0])}
    venues = dict(st.venue_league)          # copy: par_score adds unknown grounds to the state
    for lg in m.leagues:
        out["league_par"][lg] = round(st.par_score("(no ground chosen)", lg), 1)
        out["venues"][lg] = sorted([v, round(st.par_score(v, lg), 1)] for v, l in venues.items() if l == lg)
    tests = []
    for lg, prior, par in itertools.product(("ipl", "bbl", None), (0.35, 0.6), (150.0, 185.0)):
        for score, wk, balls in ((0, 0, 0), (52, 2, 55), (118, 2, 93), (160, 8, 119)):
            tests.append({"league": lg, "prior": prior, "par": par, "innings": 1, "score": score,
                          "wickets": wk, "balls": balls, "target": None,
                          "p": b.inplay_prob(1, score, wk, balls, prior, par, None, lg)})
        for score, wk, balls, target in ((4, 0, 7, 139), (96, 3, 72, 181), (150, 9, 114, 172), (20, 4, 30, 221)):
            tests.append({"league": lg, "prior": prior, "par": par, "innings": 2, "score": score,
                          "wickets": wk, "balls": balls, "target": target,
                          "p": b.inplay_prob(2, score, wk, balls, prior, par, target, lg)})
    out["tests"] = tests
    path = Path(__file__).with_name("model.json")
    path.write_text(json.dumps(out, separators=(",", ":")), encoding="utf-8")
    print(f"{path}: trained through {out['trained_through']}, {len(tests)} test rows, "
          f"{sum(len(v) for v in out['venues'].values())} grounds")


if __name__ == "__main__":
    main()
