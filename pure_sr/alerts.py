"""Alerts fire only when a setup moves to a higher stage, never repeatedly for the same one."""
from __future__ import annotations

import logging

log = logging.getLogger("pure_sr")
APPROACH, REACHED, REJECTION, CONFIRMED = 1, 2, 3, 4


class Alerts:
    def __init__(self, storage):
        self.db = storage
        self._stage: dict = {}     # (symbol, combo, side) -> (zone id, highest stage alerted)

    def system(self, text, level="system"):
        (log.warning if level in ("warning", "error") else log.info)(text)
        self.db.add_alert(level, 0, "", text)

    def trade(self, symbol, text, ok=True):
        log.info("%s %s", symbol, text)
        self.db.add_alert("trade" if ok else "warning", 0, symbol, text)

    def setup(self, key, zone_id, stage: int, symbol, text) -> bool:
        old_zone, high = self._stage.get(key, (None, 0))
        if zone_id != old_zone or stage == 0:
            high = 0
        fire = stage > high
        self._stage[key] = (zone_id, max(high, stage))
        if fire:
            self.db.add_alert("setup", stage, symbol, text)
        return fire
