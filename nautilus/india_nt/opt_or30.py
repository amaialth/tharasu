"""Second Nifty option rule, on paper only, running beside IndexOptionsORB to collect real option prices.

  range 09:15-09:45 (30 minutes), buy the at-the-money call / put on the first break until 14:30,
  premium stop -30%, no target, no trailing or time exits, out at 15:15. One trade a day, one lot.

Why paper: research/options_model.py found it positive on ESTIMATED premiums only, and negative under harsher
time-decay assumptions. These trades are the check. It never mirrors orders to a broker, whatever the options
book's execution mode. Settings: opt30_enabled (1), opt30_stop_pct (30), opt30_max_premium (15000), opt30_max_premium_banknifty (30000).
"""

from __future__ import annotations

from datetime import time as dtime

from backend import exit_manager as em
from backend import paper_exits as px
from india_nt.opt_orb import IndexOptionsORB, IndexOptionsORBConfig

px.DEFAULTS.update({"opt30_enabled": "1", "opt30_stop_pct": "30", "opt30_max_premium": "15000",
                    "opt30_max_premium_banknifty": "30000"})
NAME = "OptionsOR30"
NO_TARGET = 10.0          # a target ten times the premium: never reached in a day


class OptionsOR30(IndexOptionsORB):
    OR_END = dtime(9, 45)

    def _cfg(self) -> dict:
        return {"on": px.setting("opt30_enabled") == "1", "lots": 1, "stop": float(px.setting("opt30_stop_pct")) / 100,
                "target": NO_TARGET - 1, "max_prem": float(px.setting(self._premium_key("opt30_max_premium"))), "cap": 0.0}

    def _capped(self, day: str, cap: float) -> bool:
        return False                                  # one trade a day, its loss already limited by the stop

    def _exit_rules(self) -> em.ExitRules:
        return em.ExitRules(mode="fixed")

    def _exec(self, *args, **kwargs) -> None:
        return None                                   # paper test: nothing goes to the execution router
