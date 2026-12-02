"""Ball-by-ball dynamic programme (the WASP idea): win probability from per-ball outcome
rates rather than from match results.

The logistic in-play model learns from ~5,000 match outcomes. This learns the chance of
each ball outcome (runs 0..12, wicket or not) for every (innings, over, wickets down)
from ~1.2M legal balls, then works out exactly what those rates imply:

* chase: P(reach the target) for every (balls bowled, wickets down, runs needed);
* first innings: the distribution of runs still to come, combined with the chase table
  at the resulting target.

A match's scoring level comes from its par score: the rates are exponentially tilted
(p(x) * exp(theta * x), renormalised) until the expected first-innings total equals par.
Only score-line inputs, so the live bot can serve it.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

R = 12                                   # runs per legal ball (incl. extras before it), capped
RMAX = 420                               # runs-needed axis; needing more than this = lost
YMAX = 320                               # first-innings runs-still-to-come axis
THETAS = np.linspace(-0.15, 0.15, 31)    # tilt grid: expected totals ~120 to ~230
ALPHA = 100.0                            # pseudo-counts when shrinking a cell to its parent


def ball_steps(s: pd.DataFrame) -> pd.DataFrame:
    """One row per legal ball: runs scored (with any extras bowled before it), whether a
    wicket fell, and wickets down when it started."""
    g = s.groupby(["match_id", "innings", "balls_bowled"], sort=False)
    t = g.agg(runs=("runs_total", "sum"), wk=("wicket", "max"), w=("wickets", "min")).reset_index()
    t["runs"] = t["runs"].clip(0, R).astype(int)
    t["wk"] = t["wk"].clip(0, 1).astype(int)
    return t


def fit_rates(s: pd.DataFrame) -> np.ndarray:
    """P[innings-1, over, wickets down, runs, wicket], smoothed (over, w) -> (over, w//2) -> over."""
    t = ball_steps(s)
    t = t[(t["w"] <= 9) & (t["balls_bowled"] < 120)]
    inn, ov, w = t["innings"].to_numpy() - 1, t["balls_bowled"].to_numpy() // 6, t["w"].to_numpy()
    out = t["runs"].to_numpy() * 2 + t["wk"].to_numpy()
    K = (R + 1) * 2
    n = np.zeros((2, 20, 10, K))
    np.add.at(n, (inn, ov, w, out), 1.0)
    over = n.sum(2, keepdims=True)
    over = (over + 1.0) / (over + 1.0).sum(-1, keepdims=True)            # (2, 20, 1, K)
    wb = n.reshape(2, 20, 5, 2, K).sum(3)                                 # (2, 20, 5, K)
    wb = (wb + ALPHA * over) / (wb.sum(-1, keepdims=True) + ALPHA)
    wb = np.repeat(wb, 2, axis=2)                                         # back to 10
    p = (n + ALPHA * wb) / (n.sum(-1, keepdims=True) + ALPHA)
    return p.reshape(2, 20, 10, R + 1, 2)


def _tilt(p: np.ndarray, theta: float) -> np.ndarray:
    q = p * np.exp(theta * np.arange(R + 1))[:, None]
    return q / q.sum((-2, -1), keepdims=True)


def _shift(a: np.ndarray, x: int, fill: float) -> np.ndarray:
    """a[..., i] -> a[..., i - x] along the last axis (out[i] = a[i - x])."""
    if x == 0:
        return a
    out = np.empty_like(a)
    out[..., :x] = fill
    out[..., x:] = a[..., :-x]
    return out


def chase_table(p2: np.ndarray) -> np.ndarray:
    """V[k, w, r]: P(chasing side wins) with k legal balls bowled, w down, r runs needed
    (r = 0 means already there). A tie (r = 1 when the innings ends) counts as 0.5."""
    end = np.zeros(RMAX + 1)
    end[0], end[1] = 1.0, 0.5
    V = np.empty((121, 11, RMAX + 1))
    V[:, 10] = end
    V[120] = end
    # needing r and scoring x leaves max(r - x, 0); index 0 is a win
    left = [np.maximum(np.arange(RMAX + 1) - x, 0) for x in range(R + 1)]
    for k in range(119, -1, -1):
        pk = p2[k // 6]                                     # (10, R+1, 2)
        acc = np.zeros((10, RMAX + 1))
        for d in (0, 1):
            nxt = V[k + 1, d:d + 10]                        # (10, RMAX+1)
            for x in range(R + 1):
                acc += pk[:, x, d][:, None] * nxt[:, left[x]]
        V[k, :10] = acc
    return V


def to_come_table(p1: np.ndarray) -> np.ndarray:
    """A[k, w, y]: P(y more runs in the first innings) from (k balls bowled, w down)."""
    A = np.zeros((121, 11, YMAX + 1))
    A[:, 10, 0] = 1.0
    A[120, :, 0] = 1.0
    for k in range(119, -1, -1):
        pk = p1[k // 6]
        acc = np.zeros((10, YMAX + 1))
        for d in (0, 1):
            nxt = A[k + 1, d:d + 10]
            for x in range(R + 1):
                acc += pk[:, x, d][:, None] * _shift(nxt, x, 0.0)
        A[k, :10] = acc
    return A


class Wasp:
    """Tables for every tilt on the grid; ``prob(states)`` reads them for a frame of states."""

    def fit(self, s: pd.DataFrame) -> "Wasp":
        P = fit_rates(s)
        self.win1, self.win2, self.mean_total = [], [], []
        ys = np.arange(YMAX + 1)
        for th in THETAS:
            p1 = np.stack([_tilt(P[0, o], th) for o in range(20)])
            p2 = np.stack([_tilt(P[1, o], th) for o in range(20)])
            V = chase_table(p2)
            A = to_come_table(p1)
            self.mean_total.append(float(A[0, 0] @ ys))
            # first innings: P(side batting first wins | k, w, score s)
            sgrid = np.arange(YMAX + 1)
            idx = np.minimum(sgrid[None, :] + ys[:, None] + 1, RMAX)      # (y, s) -> target
            M = 1.0 - V[0, 0][idx]
            self.win1.append((A.reshape(-1, YMAX + 1) @ M).reshape(121, 11, YMAX + 1))
            self.win2.append(V)
        self.win1, self.win2 = np.stack(self.win1), np.stack(self.win2)
        self.mean_total = np.array(self.mean_total)
        return self

    def _theta_pos(self, par: np.ndarray) -> np.ndarray:
        """Fractional index into THETAS whose expected first-innings total is ``par``."""
        return np.interp(par, self.mean_total, np.arange(len(THETAS)))

    def prob(self, s: pd.DataFrame, sigma: float = 0.0) -> np.ndarray:
        """``sigma`` (in tilt-grid steps of 0.01): uncertainty about this match's scoring
        level. The tables are averaged over a normal spread of tilts around the par one,
        which widens the iid-ball model's too-narrow spread of outcomes."""
        pos = self._theta_pos(s["par"].to_numpy(dtype=float))
        k = np.clip(120 - s["balls_left"].to_numpy(), 0, 120).astype(int)
        w = np.clip(10 - s["wickets_left"].to_numpy(), 0, 10).astype(int)
        inn = s["innings"].to_numpy()
        sc = np.clip(np.nan_to_num(s["score"].to_numpy(dtype=float)), 0, YMAX).astype(int)
        rn = np.clip(np.nan_to_num(s["runs_needed"].to_numpy(dtype=float)), 0, RMAX).astype(int)
        grid = np.arange(len(THETAS))
        if sigma > 0:
            wt = np.exp(-0.5 * ((grid[None, :] - pos[:, None]) / sigma) ** 2)
        else:   # linear interpolation between the two nearest tilts
            wt = np.maximum(1 - np.abs(grid[None, :] - pos[:, None]), 0)
        wt /= wt.sum(1, keepdims=True)
        p = np.zeros(len(s))
        for j in grid:
            p += wt[:, j] * np.where(inn == 1, self.win1[j, k, w, sc], self.win2[j, k, w, rn])
        return p


def add_dp(sigma: float = 0.0):
    """Harness ``fold``: tables learned from the training seasons only."""
    def fold(train: pd.DataFrame, test: pd.DataFrame):
        wasp = Wasp().fit(train)
        out = []
        for d in (train, test):
            d = d.copy()
            p = np.clip(wasp.prob(d, sigma), 1e-4, 1 - 1e-4)
            d["dp"] = np.log(p / (1 - p))
            out.append(d)
        return tuple(out)
    return fold


if __name__ == "__main__":
    # self-check on toy rates: every ball a single, no wickets
    p = np.zeros((20, 10, R + 1, 2))
    p[:, :, 1, 0] = 1.0
    V = chase_table(p)
    assert V[0, 0, 120] == 1.0 and V[0, 0, 121] == 0.5 and V[0, 0, 122] == 0.0
    A = to_come_table(p)
    assert A[0, 0, 120] == 1.0 and A[60, 0, 60] == 1.0
    print("ok")
