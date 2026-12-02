// The in-play model, same arithmetic as iplquant.models.engineer + InPlayModel.predict.
// Used by index.html in the browser and by check.js under Node.
(function (root) {
  const EPS = 1e-6, FULL = 120;

  // P(the side batting now wins). s: {league, prior, par, innings, score, wickets, balls, target}
  function winProb(model, s) {
    const left = FULL - s.balls, wl = 10 - s.wickets;
    if (left <= 0 || wl <= 0) throw new Error("innings is over");
    const need = s.innings === 2 ? s.target - s.score : NaN;
    if (s.innings === 2 && need <= 0) return 1;
    const parRate = s.par / 20, frac = s.balls / FULL, lb = Math.log(Math.max(left, 1));
    const pr = Math.min(Math.max(s.prior, EPS), 1 - EPS);
    const f = {wl: wl, frac: frac, lb: lb, pm_logit: Math.log(pr / (1 - pr))};
    f.rel_rate = s.balls > 0 ? s.score * 6 / s.balls - parRate : 0;
    f.proj_vs_par = s.score + left * (s.par / FULL) - s.par;
    f.pv_frac = f.proj_vs_par * frac;
    f.wl_frac = (wl - 10 + 4.5 * frac) * frac;
    f.rr_gap = Math.min(need * 6 / Math.max(left, 1), 36) - parRate;
    f.gap_x_lb = f.rr_gap * lb;
    f.rn_per_ball = need / Math.max(left, 1);
    f.rpw = need / Math.max(wl, 1);
    f.wl_x_lb = wl * lb;
    f.easy = Math.log(1 + Math.max(need, 0));
    f.target_vs_par = s.target - s.par;

    const m = model.innings[s.innings], n = m.cols.length;
    const known = model.leagues.includes(s.league);
    let z = m.intercept;
    for (let i = 0; i < m.coef.length; i++) {
      // an unknown league gets the training mix of leagues, which the scaler maps to zero
      const x = i < n ? f[m.cols[i]] : known ? +(model.leagues[i - n] === s.league) : m.mean[i];
      z += m.coef[i] * (x - m.mean[i]) / m.scale[i];
    }
    return 1 / (1 + Math.exp(-z));
  }

  // "12.3" -> 75 balls; null if it is not a T20 overs figure
  function oversToBalls(text) {
    const m = /^\s*(\d{1,2})(?:\.(\d))?\s*$/.exec(String(text));
    if (!m) return null;
    const o = +m[1], b = +(m[2] || 0);
    return b > 5 || o * 6 + b > FULL ? null : o * 6 + b;
  }

  const api = {winProb, oversToBalls};
  if (typeof module !== "undefined") module.exports = api; else root.T20 = api;
})(this);
