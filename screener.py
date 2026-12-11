#!/usr/bin/env python3
"""Solana Pool Signal Screener — CLI.

Screen live Solana DEX pools (CoinGecko onchain data) by liquidity, volume,
turnover, momentum and buy pressure; score every pool 0-100 with a
transparent formula; size positions against risk + price impact; keep a
watchlist and a decision journal; verify pools on Solana mainnet RPC.

Examples:
  export COINGECKO_API_KEY=...        # never commit this
  python3 screener.py screen --preset momentum
  python3 screener.py screen --min-liquidity 100000 --min-score 55
  python3 screener.py dashboard       # writes dashboard.html
  python3 screener.py serve --port 8788
  python3 screener.py analyze <pool-address>
  python3 screener.py size --account 1000 --risk 1 --stop 10 --liquidity 250000
  python3 screener.py watch add --top 3
  python3 screener.py journal record --top 1 --note "breakout watch"
  python3 screener.py journal review
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import os
import sys
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from pool_screener.coingecko import CoinGecko, CoinGeckoError
from pool_screener.journal import Journal, Watchlist
from pool_screener.render import dashboard_html, fmt_price, fmt_usd, markdown_report
from pool_screener.scoring import (
    PRESETS,
    Filters,
    analyze_ohlcv,
    apply_filters,
    enrich,
    position_size,
)
from pool_screener.solana_rpc import SolanaRPC


def build_snapshot(cg: CoinGecko, preset: str, filters: Filters, pages: int,
                   with_chain: bool = True) -> dict:
    universe = [enrich(p) for p in cg.universe(pages=pages)]
    results = apply_filters(universe, filters)
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "preset": preset,
        "universe_size": len(universe),
        "universe": universe,
        "results": results,
        "presets": {
            k: {"label": v["label"], "blurb": v["blurb"],
                "filters": dataclasses.asdict(v["filters"])}
            for k, v in PRESETS.items()
        },
        "chain": SolanaRPC().chain_state() if with_chain else None,
        "coingecko_calls": cg.calls,
        "attribution": "Data: CoinGecko API + Solana mainnet RPC. "
                       "Scores are own calculations. Not financial advice.",
    }


def filters_from_args(args) -> tuple[str, Filters]:
    preset = getattr(args, "preset", "balanced") or "balanced"
    if preset not in PRESETS:
        raise SystemExit(f"unknown preset {preset!r}; choose from {sorted(PRESETS)}")
    f = dataclasses.replace(PRESETS[preset]["filters"])
    overrides = {
        "min_liquidity": "min_liquidity_usd",
        "min_volume": "min_volume_h24_usd",
        "min_turnover": "min_turnover",
        "min_age_hours": "min_age_hours",
        "min_score": "min_score",
        "dex": "dex",
        "limit": "limit",
    }
    for arg_name, field in overrides.items():
        value = getattr(args, arg_name, None)
        if value is not None:
            setattr(f, field, value)
    return preset, f


def print_table(results: list[dict]) -> None:
    if not results:
        print("No pools passed the filters. Loosen them or try another preset.")
        return
    print(f"{'#':>2} {'Pool':<22} {'DEX':<12} {'Score':>5} {'Label':<16} "
          f"{'Liquidity':>10} {'Vol24h':>10} {'Turn':>6} {'1h%':>7} {'24h%':>8} {'Buy%1h':>6}")
    for i, p in enumerate(results, 1):
        s = p["signal"]
        print(f"{i:>2} {p['name'][:22]:<22} {p['dex'][:12]:<12} {s['score']:>5} "
              f"{s['label']:<16} {fmt_usd(p['reserve_usd']):>10} "
              f"{fmt_usd(p['volume']['h24']):>10} {s['turnover_h24']:>5}x "
              f"{p['change']['h1']:>+7.1f} {p['change']['h24']:>+8.1f} "
              f"{(s['buy_ratio_h1'] or 0):>6.0%}")
    top = results[0]
    s = top["signal"]
    print(f"\nTop signal: {top['name']} on {top['dex']} — {s['score']}/100 ({s['label']})")
    for r in s["reasons"]:
        print(f"  ✅ {r}")
    for r in s["risk_flags"]:
        print(f"  ⚠️ {r}")
    print(f"  pool {top['address']}")
    print("\nScores are own calculations over CoinGecko data. Not financial advice.")


def cmd_screen(args) -> int:
    cg = CoinGecko()
    preset, filters = filters_from_args(args)
    snap = build_snapshot(cg, preset, filters, args.pages, with_chain=not args.no_chain)
    print(f"Universe: {snap['universe_size']} live Solana pools "
          f"({snap['coingecko_calls']} CoinGecko calls) · preset {preset} · "
          f"{len(snap['results'])} passed")
    if snap["chain"]:
        print(f"Solana RPC: health={snap['chain'].get('health')} "
              f"slot={snap['chain'].get('slot')}")
    print_table(snap["results"])
    if args.out:
        with open(args.out, "w") as fh:
            fh.write(markdown_report(snap))
        print(f"\nWrote {args.out}")
    if args.json:
        slim = {k: v for k, v in snap.items() if k != "universe"}
        print(json.dumps(slim, indent=2))
    return 0


def cmd_dashboard(args) -> int:
    cg = CoinGecko()
    preset, filters = filters_from_args(args)
    snap = build_snapshot(cg, preset, filters, args.pages)
    with open(args.out, "w") as fh:
        fh.write(dashboard_html(snap))
    print(f"Wrote {args.out} — {snap['universe_size']} pools, "
          f"{len(snap['results'])} pass '{preset}'. Open it in any browser (works offline).")
    return 0


def cmd_serve(args) -> int:
    cg = CoinGecko()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):  # quiet
            pass

        def do_GET(self):
            preset = "balanced"
            if "preset=" in self.path:
                preset = self.path.split("preset=")[1].split("&")[0]
                if preset not in PRESETS:
                    preset = "balanced"
            try:
                snap = build_snapshot(cg, preset, PRESETS[preset]["filters"], args.pages)
            except CoinGeckoError as e:
                self.send_response(502)
                self.end_headers()
                self.wfile.write(str(e).encode())
                return
            if self.path.startswith("/api/screen.json"):
                body = json.dumps({k: v for k, v in snap.items() if k != "universe"}).encode()
                ctype = "application/json"
            else:
                body = dashboard_html(snap).encode()
                ctype = "text/html; charset=utf-8"
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    print(f"Serving live screener at http://127.0.0.1:{args.port}/ "
          f"(JSON: /api/screen.json) — Ctrl+C to stop")
    HTTPServer(("127.0.0.1", args.port), Handler).serve_forever()
    return 0


def cmd_analyze(args) -> int:
    cg = CoinGecko()
    pool = cg.pool(args.pool)
    if not pool:
        print("Pool not found on CoinGecko for Solana.")
        return 1
    pool = enrich(pool)
    s = pool["signal"]
    print(f"{pool['name']} on {pool['dex']} — score {s['score']}/100 ({s['label']})")
    print(f"Price {fmt_price(pool['price_usd'])} · liquidity {fmt_usd(pool['reserve_usd'])} · "
          f"vol24h {fmt_usd(pool['volume']['h24'])} · turnover {s['turnover_h24']}x · "
          f"age {s['age_hours']}h")
    print(f"Components: {s['components']} penalty={s['penalty']}")
    for r in s["reasons"]:
        print(f"  ✅ {r}")
    for r in s["risk_flags"]:
        print(f"  ⚠️ {r}")
    candles = cg.pool_ohlcv(args.pool, timeframe=args.timeframe, limit=args.limit)
    print(f"\nOHLCV ({args.timeframe}, {len(candles)} candles from CoinGecko):")
    print(json.dumps(analyze_ohlcv(candles), indent=2, default=str))
    if pool["base_mint"]:
        info = cg.token_info(pool["base_mint"])
        print(f"\nBase token (CoinGecko token info): {json.dumps(info, default=str)}")
    verify = SolanaRPC().verify_pool(args.pool, pool["base_mint"])
    print(f"\nSolana RPC verification: {json.dumps(verify, default=str)}")
    return 0


def cmd_size(args) -> int:
    result = position_size(args.account, args.risk, args.stop,
                           args.liquidity, args.max_impact)
    print(json.dumps(result, indent=2))
    print("Estimate only (constant-product assumption). Not financial advice.")
    return 0


def _top_pools(args) -> list[dict]:
    cg = CoinGecko()
    preset, filters = filters_from_args(args)
    snap = build_snapshot(cg, preset, filters, args.pages, with_chain=False)
    return snap["results"][: args.top]


def cmd_watch(args) -> int:
    wl = Watchlist(args.file)
    if args.action == "add":
        for pool in _top_pools(args):
            print(("added  " if wl.add(pool) else "exists ") +
                  f"{pool['name']} ({pool['signal']['score']}) {pool['address']}")
    elif args.action == "remove":
        print("removed" if wl.remove(args.address) else "not in watchlist")
    else:  # list — re-screen watchlist against live prices
        cg = CoinGecko()
        for item in wl.items:
            current = cg.pool(item["address"])
            if current:
                current = enrich(current)
                delta = ""
                if item.get("price_at_add") and current["price_usd"]:
                    delta = f" · {(current['price_usd'] / item['price_at_add'] - 1) * 100:+.1f}% since added"
                print(f"{item['name']:<22} score {item['score_at_add']} → "
                      f"{current['signal']['score']} ({current['signal']['label']}){delta}")
            else:
                print(f"{item['name']:<22} pool no longer returned by CoinGecko")
        if not wl.items:
            print("Watchlist is empty. Add with: screener.py watch add --top 3")
    return 0


def cmd_journal(args) -> int:
    journal = Journal(args.file)
    if args.action == "record":
        for pool in _top_pools(args):
            e = journal.record(pool, note=args.note or "")
            print(f"recorded {e['name']} score={e['score']} price={fmt_price(e['price_usd'])}")
    else:
        rows = journal.review(CoinGecko())
        if not rows:
            print("Journal is empty. Record with: screener.py journal record --top 1")
        for r in rows:
            chg = r["change_since_record_pct"]
            print(f"{r['recorded_at'][:16]} {r['name']:<22} score {r['score']:>5} "
                  f"then {fmt_price(r['price_usd'])} now {fmt_price(r['current_price_usd'])} "
                  f"{('%+.1f%%' % chg) if chg is not None else '—'} {r['note']}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def screen_args(p):
        p.add_argument("--preset", default="balanced", choices=sorted(PRESETS))
        p.add_argument("--min-liquidity", type=float)
        p.add_argument("--min-volume", type=float)
        p.add_argument("--min-turnover", type=float)
        p.add_argument("--min-age-hours", type=float)
        p.add_argument("--min-score", type=float)
        p.add_argument("--dex")
        p.add_argument("--limit", type=int)
        p.add_argument("--pages", type=int, default=3,
                       help="top-volume pages to sample (20 pools/page)")

    p = sub.add_parser("screen", help="screen live pools in the terminal")
    screen_args(p)
    p.add_argument("--out", help="also write a Markdown report to this path")
    p.add_argument("--json", action="store_true", help="print JSON snapshot")
    p.add_argument("--no-chain", action="store_true")
    p.set_defaults(fn=cmd_screen)

    p = sub.add_parser("dashboard", help="write a self-contained HTML dashboard")
    screen_args(p)
    p.add_argument("--out", default="dashboard.html")
    p.set_defaults(fn=cmd_dashboard)

    p = sub.add_parser("serve", help="live dashboard server (re-fetches per request)")
    p.add_argument("--port", type=int, default=8788)
    p.add_argument("--pages", type=int, default=3)
    p.set_defaults(fn=cmd_serve)

    p = sub.add_parser("analyze", help="deep-dive one pool: score, OHLCV, token info, RPC verify")
    p.add_argument("pool", help="pool address")
    p.add_argument("--timeframe", default="hour", choices=["minute", "hour", "day"])
    p.add_argument("--limit", type=int, default=48)
    p.set_defaults(fn=cmd_analyze)

    p = sub.add_parser("size", help="risk-based position size capped by price impact")
    p.add_argument("--account", type=float, required=True)
    p.add_argument("--risk", type=float, required=True, help="risk %% of account")
    p.add_argument("--stop", type=float, required=True, help="stop distance %%")
    p.add_argument("--liquidity", type=float, required=True, help="pool reserve USD")
    p.add_argument("--max-impact", type=float, default=1.0)
    p.set_defaults(fn=cmd_size)

    p = sub.add_parser("watch", help="persistent watchlist (watchlist.json)")
    p.add_argument("action", choices=["add", "list", "remove"])
    p.add_argument("--address", help="for remove")
    p.add_argument("--top", type=int, default=3)
    p.add_argument("--file", default="watchlist.json")
    screen_args(p)
    p.set_defaults(fn=cmd_watch)

    p = sub.add_parser("journal", help="decision journal: record picks, review outcomes")
    p.add_argument("action", choices=["record", "review"])
    p.add_argument("--top", type=int, default=1)
    p.add_argument("--note", default="")
    p.add_argument("--file", default="journal.json")
    screen_args(p)
    p.set_defaults(fn=cmd_journal)

    args = ap.parse_args()
    try:
        return args.fn(args)
    except CoinGeckoError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
