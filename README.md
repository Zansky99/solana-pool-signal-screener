# ◎ Solana Pool Signal Screener

**Screen live Solana DEX pools by liquidity, volume, turnover, momentum and
buy pressure — with a transparent 0–100 signal score, visible risk flags, a
watchlist, a decision journal, and risk-based position sizing capped by
estimated price impact. Powered by the CoinGecko API and Solana mainnet RPC.**

Built for the **Long Tail Hackathon (CoinGecko × Superteam Earn)**,
track **Trading & Financial Markets** — tools that help traders, LPs and
treasuries find, size and manage positions on Solana, where the numbers must
be right and the risk visible.

![Solana Pool Signal Screener dashboard](docs/dashboard.png)

*Live dashboard screenshot (11 Dec 2026): 99-pool universe from CoinGecko,
21 pools pass the balanced screen, top signal SOL/USDC on Orca at 78.5/100.*

## The problem

Solana DEXes list thousands of pools. A trader asking *"what is actually
tradeable right now — liquid enough to enter and exit, active enough to
matter, moving with buyers in control, and not a 20-minute-old rug setup?"*
has to stitch that answer together from five tabs. Screeners that exist
mostly rank by raw volume or raw % change, which surfaces wash-traded and
parabolic pools first.

This tool builds one screened, scored universe and shows its work:

- **Universe** — top-volume pools + trending pools + new pools + the
  Analyst-plan **megafilter** endpoint, merged and deduped (~100 live pools
  per run, configurable).
- **Filters** — min liquidity, min 24h volume, turnover band, pool age,
  1h momentum, 24h exhaustion cap, buy-ratio floor, min score, DEX.
- **5 presets** — Balanced · Momentum breakout · Deep liquidity / LP-grade ·
  Early discovery (high risk) · Safer large pools.
- **Signal score 0–100** — five transparent components (below), each pool
  expands to its breakdown, plain-English reasons, and risk flags.
- **Position sizing** — risk-budget size vs. price-impact-capped size, with
  the binding constraint named.
- **Watchlist + decision journal** — star pools in the dashboard
  (localStorage) or via CLI; record picks with score/reasons/price at
  decision time, then review them against live prices. Paper-trading
  discipline, no funds move.
- **Pool deep-dive** — score, CoinGecko OHLCV analysis (SMA trend, RSI-14,
  realized volatility), token info (GT Score, holders, mint/freeze
  authority), and **on-chain verification via Solana RPC** (pool account
  owner program, mint supply/decimals).
- **Outputs** — terminal table, self-contained interactive HTML dashboard
  (works offline), live server mode, JSON snapshot, Markdown report.

A real generated example lives in
[`examples/sample-screen.md`](examples/sample-screen.md).

## Setup

Requirements: **Python 3.10+** (standard library only — zero dependencies)
and a **CoinGecko API key** (Pro/Analyst endpoints are used, including
megafilter).

```bash
git clone https://github.com/Zansky99/solana-pool-signal-screener.git
cd solana-pool-signal-screener

export COINGECKO_API_KEY=<your key>     # see .env.example — never commit it
# optional: export SOLANA_RPC_URL=https://your-rpc-endpoint

python3 screener.py screen --preset balanced      # terminal screen
python3 screener.py screen --preset momentum --out report.md
python3 screener.py dashboard                     # writes dashboard.html
python3 screener.py serve --port 8788             # live dashboard + /api/screen.json
python3 screener.py analyze <pool-address>        # score + OHLCV + token info + RPC verify
python3 screener.py size --account 1000 --risk 1 --stop 10 --liquidity 250000
python3 screener.py watch add --top 3 && python3 screener.py watch list
python3 screener.py journal record --top 1 --note "breakout watch"
python3 screener.py journal review
python3 tests/test_screener.py                    # offline unit tests, no key needed
```

Custom filters override any preset, e.g.
`python3 screener.py screen --min-liquidity 100000 --min-score 55 --dex orca`.

## How CoinGecko API is used

All market data comes from the **CoinGecko Pro API**
(`https://pro-api.coingecko.com/api/v3`), authenticated with the
`x-cg-pro-api-key` header. The key is read only from the
`COINGECKO_API_KEY` environment variable — it is never logged, printed, or
written to any output file (verified: generated HTML/Markdown/JSON contain
no key material).

| Endpoint | What it powers |
|---|---|
| `GET /onchain/networks/solana/pools?sort=h24_volume_usd_desc` (paginated, `include=base_token,quote_token,dex`) | Core screened universe: reserve, volume windows, price-change windows, buy/sell/unique-trader counts |
| `GET /onchain/networks/solana/trending_pools` | Trending pools folded into the universe (tagged `trending` source) |
| `GET /onchain/networks/solana/new_pools` | Newest pools for the early-discovery preset (tagged `new`) |
| `GET /onchain/pools/megafilter?networks=solana` (Analyst plan) | Broad pool discovery beyond the top-volume pages (tagged `megafilter`) |
| `GET /onchain/networks/solana/pools/{address}` | Single-pool lookup for watchlist/journal re-pricing and `analyze` |
| `GET /onchain/networks/solana/pools/{address}/ohlcv/{timeframe}` | OHLCV candles → SMA trend, RSI-14, realized volatility in `analyze` |
| `GET /onchain/networks/solana/tokens/{mint}/info` | Base-token GT Score, holder count, mint/freeze authority in `analyze` |

