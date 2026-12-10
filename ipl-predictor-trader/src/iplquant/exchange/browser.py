"""Drive the exchange page in a real browser (Playwright).

The browser runs with a persistent profile folder, so you log in once by hand and the
login is remembered on your computer. This module never types a password.
"""
from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass
from pathlib import Path

from .config import SiteConfig

DEFAULT_PROFILE = Path.home() / ".iplquant" / "browser-profile"
_NUM = re.compile(r"\d+(?:\.\d+)?")

# All reads happen in one round trip so prices and score come from the same instant.
# With ``market`` set, runner names and prices are looked up inside the block whose
# heading is that text ("Match Odds"), not the whole page: sites stack several markets
# with identical rows, and a bookmaker market under the same team names must never be
# read as exchange prices. ``suspended`` is the word the site prints over a market it
# has suspended; prices under it are stale, so they are reported as missing.
_READ_JS = """
(sel) => {
  // innerText keeps a price and the amount beside it on separate lines, but only for an
  // element that is displayed; for a hidden one it glues "2.84" and "5450K" into one
  // number. So a hidden element is read as its text nodes joined by newlines.
  const text = (e) => { const t = e.getClientRects().length ? (e.innerText || '').trim() : '';
    if (t) return t;
    const w = document.createTreeWalker(e, NodeFilter.SHOW_TEXT), parts = [];
    while (w.nextNode()) { const v = w.currentNode.textContent.trim(); if (v) parts.push(v); }
    return parts.join('\\n'); };
  const txt = (s, root) => { if (!s || !root) return null; const e = root.querySelector(s);
                             return e ? text(e) : null; };
  let root = document;
  if (sel.market) {
    const want = sel.market.trim().toLowerCase();
    const head = [...document.querySelectorAll('span,div,p,h1,h2,h3,h4,h5,button,a')].find(
      e => e.children.length === 0 && (e.textContent || '').trim().toLowerCase() === want);
    root = null;
    for (let p = head; p && !root; p = p.parentElement) if (p.querySelector(sel.names[0])) root = p;
  }
  const live = !(sel.suspended && root && root !== document &&
                 (root.innerText || '').toLowerCase().includes(sel.suspended.toLowerCase()));
  const price = (s) => live ? txt(s, root) : null;
  return {names: sel.names.map(s => txt(s, root)), back: sel.back.map(price), lay: sel.lay.map(price),
          score: txt(sel.score, document),
          matched: sel.matched ? document.querySelectorAll(sel.matched).length : null};
}
"""


_TEXT_JS = ("(s) => { const e = document.querySelector(s); "
            "return e ? (e.innerText || e.textContent || '').trim() : null; }")


# The 20-over runs line ("20 Over Runs DC Adv  155 100  158 100"): the row whose label
# starts with "20 over runs", read as [no, yes]. Found by its text, so it needs no selector.
_LINE_JS = r"""
() => {
  for (const e of document.querySelectorAll('span,div,p')) {
    if (e.children.length || !e.getClientRects().length) continue;
    if (!/^20 over runs?\b/i.test((e.textContent || '').trim())) continue;
    let row = e;
    for (let i = 0; i < 6 && row.parentElement; i++) {
      row = row.parentElement;
      const n = row.innerText.replace(e.textContent, '').match(/\b\d{2,3}\b/g) || [];
      if (n.length >= 3) return [+n[0], +n[2]];
    }
  }
  return null;
}
"""


def in_frame(selector: str) -> bool:
    return bool(selector) and selector.startswith("frame[")


def frame_text(page, selector: str) -> str | None:
    """Text of an element inside an embedded frame, written 'frame[host] css'. Sites
    often show the scorecard in a frame from another host, which the page's own
    document cannot see into."""
    host, _, css = selector[6:].partition("] ")
    for f in page.frames:
        if f is not page.main_frame and host in f.url:
            try:
                text = f.evaluate(_TEXT_JS, css)
            except Exception:  # noqa: BLE001 - a frame can vanish mid-read
                text = None
            if text is not None:
                return text
    return None


def parse_price(text: str | None) -> float | None:
    """'2.04', '2.04\\n£1,203' -> 2.04; '', '-', None -> None."""
    if not text:
        return None
    m = _NUM.search(text.replace(",", ""))
    if not m:
        return None
    v = float(m.group())
    return v if 1.0 < v <= 1000.0 else None


@dataclass
class Snapshot:
    ts: float
    names: list
    back: list
    lay: list
    score_text: str | None
    matched_count: int | None = None

    @property
    def priced(self) -> bool:
        return all(v is not None for v in self.back + self.lay)


@dataclass
class PlaceResult:
    ok: bool
    reason: str = ""
    confirmed: bool = False
    filled_odds: float | None = None   # price actually matched, when the page shows it


_AT_PRICE = re.compile(r"@\s*(\d+(?:\.\d+)?)")


def fill_price(text: str | None) -> float | None:
    """'Matched: BACK X @ 3.50 stake 100' -> 3.5. Only trusts a price written after '@'."""
    if not text:
        return None
    m = _AT_PRICE.search(text)
    return float(m.group(1)) if m and 1.0 < float(m.group(1)) <= 1000 else None


