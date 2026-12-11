"""CoinGecko Pro API client (stdlib only).

All market data in this project comes from CoinGecko. The API key is read
only from the COINGECKO_API_KEY environment variable and is never logged,
printed, or written to any output.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request

BASE = "https://pro-api.coingecko.com/api/v3"
INCLUDE = "base_token,quote_token,dex"


class CoinGeckoError(RuntimeError):
    pass


class CoinGecko:
    def __init__(self, api_key: str | None = None, timeout: int = 30):
        self.api_key = api_key or os.environ.get("COINGECKO_API_KEY", "").strip()
        if not self.api_key:
            raise CoinGeckoError(
                "COINGECKO_API_KEY is not set. Export your CoinGecko Pro API key first."
            )
        self.timeout = timeout
        self.calls = 0

    def get(self, path: str, params: dict | None = None):
        url = BASE + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        req = urllib.request.Request(
            url,
            headers={
                "x-cg-pro-api-key": self.api_key,
                "accept": "application/json",
                "User-Agent": "solana-pool-signal-screener/1.0",
            },
        )
        self.calls += 1
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")[:300]
            raise CoinGeckoError(f"CoinGecko HTTP {e.code} for {path}: {body}") from e
        except urllib.error.URLError as e:
            raise CoinGeckoError(f"CoinGecko request failed for {path}: {e.reason}") from e

    # -- pool universe ----------------------------------------------------
    def top_volume_pools(self, pages: int = 3) -> list[dict]:
        out = []
        for page in range(1, pages + 1):
            payload = self.get(
                "/onchain/networks/solana/pools",
                {"sort": "h24_volume_usd_desc", "page": page, "include": INCLUDE},
            )
            out.extend(flatten_pools(payload, source="top-volume"))
        return out

    def trending_pools(self) -> list[dict]:
        payload = self.get(
            "/onchain/networks/solana/trending_pools", {"include": INCLUDE}
        )
        return flatten_pools(payload, source="trending")

    def new_pools(self) -> list[dict]:
        payload = self.get("/onchain/networks/solana/new_pools", {"include": INCLUDE})
        return flatten_pools(payload, source="new")

    def megafilter_pools(self, pages: int = 2) -> list[dict]:
        """Analyst-plan megafilter endpoint: broad Solana pool discovery.

        Server-side filter parameter names vary by plan/version, so this
        client treats megafilter as a discovery source and applies every
        user filter locally and deterministically (see scoring.apply_filters).
        That keeps results reproducible regardless of server-side semantics.
        """
        out = []
        for page in range(1, pages + 1):
            payload = self.get(
                "/onchain/pools/megafilter",
                {
                    "networks": "solana",
                    "sort": "h24_volume_usd_desc",
                    "page": page,
                    "include": INCLUDE,
                },
            )
            out.extend(flatten_pools(payload, source="megafilter"))
        return out

    def pool(self, address: str) -> dict | None:
        payload = self.get(
            f"/onchain/networks/solana/pools/{address}", {"include": INCLUDE}
        )
        pools = flatten_pools(payload, source="lookup")
        return pools[0] if pools else None

    def pool_ohlcv(self, address: str, timeframe: str = "hour", limit: int = 48):
        payload = self.get(
            f"/onchain/networks/solana/pools/{address}/ohlcv/{timeframe}",
            {"aggregate": 1, "limit": limit},
        )
        rows = (
            payload.get("data", {}).get("attributes", {}).get("ohlcv_list", [])
            if isinstance(payload, dict)
            else []
        )
        candles = [
            {
                "ts": int(r[0]),
                "open": float(r[1]),
                "high": float(r[2]),
                "low": float(r[3]),
                "close": float(r[4]),
                "volume_usd": float(r[5]),
            }
            for r in rows
            if len(r) >= 6
        ]
        candles.sort(key=lambda c: c["ts"])  # API returns newest first
        return candles

    def token_info(self, mint: str) -> dict:
        payload = self.get(f"/onchain/networks/solana/tokens/{mint}/info")
        attrs = payload.get("data", {}).get("attributes", {})
        return {
            "address": attrs.get("address"),
            "name": attrs.get("name"),
            "symbol": attrs.get("symbol"),
            "decimals": attrs.get("decimals"),
            "gt_score": attrs.get("gt_score"),
            "holders": (attrs.get("holders") or {}).get("count"),
            "mint_authority": attrs.get("mint_authority"),
            "freeze_authority": attrs.get("freeze_authority"),
            "coingecko_coin_id": attrs.get("coingecko_coin_id"),
        }

    def universe(self, pages: int = 3, megafilter_pages: int = 2) -> list[dict]:
        """Merge every discovery source, dedupe by pool address."""
        merged: dict[str, dict] = {}
        sources = (
            self.top_volume_pools(pages)
            + self.trending_pools()
            + self.new_pools()
            + self.megafilter_pools(megafilter_pages)
        )
        for pool in sources:
            addr = pool["address"]
            if addr in merged:
                merged[addr]["sources"] = sorted(
                    set(merged[addr]["sources"]) | set(pool["sources"])
                )
            else:
                merged[addr] = pool
        return list(merged.values())


def _f(value, default=None):
    try:
        if value is None:
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def flatten_pools(payload: dict, source: str) -> list[dict]:
    """Flatten CoinGecko's data+included graph into plain pool dicts."""
    if not isinstance(payload, dict):
        return []
    data = payload.get("data") or []
    if isinstance(data, dict):
        data = [data]
    included = {item.get("id"): item for item in payload.get("included") or []}
    pools = []
    for item in data:
        attrs = item.get("attributes") or {}
        rel = item.get("relationships") or {}

        def rel_attrs(name):
            ref = (rel.get(name) or {}).get("data") or {}
            inc = included.get(ref.get("id")) or {}
            return ref.get("id", ""), inc.get("attributes") or {}

        base_id, base = rel_attrs("base_token")
        quote_id, quote = rel_attrs("quote_token")
        dex_id, dex = rel_attrs("dex")
        changes = attrs.get("price_change_percentage") or {}
        volumes = attrs.get("volume_usd") or {}
        txs = attrs.get("transactions") or {}

        def tx(window, field):
            return int((txs.get(window) or {}).get(field) or 0)

        pools.append(
            {
                "address": attrs.get("address") or "",
                "name": attrs.get("name") or "",
                "dex": dex.get("name") or dex_id or "unknown",
                "base_symbol": base.get("symbol") or (attrs.get("name") or "?").split("/")[0].strip(),
                "quote_symbol": quote.get("symbol") or "",
                "base_mint": base.get("address") or base_id.removeprefix("solana_"),
                "quote_mint": quote.get("address") or quote_id.removeprefix("solana_"),
                "price_usd": _f(attrs.get("base_token_price_usd")),
                "reserve_usd": _f(attrs.get("reserve_in_usd"), 0.0),
                "fdv_usd": _f(attrs.get("fdv_usd")),
                "market_cap_usd": _f(attrs.get("market_cap_usd")),
                "pool_created_at": attrs.get("pool_created_at"),
                "change": {k: _f(changes.get(k), 0.0) for k in ("m5", "m15", "m30", "h1", "h6", "h24")},
                "volume": {k: _f(volumes.get(k), 0.0) for k in ("m5", "m15", "m30", "h1", "h6", "h24")},
                "tx": {
                    w: {
                        "buys": tx(w, "buys"),
                        "sells": tx(w, "sells"),
                        "buyers": tx(w, "buyers"),
                        "sellers": tx(w, "sellers"),
                        "unique_traders": tx(w, "unique_traders"),
                    }
                    for w in ("m5", "m15", "m30", "h1", "h6", "h24")
                },
                "sources": [source],
            }
        )
    return [p for p in pools if p["address"]]
