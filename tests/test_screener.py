"""Offline unit tests — no API key, no network. Run: python3 -m pytest tests/
or plain: python3 tests/test_screener.py"""
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from pool_screener.coingecko import flatten_pools
from pool_screener.scoring import (
    PRESETS,
    Filters,
    analyze_ohlcv,
    apply_filters,
    enrich,
    position_size,
    score_pool,
)

NOW = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)


def make_pool(**over):
    pool = {
        "address": "Pool1111111111111111111111111111111111111",
        "name": "ABC / SOL",
        "dex": "orca",
        "base_symbol": "ABC",
        "quote_symbol": "SOL",
        "base_mint": "Mint111",
        "quote_mint": "So111",
        "price_usd": 1.5,
        "reserve_usd": 2_000_000,
        "fdv_usd": 20_000_000,
        "market_cap_usd": 18_000_000,
        "pool_created_at": (NOW - timedelta(days=90)).isoformat(),
        "change": {"m5": 0.3, "m15": 0.8, "m30": 1.2, "h1": 3.0, "h6": 6.0, "h24": 12.0},
        "volume": {"m5": 5_000, "m15": 15_000, "m30": 30_000,
                   "h1": 60_000, "h6": 400_000, "h24": 1_500_000},
        "tx": {w: {"buys": 600, "sells": 400, "buyers": 300, "sellers": 200,
                   "unique_traders": 450}
               for w in ("m5", "m15", "m30", "h1", "h6", "h24")},
        "sources": ["test"],
    }
    pool.update(over)
    return pool


def test_healthy_pool_scores_strong():
    s = score_pool(make_pool(), now=NOW)
    assert s["score"] >= 70, s
    assert s["label"] == "Strong signal"
    assert s["reasons"] and not s["risk_flags"]


def test_thin_new_parabolic_pool_is_flagged():
    pool = make_pool(
        reserve_usd=8_000,
        pool_created_at=(NOW - timedelta(minutes=20)).isoformat(),
        change={"m5": 9, "m15": 40, "m30": 90, "h1": 180, "h6": 400, "h24": 900},
        volume={"m5": 1, "m15": 1, "m30": 1, "h1": 1, "h6": 1, "h24": 400_000},
    )
    s = score_pool(pool, now=NOW)
    assert s["score"] < 55, s
    joined = " ".join(s["risk_flags"])
    assert "thin liquidity" in joined and "parabolic" in joined


def test_score_bounds_and_components():
    s = score_pool(make_pool(reserve_usd=0), now=NOW)
    assert 0 <= s["score"] <= 100
    assert set(s["components"]) == {
        "liquidity", "turnover", "momentum", "buy_pressure", "maturity"}


def test_filters_and_presets():
    good = enrich(make_pool(), now=NOW)
    thin = enrich(make_pool(address="Pool2", reserve_usd=1_000), now=NOW)
    stable = enrich(make_pool(address="Pool3", base_symbol="USDC",
                              quote_symbol="USDT", name="USDC / USDT"), now=NOW)
    kept = apply_filters([good, thin, stable], Filters())
    assert [p["address"] for p in kept] == [good["address"]]
    for name, preset in PRESETS.items():
        assert preset["filters"].min_liquidity_usd > 0, name


def test_position_size_risk_vs_impact():
    # Deep pool: risk budget binds. $1000 acct, 1% risk, 10% stop -> $100 size.
    r = position_size(1000, 1, 10, reserve_usd=5_000_000)
    assert r["recommended_size_usd"] == 100.0
    assert r["binding_constraint"] == "risk budget"
    assert r["max_loss_at_stop_usd"] == 10.0
    # Thin pool: impact cap binds well below the risk size.
    r = position_size(100_000, 2, 5, reserve_usd=20_000, max_impact_pct=1.0)
    assert r["binding_constraint"] == "liquidity impact"
    assert r["recommended_size_usd"] < 200
    assert r["estimated_impact_pct"] <= 1.01


def test_ohlcv_analysis():
    candles = [{"ts": i, "open": 100 + i, "high": 101 + i, "low": 99 + i,
                "close": 100 + i, "volume_usd": 1000} for i in range(30)]
    a = analyze_ohlcv(candles)
    assert a["candles"] == 30 and "uptrend" in a["trend"]
    assert a["rsi_14"] == 100.0  # monotonic rise
    assert analyze_ohlcv(candles[:3])["candles"] == 3


def test_flatten_pools_graph():
    payload = {
        "data": [{
            "id": "solana_PoolX", "type": "pool",
            "attributes": {
                "address": "PoolX", "name": "ABC / SOL",
                "base_token_price_usd": "2.5", "reserve_in_usd": "500000",
                "fdv_usd": "9000000", "market_cap_usd": None,
                "pool_created_at": "2026-11-01T00:00:00Z",
                "price_change_percentage": {"h1": "1.5", "h24": "-3"},
                "volume_usd": {"h24": "120000"},
                "transactions": {"h1": {"buys": 10, "sells": 5,
                                        "unique_traders": 12}},
            },
            "relationships": {
                "base_token": {"data": {"id": "solana_MintA", "type": "token"}},
                "quote_token": {"data": {"id": "solana_MintB", "type": "token"}},
                "dex": {"data": {"id": "raydium", "type": "dex"}},
            },
        }],
        "included": [
            {"id": "solana_MintA", "type": "token",
             "attributes": {"address": "MintA", "symbol": "ABC"}},
            {"id": "solana_MintB", "type": "token",
             "attributes": {"address": "MintB", "symbol": "SOL"}},
            {"id": "raydium", "type": "dex", "attributes": {"name": "Raydium"}},
        ],
    }
    pools = flatten_pools(payload, source="test")
    assert len(pools) == 1
    p = pools[0]
    assert p["base_symbol"] == "ABC" and p["dex"] == "Raydium"
    assert p["price_usd"] == 2.5 and p["tx"]["h1"]["buys"] == 10
    assert p["change"]["h24"] == -3.0


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print(f"ok {t.__name__}")
    print(f"\n{len(tests)} tests passed")