Pool payloads are flattened from CoinGecko's `data` + `included` graph
(base/quote token and DEX relationships resolved locally), deduped by pool
address with source tags merged, then filtered and scored locally. User
filters are applied deterministically in code (not delegated to server-side
filter parameters), so results are reproducible and unit-testable offline.

**Attribution:** data shown in the dashboard, reports and JSON is credited
to the CoinGecko API on the face of every output.

## How Solana is used

The product is Solana-native end to end: every pool screened is a Solana DEX
pool (Orca, Raydium, Meteora, PumpSwap, …) from CoinGecko's onchain Solana
network data, with pool addresses, base/quote mints and Solscan links on
every row.

On top of that, each run is grounded in **live Solana mainnet state via
JSON-RPC** (`api.mainnet-beta.solana.com`, overridable with
`SOLANA_RPC_URL`):

- `getHealth`, `getSlot`, `getBlockHeight` — chain-state panel on every
  screen/dashboard, so you know the data is fresh against the chain.
- `getAccountInfo` on the pool address in `analyze` — verifies the pool
  account exists on-chain and reports its owner program (e.g. Orca
  Whirlpools `whirLbMiicVdio4qvUfM5KAg6Ct8VwpYzGff3uctyCc`), lamports and
  account size at a specific slot.
- `getTokenSupply` on the base mint — on-chain supply and decimals,
  cross-checked against CoinGecko token info.

RPC verification is best-effort: if the endpoint is unreachable the screen
still generates and verification is reported as unavailable, never faked.
No wallet connection, signing, or fund movement — this is a
find/size/manage tool, and paper-trading via the journal is deliberate.

## The signal score (own calculation — read this)

The score is **this tool's own transparent calculation over CoinGecko
data. It is not a CoinGecko field, not a prediction, and not financial
advice.** It exists to rank pools for further human review, and every pool
carries its component breakdown so you can disagree with it using its own
math.

| Component | Max | How |
|---|---|---|
| Liquidity depth | 25 | Log scale: $10K reserve → 0, $10M → 25 |
| Turnover quality | 20 | 24h volume ÷ reserve; peak in the healthy 0.2–3x/day band, decaying for dead (<0.02x) and churn/wash-like (>8x) pools |
| Momentum alignment | 25 | tanh-scaled 5m/1h/6h/24h change, weighted to 1h/6h, bonus when windows agree in sign |
| Buy pressure | 15 | Buy share of trades (1h + 24h); flags when sells dominate or unique traders are few |
| Maturity | 15 | Pool age: minutes-old is unproven, surviving weeks with live flow is proven |

Minus explicit **risk penalties**: FDV > 500x reserve (tiny float, fragile
price) −8; turnover > 25x −5. Labels: ≥70 Strong signal · 55–69 Watch ·
40–54 Weak · <40 High risk / avoid. Risk flags (thin liquidity, parabolic
24h, sharp 1h drop, sell pressure, few traders, brand-new pool) are always
shown next to the score — a high score never hides them.

**Position sizing** combines two caps and names the binding one:
risk-budget size = (account × risk%) ÷ stop%, and an impact cap from a
constant-product estimate (quote side ≈ reserve/2, impact ≈
size ÷ (reserve/2 + size)). Concentrated-liquidity pools (Orca Whirlpools,
Raydium CLMM) can differ materially — it is a planning estimate, not a
quote.

## Honest limits

- The universe is a **sample** (~100 pools from top-volume/trending/new/
  megafilter pages), not every Solana pool. `--pages` widens it.
- Scores rank *current pool quality*, not future returns. A "Strong signal"
  pool can still fall; the journal exists to measure exactly that.
- Turnover and buy-ratio can be gamed by wash flow; the score penalizes
  extremes but cannot prove flow is organic.
- OHLCV analysis is descriptive (trend/RSI/volatility), not a backtest and
  not a strategy.

## Project layout

```
screener.py                  CLI: screen / dashboard / serve / analyze / size / watch / journal
pool_screener/coingecko.py   CoinGecko Pro client + payload flattening
pool_screener/scoring.py     filters, presets, signal score, sizing, OHLCV analysis
pool_screener/solana_rpc.py  Solana RPC chain state + pool/mint verification
pool_screener/render.py      self-contained HTML dashboard + Markdown report
pool_screener/journal.py     watchlist + decision journal (JSON files)
tests/test_screener.py       offline unit tests (7 tests, no key/network)
examples/sample-screen.md    real generated screen (11 Dec 2026)
docs/dashboard.png           live dashboard screenshot
```

## License

MIT. Data: CoinGecko API + Solana mainnet RPC. Not financial advice.