class BrowserExchange:
    def __init__(self, cfg: SiteConfig, profile_dir: str | Path | None = None,
                 headless: bool = False, executable_path: str | None = None):
        self.cfg = cfg
        self.profile_dir = Path(profile_dir) if profile_dir else DEFAULT_PROFILE
        self.headless = headless
        self.executable_path = executable_path or os.environ.get("IPLQUANT_CHROME")
        self._pw = self._ctx = self.page = None

    # ---- lifecycle ---------------------------------------------------------
    def start(self) -> "BrowserExchange":
        from playwright.sync_api import sync_playwright
        self._pw = sync_playwright().start()
        kw = {"headless": self.headless}
        if self.executable_path:
            kw["executable_path"] = self.executable_path
        # A profile folder can be open in one browser only. When two matches overlap (a
        # double-header) the second bot gets a folder of its own, logged in separately.
        for n in range(1, 4):
            d = self.profile_dir if n == 1 else self.profile_dir.with_name(f"{self.profile_dir.name}-{n}")
            d.mkdir(parents=True, exist_ok=True)
            try:
                self._ctx = self._pw.chromium.launch_persistent_context(str(d), **kw)
                break
            except Exception as e:  # noqa: BLE001
                if "existing browser session" not in str(e) or n == 3:
                    raise
        self.page = self._ctx.pages[0] if self._ctx.pages else self._ctx.new_page()
        if self.cfg.url:
            self.page.goto(self.cfg.url)
        return self

    def attach(self, page) -> "BrowserExchange":
        """Use an existing Playwright page (tests, or a browser you started yourself)."""
        self.page = page
        return self

    def close(self) -> None:
        for obj in (self._ctx, self._pw):
            try:
                if obj is not None:
                    obj.close() if obj is self._ctx else obj.stop()
            except Exception:  # noqa: BLE001 - closing must never raise
                pass

    # ---- reading -----------------------------------------------------------
    def read(self) -> Snapshot:
        c = self.cfg
        groups = {"names": c.runner_name, "back": c.back_price, "lay": c.lay_price}

        def top(s):
            return None if in_frame(s) else (s or None)
        raw = self.page.evaluate(_READ_JS, {**{k: [top(s) for s in v] for k, v in groups.items()},
                                            "score": top(c.score), "matched": c.bet_matched or None,
                                            "market": c.market_title or None,
                                            "suspended": c.suspended_text or None})
        for k, sels in groups.items():
            for i, s in enumerate(sels):
                if in_frame(s):
                    raw[k][i] = frame_text(self.page, s)
        if in_frame(c.score):
            raw["score"] = frame_text(self.page, c.score)
        return Snapshot(ts=time.time(), names=raw["names"],
                        back=[parse_price(x) for x in raw["back"]],
                        lay=[parse_price(x) for x in raw["lay"]],
                        score_text=raw["score"], matched_count=raw["matched"])

    def runs_line(self) -> float | None:
        """The first-innings runs line, if the page lists a "20 Over Runs" market: the
        middle of its no and yes numbers. None when there is none or it does not look
        like a T20 total."""
        try:
            pair = self.page.evaluate(_LINE_JS)
        except Exception:  # noqa: BLE001 - a page mid-navigation
            return None
        if not pair or not (80 <= pair[0] <= pair[1] <= 300 and pair[1] - pair[0] <= 10):
            return None
        return (pair[0] + pair[1]) / 2

    # ---- placing -----------------------------------------------------------
    def _matched(self) -> int:
        return self.page.locator(self.cfg.bet_matched).count() if self.cfg.bet_matched else 0

    def place(self, runner: int, side: str, odds: float, stake: float,
              timeout: float = 8.0) -> PlaceResult:
        """Back or lay ``runner`` (0 or 1). Returns ok only when the click sequence
        completed; ``confirmed`` is True only when the page showed a new matched bet."""
        c, pg = self.cfg, self.page
        if side not in ("back", "lay"):
            raise ValueError("side must be back or lay")
        before = self._matched()
        try:
            pg.click((c.back_price if side == "back" else c.lay_price)[runner], timeout=3000)
            if c.odds_input:
                pg.fill(c.odds_input, f"{odds:.2f}", timeout=3000)
            pg.fill(c.stake_input, f"{stake:.2f}", timeout=3000)
            pg.click(c.place_button, timeout=3000)
            if c.confirm_button:
                try:
                    pg.click(c.confirm_button, timeout=2000)
                except Exception:  # noqa: BLE001 - optional step
                    pass
        except Exception as e:  # noqa: BLE001
            self._cancel()
            return PlaceResult(False, f"click failed: {type(e).__name__}")
        if not c.bet_matched:
            return PlaceResult(True, "placed; this site config cannot confirm a match", False)
        end = time.time() + timeout
        while time.time() < end:
            if self._matched() > before:
                last = self.page.locator(self.cfg.bet_matched).nth(before)
                try:
                    text = last.inner_text(timeout=1000)
                except Exception:  # noqa: BLE001
                    text = None
                return PlaceResult(True, "matched", True, fill_price(text))
            pg.wait_for_timeout(100)
        self._cancel()
        return PlaceResult(False, "not matched in time")

    def _cancel(self) -> None:
        if self.cfg.slip_cancel:
            try:
                self.page.click(self.cfg.slip_cancel, timeout=1000)
            except Exception:  # noqa: BLE001
                pass
