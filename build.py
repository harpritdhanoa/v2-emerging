"""Rebuilds index.html: your real return on the smallcase after every payment.
Trades, charges, fees and dividends come from data/*.json (typed in from Dhan and smallcase);
only prices refresh automatically (Yahoo Finance). Any failure leaves the old page in place."""
import json, pathlib, datetime as dt
import pandas as pd, yfinance as yf

R = pathlib.Path(__file__).parent
T = json.loads((R / "data/trades.json").read_text())
C = json.loads((R / "data/costs.json").read_text())
BENCH = "NIFTYMIDCAP150.NS"
start = T["invested_on"]
batches = sorted(T["batches"], key=lambda b: b["date"])
syms = sorted({o["tkr"] for b in batches for o in b["orders"]})

raw = yf.download([s + ".NS" for s in syms] + [BENCH], start=start, auto_adjust=False, progress=False)["Close"]
days = [d for d in raw.index if raw.loc[d, [s + ".NS" for s in syms]].notna().sum() > len(syms) // 2]
px = raw.loc[days].ffill()

def split_factor(sym, after):
    # Yahoo closes are split-adjusted, so quantities before an ex-date must be scaled up to match
    f = 1
    for s in T["splits"]:
        if s["tkr"] == sym and s["ex_date"] > after:
            f *= s["ratio"]
    return f

def state(day):
    pos, cost, realised, buys, sells = {}, {}, 0.0, 0.0, 0.0
    events = [(b["date"], 1, b) for b in batches if b["date"] <= day]
    events += [(s["ex_date"], 0, s) for s in T["splits"] if s["ex_date"] <= day]
    for _, kind, e in sorted(events, key=lambda x: (x[0], x[1])):
        if kind == 0:
            if pos.get(e["tkr"]):
                pos[e["tkr"]] *= e["ratio"]
            continue
        buys += e["buy_value"]; sells += e["sell_value"]
        for o in e["orders"]:
            t, q, p = o["tkr"], o["qty"], o["avg_price"]
            if o["side"] == "BUY":
                pos[t] = pos.get(t, 0) + q; cost[t] = cost.get(t, 0) + q * p
            else:
                if pos.get(t, 0) < q:
                    raise SystemExit(f"ABORT: selling more {t} than held on {e['date']}")
                avg = cost[t] / pos[t]
                realised += q * (p - avg); cost[t] -= q * avg; pos[t] -= q
    return {t: q for t, q in pos.items() if q}, cost, realised, buys, sells

def money_put_in(day):
    # smallcase's definition: first investment plus any rebalance that needed extra money
    net = {}
    for b in batches:
        if b["date"] <= day:
            net[b["group"]] = net.get(b["group"], 0) + b["buy_value"] - b["sell_value"]
    return sum(v for v in net.values() if v > 0)

def upto(rows, day):
    return sum(r["amount"] for r in rows if r["date"] <= day)

series = []
for d in days:
    day = str(d.date())
    pos, cost, realised, buys, sells = state(day)
    value = 0.0
    for t, q in pos.items():
        p = px.loc[d, t + ".NS"]
        if pd.isna(p):
            raise SystemExit(f"ABORT: no price for {t} on {day}")
        value += q * split_factor(t, day) * float(p)
    div = sum(x[2] for x in C["dividends"] if x[0] <= day)
    gross = value + sells - buys + div
    costs = upto(C["trade_charges"], day) + upto(C["dp_charges"], day) + upto(C["subscription_fees"], day)
    base = money_put_in(day)
    series.append({"d": day, "value": value, "gross": gross, "net": gross - costs, "base": base,
                   "gross_pct": gross / base * 100, "net_pct": (gross - costs) / base * 100})

b = px[BENCH].dropna()
bench = [{"d": str(i.date()), "pct": (float(v) / float(b.iloc[0]) - 1) * 100} for i, v in b.items()]

last = series[-1]; day = last["d"]
# fees and charges dated after the latest price day still count in today's totals
tc = sum(r["amount"] for r in C["trade_charges"]); dp = sum(r["amount"] for r in C["dp_charges"])
fee = sum(r["amount"] for r in C["subscription_fees"]); div = sum(x[2] for x in C["dividends"])
pos, cost, realised, buys, sells = state("9999")
value = last["value"]; held_cost = sum(cost[t] for t in pos)
unreal = value - held_cost; base = money_put_in("9999")
gross = value + sells - buys + div
net = gross - tc - dp - fee
assert abs((unreal + realised + div) - gross) < 1, "profit does not tie out"
exit_ch = value * (0.001 + (0.0000307 + 0.000001) * 1.18) + 14.75 * len(pos)
gain_for_tax = max(0.0, value + sells - buys - (exit_ch - value * 0.001))
tax = gain_for_tax * 0.208

def rs(x, dec=0):
    s = f"{abs(x):.{dec}f}"; whole, _, frac = s.partition(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:]); head = head[:-2]
        whole = ",".join([head] + parts + [tail])
    return ("−" if x < 0 and float(s) else "") + "₹" + whole + (("." + frac) if frac else "")
