"""Self-contained HTML dashboard + Markdown screen report.

The dashboard embeds the screened pool universe as JSON and does filtering,
sorting, watchlist (localStorage) and position sizing entirely client-side,
so the generated file works offline with zero external assets.
"""
from __future__ import annotations

import html
import json


def fmt_usd(x) -> str:
    if x is None:
        return "—"
    ax = abs(x)
    if ax >= 1e9:
        return f"${x / 1e9:.2f}B"
    if ax >= 1e6:
        return f"${x / 1e6:.2f}M"
    if ax >= 1e3:
        return f"${x / 1e3:.1f}K"
    return f"${x:,.2f}"


def fmt_price(x) -> str:
    if x is None:
        return "—"
    if x >= 1:
        return f"${x:,.4f}"
    return f"${x:.8f}".rstrip("0")


def markdown_report(snapshot: dict) -> str:
    lines = [
        "# Solana Pool Signal Screener — screen result",
        "",
        f"Generated {snapshot['generated_at']} · preset **{snapshot['preset']}** · "
        f"universe {snapshot['universe_size']} pools → {len(snapshot['results'])} passed filters",
        "",
        "> Signal score is this tool's own transparent calculation over CoinGecko "
        "data (see README). Not a CoinGecko field. Not financial advice.",
        "",
        "| # | Pool | DEX | Score | Label | Price | Liquidity | Vol 24h | Turnover | 1h | 6h | 24h | Buy% 1h | Age |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for i, p in enumerate(snapshot["results"], 1):
        s = p["signal"]
        age = f"{s['age_hours'] / 24:.1f}d" if s["age_hours"] and s["age_hours"] >= 24 else (
            f"{s['age_hours']:.1f}h" if s["age_hours"] is not None else "—")
        lines.append(
            f"| {i} | {p['name']} | {p['dex']} | **{s['score']}** | {s['label']} | "
            f"{fmt_price(p['price_usd'])} | {fmt_usd(p['reserve_usd'])} | "
            f"{fmt_usd(p['volume']['h24'])} | {s['turnover_h24']}x | "
            f"{p['change']['h1']:+.1f}% | {p['change']['h6']:+.1f}% | "
            f"{p['change']['h24']:+.1f}% | "
            f"{(s['buy_ratio_h1'] or 0):.0%} | {age} |"
        )
    lines += ["", "## Why these scored (top 5)", ""]
    for p in snapshot["results"][:5]:
        s = p["signal"]
        lines.append(f"### {p['name']} on {p['dex']} — {s['score']}/100 ({s['label']})")
        lines.append(
            f"Components: liquidity {s['components']['liquidity']}/25 · "
            f"turnover {s['components']['turnover']}/20 · "
            f"momentum {s['components']['momentum']}/25 · "
            f"buy pressure {s['components']['buy_pressure']}/15 · "
            f"maturity {s['components']['maturity']}/15"
            + (f" · risk penalty −{s['penalty']}" if s["penalty"] else "")
        )
        for r in s["reasons"]:
            lines.append(f"- ✅ {r}")
        for r in s["risk_flags"]:
            lines.append(f"- ⚠️ {r}")
        lines.append(f"- Pool: `{p['address']}` · base mint: `{p['base_mint']}`")
        lines.append("")
    chain = snapshot.get("chain") or {}
    lines += [
        "## Solana chain state",
        "",
        f"Health `{chain.get('health')}` · slot `{chain.get('slot')}` · "
        f"block height `{chain.get('block_height')}` (via Solana mainnet RPC).",
        "",
        "Data: CoinGecko API (onchain DEX pools, megafilter, OHLCV) + Solana "
        "mainnet RPC. Scores are own calculations. Not financial advice.",
    ]
    return "\n".join(lines) + "\n"


def dashboard_html(snapshot: dict) -> str:
    data = json.dumps(snapshot)
    preset_buttons = "".join(
        f'<button class="preset" data-preset="{html.escape(k)}">{html.escape(v["label"])}</button>'
        for k, v in snapshot["presets"].items()
    )
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Solana Pool Signal Screener</title>
<style>
:root{{--bg:#0b0e14;--card:#141a26;--line:#232c3f;--text:#e8edf6;--muted:#93a1b8;
--accent:#14f195;--accent2:#9945ff;--warn:#ffb454;--bad:#ff6b6b;--good:#14f195}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--text);
font:15px/1.5 -apple-system,'Segoe UI',Roboto,Helvetica,Arial,sans-serif}}
.wrap{{max-width:1280px;margin:0 auto;padding:28px 20px 60px}}
h1{{font-size:30px;margin:0 0 4px}}h1 .sol{{color:var(--accent)}}
.sub{{color:var(--muted);margin:0 0 18px;max-width:900px}}
.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px;margin:16px 0}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px}}
.card .k{{color:var(--muted);font-size:12px;text-transform:uppercase;letter-spacing:.06em}}
.card .v{{font-size:24px;font-weight:700;margin-top:2px}}
.panel{{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px;margin:14px 0}}
.preset{{background:#1b2334;color:var(--text);border:1px solid var(--line);border-radius:999px;
padding:7px 14px;margin:0 6px 8px 0;cursor:pointer;font-size:14px}}
.preset.active{{background:linear-gradient(90deg,var(--accent2),#14b8f1);border-color:transparent;color:#fff;font-weight:600}}
.filters{{display:flex;flex-wrap:wrap;gap:14px;align-items:end}}
.filters label{{display:flex;flex-direction:column;gap:4px;font-size:12px;color:var(--muted)}}
.filters input,.filters select{{background:#0e1320;color:var(--text);border:1px solid var(--line);
border-radius:8px;padding:7px 9px;width:130px;font-size:14px}}
table{{width:100%;border-collapse:collapse;font-size:13.5px}}
th,td{{padding:9px 8px;border-bottom:1px solid var(--line);text-align:right;white-space:nowrap}}
th{{color:var(--muted);font-weight:600;cursor:pointer;user-select:none}}
td:first-child,th:first-child,td:nth-child(2),th:nth-child(2){{text-align:left}}
.pos{{color:var(--good)}}.neg{{color:var(--bad)}}
.scorebar{{display:inline-block;width:64px;height:8px;background:#232c3f;border-radius:4px;vertical-align:middle;margin-right:7px}}
.scorebar i{{display:block;height:100%;border-radius:4px;background:linear-gradient(90deg,var(--accent2),var(--accent))}}
.badge{{border:1px solid var(--line);border-radius:999px;padding:2px 9px;font-size:12px}}
.star{{cursor:pointer;font-size:17px;color:var(--muted);background:none;border:none}}
.star.on{{color:#ffd454}}
.detail td{{text-align:left;white-space:normal;background:#101623;color:var(--muted);font-size:13px}}
.flag{{color:var(--warn)}}.reason{{color:var(--good)}}
a{{color:#7cc7ff;text-decoration:none}}a:hover{{text-decoration:underline}}
.grid2{{display:grid;grid-template-columns:1fr 1fr;gap:14px}}@media(max-width:860px){{.grid2{{grid-template-columns:1fr}}}}
.calc-out{{font-size:15px}}.calc-out b{{color:var(--accent)}}
.foot{{color:var(--muted);font-size:13px;margin-top:22px}}
code{{background:#0e1320;padding:1px 5px;border-radius:5px;font-size:12px}}
</style></head><body><div class="wrap">
<h1><span class="sol">◎</span> Solana Pool Signal Screener</h1>
<p class="sub">Screen live Solana DEX pools by liquidity, volume, turnover, momentum and
buy pressure — with a transparent 0–100 signal score, visible risk flags, a watchlist,
and risk-based position sizing capped by estimated price impact.
Scores are this tool's own calculation over CoinGecko data. <b>Not financial advice.</b></p>
<div class="cards" id="cards"></div>
<div class="panel"><div id="presets">{preset_buttons}</div>
<p class="sub" id="preset-blurb" style="margin:4px 0 12px"></p>
<div class="filters">
<label>Min liquidity $<input id="f-liq" type="number" step="1000"></label>
<label>Min vol 24h $<input id="f-vol" type="number" step="1000"></label>
<label>Min turnover x<input id="f-turn" type="number" step="0.01"></label>
<label>Min age (hours)<input id="f-age" type="number" step="1"></label>
<label>Min score<input id="f-score" type="number" step="1" min="0" max="100"></label>
<label>DEX contains<input id="f-dex" type="text" placeholder="orca, raydium…"></label>
<label>Watchlist only<select id="f-watch"><option value="">All pools</option><option value="1">★ Watchlist</option></select></label>
</div></div>
<div class="panel" style="overflow-x:auto"><table id="tbl">
<thead><tr><th>★</th><th data-k="name">Pool</th><th data-k="dex">DEX</th>
<th data-k="score">Signal score</th><th data-k="price">Price</th>
<th data-k="liq">Liquidity</th><th data-k="vol">Vol 24h</th><th data-k="turn">Turnover</th>
<th data-k="h1">1h</th><th data-k="h6">6h</th><th data-k="h24">24h</th>
<th data-k="buy">Buy% 1h</th><th data-k="age">Age</th></tr></thead>
<tbody id="rows"></tbody></table>
<p class="sub" id="count" style="margin:10px 0 0"></p></div>
<div class="grid2">
<div class="panel"><h3 style="margin-top:0">Position-size calculator</h3>
<div class="filters">
<label>Account $<input id="c-acct" type="number" value="1000"></label>
<label>Risk %<input id="c-risk" type="number" value="1" step="0.1"></label>
<label>Stop distance %<input id="c-stop" type="number" value="10" step="0.5"></label>
<label>Pool liquidity $<input id="c-liq" type="number" value="100000"></label>
<label>Max impact %<input id="c-imp" type="number" value="1" step="0.1"></label>
</div><p class="calc-out" id="calc-out"></p>
<p class="sub">Click a pool row to load its liquidity here. Impact estimate assumes a
constant-product pool (quote side ≈ reserve/2); concentrated-liquidity pools differ.</p></div>
<div class="panel"><h3 style="margin-top:0">How the score works</h3>
<p class="sub" style="margin:0">Liquidity depth 25 · turnover quality 20 (peak 0.2–3x/day) ·
momentum alignment 25 (5m/1h/6h/24h) · buy pressure 15 · maturity 15,
minus risk penalties (absurd FDV/reserve, extreme churn). Every row expands to show its
component breakdown, reasons and risk flags — disagree with the score using its own math.</p>
<p class="sub" id="chain"></p></div>
</div>
<p class="foot" id="foot"></p>
</div>
<script>
const SNAP = {data};
const $ = id => document.getElementById(id);
const usd = x => x==null ? '—' : Math.abs(x)>=1e6 ? '$'+(x/1e6).toFixed(2)+'M'
  : Math.abs(x)>=1e3 ? '$'+(x/1e3).toFixed(1)+'K' : '$'+x.toFixed(2);
const price = x => x==null ? '—' : x>=1 ? '$'+x.toLocaleString(undefined,{{maximumFractionDigits:4}})
  : '$'+x.toFixed(8).replace(/0+$/,'');
const pct = x => '<span class="'+(x>=0?'pos':'neg')+'">'+(x>=0?'+':'')+x.toFixed(1)+'%</span>';
let watch = new Set(JSON.parse(localStorage.getItem('pool-watchlist')||'[]'));
let sortK='score', sortDir=-1, currentPreset=SNAP.preset;
const STABLES=new Set(['USDC','USDT','USDH','USDS','PYUSD','DAI','USD1','SLUSD','USDE']);

function applyPreset(name){{
  currentPreset=name;
  const p=SNAP.presets[name]; if(!p) return;
  document.querySelectorAll('.preset').forEach(b=>b.classList.toggle('active',b.dataset.preset===name));
  $('preset-blurb').textContent=p.blurb;
  const f=p.filters;
  $('f-liq').value=f.min_liquidity_usd; $('f-vol').value=f.min_volume_h24_usd;
  $('f-turn').value=f.min_turnover; $('f-age').value=f.min_age_hours;
  $('f-score').value=f.min_score||0; $('f-dex').value=f.dex||'';
  render();
}}
function filtered(){{
  const liq=+$('f-liq').value||0, vol=+$('f-vol').value||0, turn=+$('f-turn').value||0,
        age=+$('f-age').value||0, score=+$('f-score').value||0,
        dex=$('f-dex').value.toLowerCase(), watchOnly=$('f-watch').value==='1';
  let rows=SNAP.universe.filter(p=>{{
    const s=p.signal;
    if(STABLES.has(p.base_symbol.toUpperCase())&&STABLES.has(p.quote_symbol.toUpperCase()))return false;
    return p.reserve_usd>=liq && p.volume.h24>=vol && s.turnover_h24>=turn
      && (s.age_hours==null||s.age_hours>=age) && s.score>=score
      && (!dex||p.dex.toLowerCase().includes(dex))
      && (!watchOnly||watch.has(p.address));
  }});
  const key={{name:p=>p.name,dex:p=>p.dex,score:p=>p.signal.score,price:p=>p.price_usd||0,
    liq:p=>p.reserve_usd,vol:p=>p.volume.h24,turn:p=>p.signal.turnover_h24,
    h1:p=>p.change.h1,h6:p=>p.change.h6,h24:p=>p.change.h24,
    buy:p=>p.signal.buy_ratio_h1||0,age:p=>p.signal.age_hours||0}}[sortK];
  rows.sort((a,b)=>{{const x=key(a),y=key(b);
    return (typeof x==='string'?x.localeCompare(y):x-y)*sortDir;}});
  return rows.slice(0,60);
}}
function render(){{
  const rows=filtered();
  $('rows').innerHTML=rows.map(p=>{{const s=p.signal;
    const age=s.age_hours==null?'—':s.age_hours>=24?(s.age_hours/24).toFixed(1)+'d':s.age_hours.toFixed(1)+'h';
    return `<tr data-addr="${{p.address}}" data-liq="${{p.reserve_usd}}" style="cursor:pointer">
    <td><button class="star ${{watch.has(p.address)?'on':''}}" data-star="${{p.address}}">★</button></td>
    <td><b>${{p.name}}</b></td><td>${{p.dex}}</td>
    <td><span class="scorebar"><i style="width:${{s.score}}%"></i></span>${{s.score}}
      <span class="badge">${{s.label}}</span></td>
    <td>${{price(p.price_usd)}}</td><td>${{usd(p.reserve_usd)}}</td><td>${{usd(p.volume.h24)}}</td>
    <td>${{s.turnover_h24}}x</td><td>${{pct(p.change.h1)}}</td><td>${{pct(p.change.h6)}}</td>
    <td>${{pct(p.change.h24)}}</td>
    <td>${{s.buy_ratio_h1==null?'—':Math.round(s.buy_ratio_h1*100)+'%'}} </td><td>${{age}}</td></tr>
    <tr class="detail" id="d-${{p.address}}" style="display:none"><td colspan="13">
      Liquidity ${{s.components.liquidity}}/25 · Turnover ${{s.components.turnover}}/20 ·
      Momentum ${{s.components.momentum}}/25 · Buy pressure ${{s.components.buy_pressure}}/15 ·
      Maturity ${{s.components.maturity}}/15${{s.penalty?' · penalty −'+s.penalty:''}}<br>
      ${{s.reasons.map(r=>'<span class="reason">✅ '+r+'</span>').join(' · ')}}
      ${{s.risk_flags.map(r=>'<span class="flag">⚠️ '+r+'</span>').join(' · ')}}<br>
      Pool <code>${{p.address}}</code> · base mint <code>${{p.base_mint}}</code> ·
      <a target="_blank" href="https://solscan.io/account/${{p.address}}">Solscan</a> ·
      sources: ${{p.sources.join(', ')}}
    </td></tr>`;}}).join('');
  $('count').textContent=rows.length+' pools pass the current filters (universe: '
    +SNAP.universe_size+' live Solana pools from CoinGecko). Click a row for its score breakdown.';
  document.querySelectorAll('[data-star]').forEach(b=>b.onclick=e=>{{e.stopPropagation();
    const a=b.dataset.star; watch.has(a)?watch.delete(a):watch.add(a);
    localStorage.setItem('pool-watchlist',JSON.stringify([...watch])); render();}});
  document.querySelectorAll('#rows tr[data-addr]').forEach(tr=>tr.onclick=()=>{{
    const d=$('d-'+tr.dataset.addr);
    d.style.display=d.style.display==='none'?'':'none';
    $('c-liq').value=Math.round(+tr.dataset.liq); calc();}});
}}
function calc(){{
  const acct=+$('c-acct').value, risk=+$('c-risk').value, stop=+$('c-stop').value,
        liq=+$('c-liq').value, imp=+$('c-imp').value;
  if(!(acct>0&&risk>0&&stop>0)){{$('calc-out').textContent='Enter positive account, risk and stop.';return;}}
  const riskUsd=acct*risk/100, byRisk=riskUsd/(stop/100), quote=liq/2;
  const byImpact=quote>0?(imp/100)*quote/(1-imp/100):0;
  const size=byImpact?Math.min(byRisk,byImpact):byRisk;
  const est=quote?size/(quote+size)*100:0;
  $('calc-out').innerHTML='Risk budget <b>$'+riskUsd.toFixed(2)+'</b> · size by risk $'
    +byRisk.toFixed(2)+' · size by impact cap $'+byImpact.toFixed(2)
    +'<br>Recommended size <b>$'+size.toFixed(2)+'</b> (binding: '
    +(byImpact&&byImpact<byRisk?'liquidity impact':'risk budget')
    +', est. impact '+est.toFixed(2)+'%, max loss at stop $'+(size*stop/100).toFixed(2)+')';
}}
document.querySelectorAll('.preset').forEach(b=>b.onclick=()=>applyPreset(b.dataset.preset));
['f-liq','f-vol','f-turn','f-age','f-score','f-dex','f-watch'].forEach(id=>$(id).oninput=render);
['c-acct','c-risk','c-stop','c-liq','c-imp'].forEach(id=>$(id).oninput=calc);
document.querySelectorAll('th[data-k]').forEach(th=>th.onclick=()=>{{
  if(sortK===th.dataset.k)sortDir*=-1; else{{sortK=th.dataset.k;sortDir=-1;}} render();}});
const topSignal=SNAP.results[0];
$('cards').innerHTML=[
 ['Pool universe', SNAP.universe_size+' pools'],
 ['Pass balanced screen', SNAP.results.length],
 ['Top signal', topSignal?topSignal.name+' · '+topSignal.signal.score:'—'],
 ['Solana slot', SNAP.chain&&SNAP.chain.slot?SNAP.chain.slot.toLocaleString():'—'],
 ['Generated', SNAP.generated_at.slice(0,16).replace('T',' ')+' UTC'],
].map(([k,v])=>`<div class="card"><div class="k">${{k}}</div><div class="v">${{v}}</div></div>`).join('');
$('chain').textContent=SNAP.chain?('Solana RPC: health '+SNAP.chain.health
  +' · slot '+SNAP.chain.slot+' · block height '+SNAP.chain.block_height):'';
$('foot').innerHTML='Data: <b>CoinGecko API</b> (onchain pools, trending, new pools, megafilter, OHLCV) '
 +'and <b>Solana mainnet RPC</b>. Signal scores are this tool\\'s own calculations, not CoinGecko fields. '
 +'Not financial advice — verify on-chain before trading.';
applyPreset(currentPreset in SNAP.presets?currentPreset:'balanced'); calc();
</script></body></html>"""
