"""Watchlist + decision journal (plain JSON files the user owns).

The journal is the accountability loop traders actually skip: record why a
pool screened well (score, reasons, flags, price) at decision time, then
review later against the live CoinGecko price. Paper-trading discipline,
no funds move.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone


def _load(path: str, default):
    if os.path.exists(path):
        with open(path) as fh:
            return json.load(fh)
    return default


def _save(path: str, data) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w") as fh:
        json.dump(data, fh, indent=2)


class Watchlist:
    def __init__(self, path: str = "watchlist.json"):
        self.path = path
        self.items: list[dict] = _load(path, [])

    def add(self, pool: dict) -> bool:
        if any(i["address"] == pool["address"] for i in self.items):
            return False
        self.items.append(
            {
                "address": pool["address"],
                "name": pool["name"],
                "dex": pool["dex"],
                "base_mint": pool["base_mint"],
                "added_at": datetime.now(timezone.utc).isoformat(),
                "score_at_add": pool["signal"]["score"],
                "price_at_add": pool["price_usd"],
            }
        )
        _save(self.path, self.items)
        return True

    def remove(self, address: str) -> bool:
        before = len(self.items)
        self.items = [i for i in self.items if i["address"] != address]
        _save(self.path, self.items)
        return len(self.items) < before


class Journal:
    def __init__(self, path: str = "journal.json"):
        self.path = path
        self.entries: list[dict] = _load(path, [])

    def record(self, pool: dict, note: str = "") -> dict:
        entry = {
            "recorded_at": datetime.now(timezone.utc).isoformat(),
            "address": pool["address"],
            "name": pool["name"],
            "dex": pool["dex"],
            "base_mint": pool["base_mint"],
            "price_usd": pool["price_usd"],
            "reserve_usd": pool["reserve_usd"],
            "score": pool["signal"]["score"],
            "label": pool["signal"]["label"],
            "components": pool["signal"]["components"],
            "reasons": pool["signal"]["reasons"],
            "risk_flags": pool["signal"]["risk_flags"],
            "note": note,
        }
        self.entries.append(entry)
        _save(self.path, self.entries)
        return entry

    def review(self, cg) -> list[dict]:
        """Compare each journal entry to the pool's current CoinGecko price."""
        out = []
        for e in self.entries:
            current = cg.pool(e["address"])
            row = dict(e)
            if current and e["price_usd"] and current["price_usd"]:
                row["current_price_usd"] = current["price_usd"]
                row["change_since_record_pct"] = round(
                    (current["price_usd"] / e["price_usd"] - 1) * 100, 2
                )
            else:
                row["current_price_usd"] = None
                row["change_since_record_pct"] = None
            out.append(row)
        return out
