"""Signal scoring, filters, presets, position sizing, OHLCV analysis.

Every score in this module is OUR OWN transparent calculation over
CoinGecko data — it is not a CoinGecko field, not a prediction, and not
financial advice. The formula is documented in README.md and each pool
carries its component breakdown + human-readable reasons so a trader can
disagree with it intelligently.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timezone

# ---------------------------------------------------------------- filters


@dataclass
class Filters:
    min_liquidity_usd: float = 25_000
    min_volume_h24_usd: float = 10_000
    min_turnover: float = 0.02          # h24 volume / reserve
    max_turnover: float = 25.0
    min_age_hours: float = 1.0
    max_age_hours: float | None = None
    min_change_h1: float | None = None
    max_change_h24: float | None = None  # exhaustion guard
    min_buy_ratio_h1: float | None = None
    min_score: float = 0.0
    dex: str | None = None
    exclude_stable_pairs: bool = True
    limit: int = 30


STABLES = {"USDC", "USDT", "USDH", "USDS", "PYUSD", "DAI", "USD1", "SLUSD", "USDE"}

PRESETS: dict[str, dict] = {
    "balanced": dict(
        label="Balanced",
        blurb="Liquid, active pools with sane turnover — the default screen.",
        filters=Filters(),
    ),
    "momentum": dict(
        label="Momentum breakout",
        blurb="Rising last hour, buyers in control, exhaustion capped at +200%/24h.",
        filters=Filters(
            min_liquidity_usd=50_000, min_volume_h24_usd=50_000,
            min_turnover=0.15, min_age_hours=2, min_change_h1=1.0,
            max_change_h24=200, min_buy_ratio_h1=0.52, min_score=50,
        ),
    ),
    "deep-liquidity": dict(
        label="Deep liquidity / LP-grade",
        blurb="Pools deep enough to size into or LP without dominating the book.",
        filters=Filters(
            min_liquidity_usd=500_000, min_volume_h24_usd=100_000,
            min_turnover=0.05, max_turnover=5, min_age_hours=24,
        ),
    ),
    "early-discovery": dict(
        label="Early discovery (high risk)",
        blurb="Young, thin, fast pools. Scores will flag the risk — size tiny.",
        filters=Filters(
            min_liquidity_usd=5_000, min_volume_h24_usd=5_000,
            min_turnover=0.3, min_age_hours=0.25, max_age_hours=72,
            max_change_h24=500,
        ),
    ),
    "safer-large": dict(
        label="Safer large pools",
        blurb="Mature pools, $1M+ reserve, calm turnover — treasury-friendly.",
        filters=Filters(
            min_liquidity_usd=1_000_000, min_volume_h24_usd=250_000,
            min_turnover=0.03, max_turnover=3, min_age_hours=168,
            max_change_h24=50,
        ),
    ),
}


def age_hours(pool: dict, now: datetime | None = None) -> float | None:
    raw = pool.get("pool_created_at")
    if not raw:
        return None
    try:
        created = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    now = now or datetime.now(timezone.utc)
    return max(0.0, (now - created).total_seconds() / 3600)


def turnover(pool: dict) -> float:
    reserve = pool.get("reserve_usd") or 0
    return (pool["volume"]["h24"] / reserve) if reserve > 0 else 0.0


def buy_ratio(pool: dict, window: str = "h1") -> float | None:
    tx = pool["tx"][window]
    total = tx["buys"] + tx["sells"]
    return (tx["buys"] / total) if total else None


# ---------------------------------------------------------------- scoring


def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def score_pool(pool: dict, now: datetime | None = None) -> dict:
    """Score 0-100 from five components, minus explicit risk penalties."""
    reserve = pool.get("reserve_usd") or 0
    vol24 = pool["volume"]["h24"]
    ch = pool["change"]
    age = age_hours(pool, now)
    turn = turnover(pool)
    reasons: list[str] = []
    flags: list[str] = []

    # 1) Liquidity depth — 25 pts, log scale $10k -> 0, $10M -> 25
    liq_pts = 25 * _clamp((math.log10(max(reserve, 1)) - 4) / 3, 0, 1) if reserve else 0
    if reserve >= 1_000_000:
        reasons.append(f"deep liquidity (${reserve:,.0f} reserve)")
    elif reserve < 25_000:
        flags.append(f"thin liquidity (${reserve:,.0f}) — slippage risk")

    # 2) Turnover quality — 20 pts, peak in the healthy 0.2x-3x band
    if turn <= 0:
        turn_pts = 0
    elif turn < 0.2:
        turn_pts = 20 * (turn / 0.2) ** 0.7
    elif turn <= 3:
        turn_pts = 20
    else:
        turn_pts = max(4.0, 20 - 6 * math.log10(turn / 3))
    if 0.2 <= turn <= 3:
        reasons.append(f"healthy turnover ({turn:.2f}x reserve/day)")
    elif turn > 8:
        flags.append(f"extreme turnover ({turn:.1f}x) — churn / possible wash flow")
    elif turn < 0.02 and reserve > 0:
        flags.append("near-dead pool (turnover < 0.02x)")

    # 3) Momentum alignment — 25 pts, tanh-scaled multi-window change
    weights = {"m5": (2.0, 0.15), "h1": (8.0, 0.35), "h6": (20.0, 0.30), "h24": (50.0, 0.20)}
    momentum = sum(w * math.tanh(ch[k] / scale) for k, (scale, w) in weights.items())
    signs = [1 if ch[k] > 0.2 else (-1 if ch[k] < -0.2 else 0) for k in ("m5", "h1", "h6", "h24")]
    alignment = abs(sum(signs)) / 4
    mom_pts = 25 * _clamp(0.5 + 0.5 * momentum, 0, 1) * (0.7 + 0.3 * alignment)
    if ch["h1"] > 2 and ch["h6"] > 0:
        reasons.append(f"momentum aligned (1h {ch['h1']:+.1f}%, 6h {ch['h6']:+.1f}%)")
    if ch["h24"] > 300:
        flags.append(f"parabolic 24h move ({ch['h24']:+.0f}%) — exhaustion risk")
    if ch["h1"] < -8:
        flags.append(f"sharp 1h drop ({ch['h1']:.1f}%)")

    # 4) Buy pressure — 15 pts from h1+h24 buy share and trader breadth
    br1, br24 = buy_ratio(pool, "h1"), buy_ratio(pool, "h24")
    ratios = [r for r in (br1, br24) if r is not None]
    buy_pts = 15 * _clamp((sum(ratios) / len(ratios) - 0.35) / 0.35, 0, 1) if ratios else 5
    traders = pool["tx"]["h24"]["unique_traders"]
    if br1 is not None and br1 >= 0.58:
        reasons.append(f"buyers in control last hour ({br1:.0%} of trades)")
    if br1 is not None and br1 <= 0.38:
        flags.append(f"sell pressure last hour ({1 - br1:.0%} sells)")
    if traders and traders < 25:
        flags.append(f"few unique traders 24h ({traders})")

    # 5) Maturity — 15 pts: brand-new pools are unproven, old+alive is proven
    if age is None:
        age_pts = 6
    elif age < 1:
        age_pts = 2
        flags.append(f"pool is {age * 60:.0f} minutes old — unproven")
    elif age < 24:
        age_pts = 2 + 8 * (age / 24)
    elif age < 24 * 30:
        age_pts = 10 + 5 * (math.log10(age / 24) / math.log10(30))
        reasons.append(f"survived {age / 24:.0f} days with live flow")
    else:
        age_pts = 15

    # FDV sanity: absurd FDV vs reserve = tiny float / data junk
    fdv = pool.get("fdv_usd")
    penalty = 0.0
    if fdv and reserve and fdv / reserve > 500:
        penalty += 8
        flags.append(f"FDV is {fdv / reserve:,.0f}x reserve — tiny float, fragile price")
    if vol24 > 0 and reserve > 0 and vol24 / reserve > 25:
        penalty += 5

    components = {
        "liquidity": round(liq_pts, 1),
        "turnover": round(turn_pts, 1),
        "momentum": round(mom_pts, 1),
        "buy_pressure": round(buy_pts, 1),
        "maturity": round(age_pts, 1),
    }
    total = _clamp(sum(components.values()) - penalty, 0, 100)
    label = (
        "Strong signal" if total >= 70 else
        "Watch" if total >= 55 else
        "Weak" if total >= 40 else
        "High risk / avoid"
    )
    return {
        "score": round(total, 1),
        "label": label,
        "components": components,
        "penalty": penalty,
        "reasons": reasons,
        "risk_flags": flags,
        "age_hours": round(age, 2) if age is not None else None,
        "turnover_h24": round(turn, 3),
        "buy_ratio_h1": round(br1, 3) if br1 is not None else None,
        "buy_ratio_h24": round(br24, 3) if br24 is not None else None,
    }


def enrich(pool: dict, now: datetime | None = None) -> dict:
    pool = dict(pool)
    pool["signal"] = score_pool(pool, now)
    return pool


def apply_filters(pools: list[dict], f: Filters) -> list[dict]:
    kept = []
    for p in pools:
        sig = p["signal"]
        if f.exclude_stable_pairs and (
            p["base_symbol"].upper() in STABLES and p["quote_symbol"].upper() in STABLES
        ):
            continue
        if (p.get("reserve_usd") or 0) < f.min_liquidity_usd:
            continue
        if p["volume"]["h24"] < f.min_volume_h24_usd:
            continue
        if not (f.min_turnover <= sig["turnover_h24"] <= f.max_turnover):
            continue
        age = sig["age_hours"]
        if age is not None and age < f.min_age_hours:
            continue
        if f.max_age_hours is not None and (age is None or age > f.max_age_hours):
            continue
        if f.min_change_h1 is not None and p["change"]["h1"] < f.min_change_h1:
            continue
        if f.max_change_h24 is not None and p["change"]["h24"] > f.max_change_h24:
            continue
        if f.min_buy_ratio_h1 is not None and (
            sig["buy_ratio_h1"] is None or sig["buy_ratio_h1"] < f.min_buy_ratio_h1
        ):
            continue
        if sig["score"] < f.min_score:
            continue
        if f.dex and f.dex.lower() not in p["dex"].lower():
            continue
        kept.append(p)
    kept.sort(key=lambda p: p["signal"]["score"], reverse=True)
    return kept[: f.limit]


# ---------------------------------------------------------------- sizing


def position_size(
    account_usd: float,
    risk_pct: float,
    stop_pct: float,
    reserve_usd: float,
    max_impact_pct: float = 1.0,
) -> dict:
    """Risk-based size capped by estimated AMM price impact.

    Impact model: constant-product pool, quote side ~= reserve/2, so a buy
    of size S moves price by roughly S / (reserve/2 + S). This is an
    estimate for planning, not a quote — concentrated-liquidity pools
    (Orca Whirlpools, Raydium CLMM) can differ materially.
    """
    if account_usd <= 0 or risk_pct <= 0 or stop_pct <= 0:
        raise ValueError("account, risk % and stop % must all be positive")
    risk_usd = account_usd * risk_pct / 100
    risk_size = risk_usd / (stop_pct / 100)
    quote_side = max(reserve_usd, 0) / 2
    impact_cap = (
        (max_impact_pct / 100) * quote_side / (1 - max_impact_pct / 100)
        if quote_side > 0 and max_impact_pct < 100
        else 0.0
    )
    size = min(risk_size, impact_cap) if impact_cap else risk_size
    est_impact = (size / (quote_side + size) * 100) if quote_side else None
    return {
        "risk_usd": round(risk_usd, 2),
        "size_by_risk_usd": round(risk_size, 2),
        "size_by_impact_usd": round(impact_cap, 2),
        "recommended_size_usd": round(size, 2),
        "binding_constraint": "liquidity impact" if impact_cap and impact_cap < risk_size else "risk budget",
        "estimated_impact_pct": round(est_impact, 3) if est_impact is not None else None,
        "max_loss_at_stop_usd": round(size * stop_pct / 100, 2),
    }


# ---------------------------------------------------------------- OHLCV


def analyze_ohlcv(candles: list[dict]) -> dict:
    """SMA trend, RSI(14), realized volatility from CoinGecko OHLCV."""
    closes = [c["close"] for c in candles if c["close"] > 0]
    if len(closes) < 5:
        return {"candles": len(closes), "note": "not enough candles to analyze"}

    def sma(n):
        return sum(closes[-n:]) / n if len(closes) >= n else None

    gains, losses = [], []
    for a, b in zip(closes, closes[1:]):
        d = b - a
        gains.append(max(d, 0))
        losses.append(max(-d, 0))
    rsi = None
    if len(gains) >= 14:
        avg_g, avg_l = sum(gains[-14:]) / 14, sum(losses[-14:]) / 14
        rsi = 100.0 if avg_l == 0 else 100 - 100 / (1 + avg_g / avg_l)

    returns = [math.log(b / a) for a, b in zip(closes, closes[1:]) if a > 0]
    vol = None
    if len(returns) >= 5:
        mean = sum(returns) / len(returns)
        var = sum((r - mean) ** 2 for r in returns) / (len(returns) - 1)
        vol = math.sqrt(var) * 100  # per-candle %

    sma_fast, sma_slow = sma(6), sma(24) or sma(len(closes))
    trend = (
        "uptrend (fast SMA above slow)" if sma_fast and sma_slow and sma_fast > sma_slow
        else "downtrend (fast SMA below slow)" if sma_fast and sma_slow
        else "unclear"
    )
    return {
        "candles": len(closes),
        "last_close": closes[-1],
        "change_over_window_pct": round((closes[-1] / closes[0] - 1) * 100, 2),
        "sma_fast_6": sma_fast,
        "sma_slow_24": sma_slow,
        "trend": trend,
        "rsi_14": round(rsi, 1) if rsi is not None else None,
        "realized_vol_per_candle_pct": round(vol, 2) if vol is not None else None,
        "window_volume_usd": round(sum(c["volume_usd"] for c in candles), 2),
        "note": "Own calculation over CoinGecko OHLCV. Not financial advice.",
    }