def pc(x): return f"{x:+.2f}%".replace("-", "−")
def cls(x): return "good" if x >= 0 else "bad"
def nice(d): return dt.date.fromisoformat(d).strftime("%-d %b %Y")

def row(label, amount, note="", strong=False, show_pct=False, signed=False):
    p = pc(amount / base * 100) if show_pct else ""
    c = cls(amount) if signed else ""
    return (f'<tr class="{"total" if strong else ""}"><td>{label}<div class="note">{note}</div></td>'
            f'<td class="{c}">{rs(amount, 2)}</td><td class="{c}">{p}</td></tr>')

bridge = "".join([
    row("Value of the shares you hold today", value, f"{len(pos)} stocks at Yahoo prices, {nice(day)}"),
    row("+ Everything you received from sales", sells),
    row("− Everything you paid for shares", -buys, "first investment plus every later purchase"),
    row("+ Dividends received", div, "from Dhan's dividend report"),
    row("Return before costs (smallcase's method)", gross, "profit ÷ money put in", True, True, True),
    row("− Brokerage, STT, stamp duty, exchange fees, GST", -tc, "worked out from Dhan's ledger", show_pct=True),
    row("− Demat (DP) charges on sales", -dp, "₹14.75 for each stock sold, from Dhan's ledger", show_pct=True),
    row("− Value Stocks subscription fees", -fee, f'{len(C["subscription_fees"])} payments in smallcase billing history', show_pct=True),
    row("What you have really made, before income tax", net, "", True, True, True),
])

exit_rows = "".join([
    row("Profit after all payments so far", net, show_pct=True),
    row("− Estimated charges to sell everything today", -exit_ch, "STT, exchange fees, GST and DP charges at standard rates", show_pct=True),
    row("− Rough short-term capital gains tax", -tax, "20% + 4% cess on the net share gain, as if you had no other gains or losses", show_pct=True),
    row("Rough amount left if you exited today", net - exit_ch - tax, "excludes tax on dividends and any surcharge", True, True, True),
])

split_rows = "".join([
    row("Gain on shares you still hold", unreal, f"against a cost of {rs(held_cost)}", signed=True),
    row("Gain or loss on shares already sold", realised, signed=True),
    row("Dividends", div, signed=True),
    row("Return before costs", gross, "", True, True, True),
])

cost_rows = ""
for g in sorted({x["group"] for x in batches}):
    bs = [x for x in batches if x["group"] == g]
    ds = sorted({x["date"] for x in bs})
    nxt = min([x["group"] for x in batches if x["group"] > g], default="9999")
    t_ = sum(r["amount"] for r in C["trade_charges"] if r["date"] in ds)
    d_ = sum(r["amount"] for r in C["dp_charges"] if g < r["date"] <= nxt)
    cost_rows += (f'<tr><td>{nice(g)}<div class="note">{"First investment" if g == start else "Rebalance"}</div></td>'
                  f'<td>{rs(sum(x["buy_value"] for x in bs))}</td><td>{rs(sum(x["sell_value"] for x in bs))}</td>'
                  f'<td>{rs(t_, 2)}</td><td>{rs(d_, 2)}</td><td>{rs(t_ + d_, 2)}</td></tr>')
cost_rows += f'<tr class="total"><td>Total</td><td>{rs(buys)}</td><td>{rs(sells)}</td><td>{rs(tc,2)}</td><td>{rs(dp,2)}</td><td>{rs(tc+dp,2)}</td></tr>'
fee_rows = "".join(f'<tr><td>{nice(r["date"])}</td><td>{rs(r["amount"],2)}</td></tr>' for r in C["subscription_fees"])
fee_rows += f'<tr class="total"><td>Total</td><td>{rs(fee,2)}</td></tr>'
avg_fee = fee / len(C["subscription_fees"])

hold = []
for t, q in pos.items():
    cur = float(px[t + ".NS"].iloc[-1]); avg = cost[t] / q
    hold.append((t, q, avg, cost[t], q * cur / value * 100, cur, (cur / avg - 1) * 100))
hold.sort(key=lambda h: -h[4])
hold_rows = "".join(f'<tr><td>{t.replace("&","&amp;")}</td><td>{q}</td><td>{a:,.2f}</td><td>{rs(c)}</td><td>{w:.2f}%</td><td>{p:,.2f}</td><td class="{cls(g)}">{pc(g)}</td></tr>'
                    for t, q, a, c, w, p, g in hold)

def stat(v, l, c=""): return f'<div class="stat"><div class="v {c}">{v}</div><div class="l">{l}</div></div>'
bpct = bench[-1]["pct"]
stats = "".join([stat(rs(base), "Money put in"), stat(rs(value), "Value today"),
                 stat(pc(gross / base * 100), "Before costs", cls(gross)),
                 stat(pc(net / base * 100), "After all payments", cls(net)),
                 stat(rs(net), "Real profit before tax", cls(net)),
                 stat(pc(bpct), "Nifty Midcap 150", cls(bpct))])

chart = {"gross": [{"time": s["d"], "value": round(s["gross_pct"], 2)} for s in series],
         "net": [{"time": s["d"], "value": round(s["net_pct"], 2)} for s in series],
         "bench": [{"time": s["d"], "value": round(s["pct"], 2)} for s in bench]}

html = (R / "template.html").read_text()
for k, v in {"NAME": T["name"], "ASOF": nice(day), "START": nice(start), "STATS": stats, "BRIDGE": bridge,
             "SPLIT": split_rows, "COSTS": cost_rows, "FEES": fee_rows, "EXIT": exit_rows, "HOLD": hold_rows,
             "NHOLD": str(len(pos)), "AVGFEE": rs(avg_fee), "YEARFEE": rs(avg_fee * 12),
             "YEARPCT": f"{avg_fee * 12 / value * 100:.1f}%", "COSTSDATE": nice(C["as_of"]),
             "COSTSHARE": f"{(tc + dp + fee) / gross * 100:.0f}%" if gross > 0 else "more than all",
             "DAY1": f"{series[0]['gross_pct']:.2f}%", "CHART": json.dumps(chart)}.items():
    html = html.replace("{{" + k + "}}", v)
assert "{{" not in html.split("<script")[0]
(R / "index.html").write_text(html)
print(f"{day}: value {value:,.0f} | before costs {gross:,.0f} ({gross/base*100:.2f}%) | costs {tc+dp+fee:,.0f} | "
      f"net {net:,.0f} ({net/base*100:.2f}%) | if exited {net-exit_ch-tax:,.0f} | midcap150 {bpct:.2f}% | {len(series)} days")
if __name__ == "__main__" and "--check" in __import__("sys").argv:
    for s_ in series[:5] + series[39:43] + series[::12] + series[-3:]:
        print(s_["d"], round(s_["value"]), f'{s_["gross_pct"]:.2f} {s_["net_pct"]:.2f}')
    j = [abs(a["gross_pct"] - b_["gross_pct"]) for a, b_ in zip(series, series[1:])]
    print("largest one-day move", round(max(j), 2), series[j.index(max(j)) + 1]["d"])
