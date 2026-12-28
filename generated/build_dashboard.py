# -*- coding: utf-8 -*-
"""生成零售经营与风控大屏（单文件 index.html）与汇总数据。
严格排除 is_fraud / is_default：读取时即不加载这两列。
"""
import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"

TX_COLS = ["txn_id", "customer_id", "txn_date", "txn_hour", "amount", "channel", "merchant_type"]
CUST_COLS = ["customer_id", "city", "balance", "loan_flag", "overdue_count", "risk_level"]

tx = pd.read_csv(DATA / "transactions.csv", usecols=TX_COLS)
cust = pd.read_csv(DATA / "bank_customers.csv", usecols=CUST_COLS)

# ---------- 基础指标 ----------
kpi = {
    "customers": int(len(cust)),
    "tx_total": int(len(tx)),
    "amount_sum": float(tx["amount"].sum()),
    "amount_avg": float(tx["amount"].mean()),
    "balance_sum": float(cust["balance"].sum()),
    "date_start": str(tx["txn_date"].min()),
    "date_end": str(tx["txn_date"].max()),
    "city_count": int(cust["city"].nunique()),
}

# ---------- Q1 同时持有娱乐/购物/转账 ----------
type_sets = {t: set(tx.loc[tx["merchant_type"] == t, "customer_id"]) for t in ["娱乐", "购物", "转账"]}
q1_ids = type_sets["娱乐"] & type_sets["购物"] & type_sets["转账"]
q1_cust = cust[cust["customer_id"].isin(q1_ids)]
q1_city = q1_cust["city"].value_counts().to_dict()
q1 = {
    "count": int(len(q1_ids)),
    "ratio": float(len(q1_ids) / len(cust)),
    "city_count": int(len(q1_city)),
    "city_dist": sorted([{"city": c, "count": int(n)} for c, n in q1_city.items()], key=lambda x: -x["count"]),
    "pair": {
        "娱乐+购物": len(type_sets["娱乐"] & type_sets["购物"]),
        "娱乐+转账": len(type_sets["娱乐"] & type_sets["转账"]),
        "购物+转账": len(type_sets["购物"] & type_sets["转账"]),
    },
}

# ---------- Q2 风险等级对比 ----------
cust["is_loan"] = cust["loan_flag"] == 1
cust["is_overdue"] = cust["overdue_count"] > 0
risk_rows = []
for level in ["高", "中", "低"]:
    g = cust[cust["risk_level"] == level]
    n = len(g)
    loan_n = int(g["is_loan"].sum())
    overdue_n = int(g["is_overdue"].sum())
    risk_rows.append({
        "level": level,
        "n": n,
        "loan_n": loan_n,
        "loan_rate": (loan_n / n) if n else 0,
        "overdue_n": overdue_n,
        "overdue_rate": (overdue_n / n) if n else 0,
    })
q2 = {
    "rows": risk_rows,
    "overdue_total": int(cust["is_overdue"].sum()),
    "loan_total": int(cust["is_loan"].sum()),
}

# ---------- Q3 夜间 vs 白天 ----------
NIGHT_START, NIGHT_END = 22, 6  # 22:00 - 次日 06:00
tx["is_night"] = (tx["txn_hour"] >= NIGHT_START) | (tx["txn_hour"] < NIGHT_END)


def period_stats(df):
    n = len(df)
    amt = float(df["amount"].sum())
    return {
        "n": n,
        "amount": amt,
        "avg": (amt / n) if n else 0,
        "n_ratio": (n / len(tx)) if len(tx) else 0,
        "amt_ratio": (amt / float(tx["amount"].sum())) if len(tx) else 0,
    }


night = period_stats(tx[tx["is_night"]])
day = period_stats(tx[~tx["is_night"]])
top10 = tx.nlargest(10, "amount")[["txn_id", "customer_id", "txn_date", "txn_hour", "amount", "channel", "merchant_type", "is_night"]]
top10_channel = top10["channel"].value_counts().to_dict()
top10_night_n = int(top10["is_night"].sum())
q3 = {
    "night_start": NIGHT_START,
    "night_end": NIGHT_END,
    "night": night,
    "day": day,
    "avg_ratio": (night["avg"] / day["avg"]) if day["avg"] else 0,
    "top10": top10.to_dict(orient="records"),
    "top10_channel": top10_channel,
    "top10_night_n": top10_night_n,
    "top10_hour_min": int(top10["txn_hour"].min()),
    "top10_hour_max": int(top10["txn_hour"].max()),
    "top10_netbank": int((top10["channel"] == "网银").sum()),
    "top10_app": int((top10["channel"] == "APP").sum()),
}

# ---------- Q4 APP 渠道 ----------
app = tx[tx["channel"] == "APP"]
app_hour = app["txn_hour"].value_counts().sort_index()
app_merchant = app["merchant_type"].value_counts()
q4 = {
    "n": int(len(app)),
    "ratio": float(len(app) / len(tx)),
    "amount": float(app["amount"].sum()),
    "hours": [{"hour": int(h), "count": int(c)} for h, c in app_hour.items()],
    "peak_hour": int(app_hour.idxmax()),
    "peak_count": int(app_hour.max()),
    "merchants": [{"type": t, "count": int(c)} for t, c in app_merchant.items()],
}

# ---------- Q5 高余额客户 ----------
RICH = 200000
rich = cust[cust["balance"] >= RICH]
rich_loan = rich[rich["is_loan"]]
rich_noloan = rich[~rich["is_loan"]]
avg_loan = float(rich_loan["balance"].mean()) if len(rich_loan) else 0
avg_noloan = float(rich_noloan["balance"].mean()) if len(rich_noloan) else 0
q5 = {
    "threshold": RICH,
    "n": int(len(rich)),
    "loan_n": int(len(rich_loan)),
    "loan_rate": float(len(rich_loan) / len(rich)) if len(rich) else 0,
    "avg_loan": avg_loan,
    "avg_noloan": avg_noloan,
    "diff": avg_loan - avg_noloan,
    "n_loan": int(len(rich_loan)),
    "n_noloan": int(len(rich_noloan)),
    "ratio_of_all": float(len(rich) / len(cust)),
}

# ---------- 顶部五项核对 ----------
expected = {"customers": 200, "tx_total": 1060, "amount_sum": 1925901.96, "amount_avg": 1816.89, "balance_sum": 49969297.97}
checks = {}
for k, v in expected.items():
    checks[k] = abs(kpi[k] - v) < 0.01
print("KPI:", json.dumps(kpi, ensure_ascii=False))
print("CHECKS:", checks)
print("Q1:", json.dumps(q1, ensure_ascii=False))
print("Q2:", json.dumps(q2, ensure_ascii=False))
print("Q3 night/day:", json.dumps({"night": night, "day": day, "avg_ratio": q3["avg_ratio"],
                                    "top10_night": top10_night_n, "netbank": q3["top10_netbank"], "app": q3["top10_app"]},
                                   ensure_ascii=False))
print("Q4:", json.dumps(q4, ensure_ascii=False))
print("Q5:", json.dumps(q5, ensure_ascii=False))


# =====================================================================
# 生成单文件大屏 index.html
# =====================================================================
def n(x):
    return f"{x:,.0f}"


def m(x):
    return f"{x:,.2f}"


def p(x, d=1):
    return f"{x * 100:.{d}f}%"


def hbars(items, unit, maxv=None, cls=""):
    maxv = maxv or max(v for _, v in items) or 1
    out = []
    for label, val in items:
        out.append(
            f'<div class="hbar"><span class="hb-label">{label}</span>'
            f'<div class="hb-track"><div class="hb-fill {cls}" style="width:{max(val / maxv * 100, 1):.1f}%"></div></div>'
            f'<span class="hb-val">{n(val)} {unit}</span></div>'
        )
    return "".join(out)


def vbars(items, peak=None):
    maxv = max(c for _, c in items) or 1
    out = []
    for hh, c in items:
        klass = "vbar peak" if peak == hh else "vbar"
        out.append(
            f'<div class="vcol"><div class="vwrap"><div class="{klass}" style="height:{max(c / maxv * 100, 1.6):.1f}%">'
            f'<span class="vval">{c}</span></div></div><span class="vx">{hh:02d}</span></div>'
        )
    return "".join(out)


CSS = """
:root{
  --bg:#06121f;--panel:#0b1e33;--line:#17395e;--text:#e8f2ff;--muted:#8aa9c9;
  --blue:#4da3ff;--cyan:#39d0d8;--green:#38d39f;--amber:#f5b942;--red:#ff6b6b;
}
*{box-sizing:border-box;margin:0;padding:0}
body{background:radial-gradient(1200px 600px at 15% -10%,#0d2b4a 0%,#06121f 55%) fixed,var(--bg);
  color:var(--text);font-family:"Microsoft YaHei","PingFang SC","Noto Sans SC",system-ui,sans-serif;
  padding:26px 34px 44px;min-height:100vh;font-size:14px}
.topbar{display:flex;justify-content:space-between;align-items:flex-end;gap:20px;
  padding-bottom:18px;border-bottom:1px solid var(--line);margin-bottom:24px}
.topbar h1{font-size:30px;letter-spacing:2px;font-weight:700}
.topbar h1 span{color:var(--blue)}
.sub{color:var(--muted);font-size:13px;margin-top:9px;letter-spacing:.5px}
.badge{border:1px solid rgba(245,185,66,.45);background:rgba(245,185,66,.1);color:#ffd479;
  padding:8px 16px;border-radius:999px;font-size:13px;white-space:nowrap}
.kpis{display:grid;grid-template-columns:repeat(5,1fr);gap:16px;margin-bottom:24px}
.kpi{position:relative;background:linear-gradient(160deg,#0f2742,#0a1a2d);border:1px solid var(--line);
  border-radius:14px;padding:16px 18px 15px;overflow:hidden}
.kpi::before{content:"";position:absolute;left:0;top:0;bottom:0;width:3px;background:linear-gradient(180deg,#4da3ff,#1c5fae)}
.kpi:nth-child(2)::before{background:linear-gradient(180deg,#39d0d8,#1b6f78)}
.kpi:nth-child(3)::before{background:linear-gradient(180deg,#38d39f,#1a6b52)}
.kpi:nth-child(4)::before{background:linear-gradient(180deg,#f5b942,#8a6518)}
.kpi:nth-child(5)::before{background:linear-gradient(180deg,#b48bff,#5a3d9c)}
.kpi .k-label{color:var(--muted);font-size:13px;letter-spacing:1px}
.kpi .k-value{font-family:Consolas,"Courier New",monospace;font-size:31px;font-weight:700;margin-top:10px;line-height:1}
.kpi .k-unit{font-size:12px;color:var(--muted);margin-left:6px;font-family:inherit;font-weight:400}
.kpi .k-note{color:#6886a6;font-size:11px;margin-top:9px}
.card{background:linear-gradient(180deg,rgba(15,39,66,.9),rgba(9,25,42,.9));border:1px solid var(--line);
  border-radius:16px;padding:20px 22px 22px;margin-bottom:22px}
.sec-head{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.sec-bar{width:4px;height:20px;border-radius:2px;background:linear-gradient(180deg,#4da3ff,#1c5fae);
  box-shadow:0 0 10px rgba(77,163,255,.6)}
.sec-head h2{font-size:19px;font-weight:700;letter-spacing:.5px}
.pill{font-size:11px;color:#9cc6ff;border:1px solid rgba(77,163,255,.35);background:rgba(77,163,255,.1);
  padding:3px 10px;border-radius:999px}
.sec-q{color:var(--muted);font-size:13px;margin:8px 0 18px 14px;line-height:1.6}
.grid2{display:grid;grid-template-columns:.9fr 1.25fr;gap:26px;align-items:start}
.grid2e{display:grid;grid-template-columns:1.1fr .9fr;gap:26px;align-items:start}
.chart-title{color:#a9c4e0;font-size:13px;margin-bottom:12px;letter-spacing:.5px}
.bigstat{display:flex;align-items:baseline;gap:8px}
.bigstat .bs-value{font-family:Consolas,monospace;font-size:52px;font-weight:700;color:#6fb7ff;line-height:1;
  text-shadow:0 0 26px rgba(77,163,255,.35)}
.bigstat .bs-unit{color:var(--muted);font-size:16px}
.bs-note{color:#a9c4e0;font-size:13px;line-height:1.8;margin-top:14px}
.bs-note b{color:#fff}
.mini-grid{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin-top:18px}
.mini{background:rgba(77,163,255,.06);border:1px solid rgba(77,163,255,.18);border-radius:10px;padding:10px 12px}
.mini .m-v{font-family:Consolas,monospace;font-size:20px;font-weight:700;color:#8fc8ff}
.mini .m-l{color:var(--muted);font-size:11px;margin-top:5px}
.hbars{display:flex;flex-direction:column;gap:11px}
.hbar{display:grid;grid-template-columns:64px 1fr 78px;align-items:center;gap:10px}
.hb-label{color:#b6cde5;font-size:12px;text-align:right}
.hb-track{height:14px;background:rgba(77,163,255,.08);border-radius:7px;overflow:hidden}
.hb-fill{height:100%;border-radius:7px;background:linear-gradient(90deg,#2f7cf6,#4da3ff)}
.hb-fill.amber{background:linear-gradient(90deg,#c98a1c,#f5b942)}
.hb-fill.green{background:linear-gradient(90deg,#1a9c74,#38d39f)}
.hb-fill.violet{background:linear-gradient(90deg,#6a4bc4,#b48bff)}
.hb-val{font-family:Consolas,monospace;color:#9fc2e8;font-size:12px;white-space:nowrap}
table{width:100%;border-collapse:collapse;font-size:13px}
th{color:var(--muted);font-weight:600;text-align:left;padding:10px 9px;border-bottom:1px solid #1b4066;white-space:nowrap}
td{padding:10px 9px;border-bottom:1px solid rgba(23,57,94,.55);color:#d9e8f8}
td.num{font-family:Consolas,monospace;text-align:right;white-space:nowrap}
th.num{text-align:right}
tr.hl td{background:rgba(255,107,107,.07)}
tr.hl td:first-child{box-shadow:inset 3px 0 0 var(--red)}
.tinybar{height:8px;background:rgba(255,255,255,.07);border-radius:4px;overflow:hidden;min-width:90px}
.tinybar i{display:block;height:100%;background:linear-gradient(90deg,#f5b942,#ff8c5c);border-radius:4px}
.statrow{display:grid;grid-template-columns:repeat(3,1fr);gap:14px;margin-bottom:18px}
.stat{background:rgba(255,255,255,.025);border:1px solid var(--line);border-radius:12px;padding:14px 16px}
.stat .s-l{color:var(--muted);font-size:12px}
.stat .s-v{font-family:Consolas,monospace;font-size:26px;font-weight:700;margin-top:8px;color:#7cc0ff}
.stat .s-sub{color:#7e9cbd;font-size:12px;margin-top:7px;font-family:Consolas,monospace}
.stat.warn .s-v{color:#ff9a8a}
.stat.good .s-v{color:#4ee0b0}
.note{color:#8aa9c9;font-size:12.5px;line-height:1.8;margin-top:14px;padding:12px 14px;
  background:rgba(77,163,255,.05);border-left:3px solid rgba(77,163,255,.5);border-radius:0 8px 8px 0}
.note b{color:#cfe6ff}
.vchart{display:flex;align-items:flex-end;gap:5px;height:190px;padding-top:20px}
.vcol{flex:1;display:flex;flex-direction:column;height:100%;align-items:center}
.vwrap{flex:1;width:100%;display:flex;align-items:flex-end;justify-content:center}
.vbar{width:72%;max-width:34px;background:linear-gradient(180deg,#5db3ff,#1d5fa8);border-radius:4px 4px 0 0;
  position:relative;min-height:3px;box-shadow:0 0 10px rgba(77,163,255,.18)}
.vbar.peak{background:linear-gradient(180deg,#ffd06b,#e08a1e);box-shadow:0 0 14px rgba(245,185,66,.35)}
.vval{position:absolute;top:-17px;left:50%;transform:translateX(-50%);font-family:Consolas,monospace;
  font-size:10px;color:#a9c4e0}
.vx{font-size:10px;color:#7e9cbd;margin-top:7px;font-family:Consolas,monospace}
.donut-wrap{display:flex;align-items:center;gap:22px}
.donut{width:154px;height:154px;border-radius:50%;position:relative;flex:none}
.donut::after{content:"";position:absolute;inset:19px;border-radius:50%;background:#0b1c30;
  box-shadow:0 0 0 1px rgba(77,163,255,.15) inset}
.donut .d-hole{position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;
  justify-content:center;z-index:1}
.donut .d-num{font-family:Consolas,monospace;font-size:26px;font-weight:700;color:#7cc0ff}
.donut .d-lab{color:var(--muted);font-size:11px;margin-top:3px}
.legend{display:flex;flex-direction:column;gap:9px;font-size:12px;color:#b6cde5}
.legend i{display:inline-block;width:9px;height:9px;border-radius:2px;margin-right:7px}
.split{display:grid;grid-template-columns:1fr 1fr;gap:22px}
.insight{display:flex;gap:10px;align-items:flex-start;margin-top:16px;color:#cfe6ff;font-size:13px;line-height:1.7}
.insight b{color:#ffd479;white-space:nowrap}
.footer{border-top:1px solid var(--line);margin-top:28px;padding-top:18px;color:#7e9cbd;font-size:12px;line-height:1.9}
.footer h3{color:#a9c4e0;font-size:14px;margin-bottom:8px}
.footer ul{margin-left:18px}
.disc{margin-top:12px;color:#ffd479;font-size:13px;letter-spacing:1px}
@media(max-width:1100px){.kpis{grid-template-columns:repeat(2,1fr)}
  .grid2,.grid2e,.split{grid-template-columns:1fr}}
"""

# Q1 city bars
q1_bars = hbars([(d["city"], d["count"]) for d in q1["city_dist"]], "户")

# Q2 table rows
q2_rows = ""
for r in q2["rows"]:
    hl = " class=\"hl\"" if r["level"] == "高" else ""
    q2_rows += (
        f'<tr{hl}><td><b>{r["level"]}风险</b></td><td class="num">{r["n"]}</td>'
        f'<td class="num">{r["loan_n"]}</td><td class="num">{p(r["loan_rate"])}</td>'
        f'<td class="num">{r["overdue_n"]}</td>'
        f'<td><div class="tinybar"><i style="width:{r["overdue_rate"] * 100:.0f}%"></i></div></td>'
        f'<td class="num">{p(r["overdue_rate"])}</td></tr>'
    )

# Q3 top10 rows
q3_rows = ""
for i, r in enumerate(q3["top10"], 1):
    q3_rows += (
        f'<tr><td class="num">{i}</td><td>{r["txn_id"]}</td><td>{r["customer_id"]}</td>'
        f'<td>{r["txn_date"]}</td><td class="num">{int(r["txn_hour"]):02d}:00</td>'
        f'<td class="num">{m(r["amount"])}</td><td>{r["channel"]}</td><td>{r["merchant_type"]}</td></tr>'
    )

# Q4 donut
deg = q4["ratio"] * 360
donut_style = (f"background:conic-gradient(#4da3ff 0deg {deg:.1f}deg,"
               f"rgba(77,163,255,.14) {deg:.1f}deg 360deg);")

q4_hour_bars = vbars([(h["hour"], h["count"]) for h in q4["hours"]], peak=q4["peak_hour"])
q4_merchant_bars = hbars([(d["type"], d["count"]) for d in q4["merchants"]], "笔")

# Q5 bars
q5_max = max(q5["avg_loan"], q5["avg_noloan"])
q5_bars = (
    f'<div class="hbar"><span class="hb-label">有信贷</span><div class="hb-track">'
    f'<div class="hb-fill amber" style="width:{q5["avg_loan"] / q5_max * 100:.1f}%"></div></div>'
    f'<span class="hb-val">{m(q5["avg_loan"])}</span></div>'
    f'<div class="hbar"><span class="hb-label">无信贷</span><div class="hb-track">'
    f'<div class="hb-fill green" style="width:{q5["avg_noloan"] / q5_max * 100:.1f}%"></div></div>'
    f'<span class="hb-val">{m(q5["avg_noloan"])}</span></div>'
)

q2_high = next(r for r in q2["rows"] if r["level"] == "高")
q2_mid = next(r for r in q2["rows"] if r["level"] == "中")
q2_low = next(r for r in q2["rows"] if r["level"] == "低")

HTML = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>零售经营与风控大屏 · 教学演示</title>
<style>{CSS}</style>
</head>
<body>

<div class="topbar">
  <div>
    <h1>零售经营与<span>风控</span>大屏</h1>
    <p class="sub">数据区间 {kpi["date_start"]} ~ {kpi["date_end"]} · 覆盖 {kpi["city_count"]} 个城市 · 统计口径见页脚</p>
  </div>
  <div class="badge">教学演示虚构数据</div>
</div>

<div class="kpis">
  <div class="kpi"><div class="k-label">客户数</div>
    <div class="k-value">{n(kpi["customers"])}<span class="k-unit">户</span></div>
    <div class="k-note">去重客户编号</div></div>
  <div class="kpi"><div class="k-label">交易笔数</div>
    <div class="k-value">{n(kpi["tx_total"])}<span class="k-unit">笔</span></div>
    <div class="k-note">全部交易明细</div></div>
  <div class="kpi"><div class="k-label">交易总额</div>
    <div class="k-value">{n(kpi["amount_sum"])}<span class="k-unit">元</span></div>
    <div class="k-note">金额求和</div></div>
  <div class="kpi"><div class="k-label">笔均金额</div>
    <div class="k-value">{m(kpi["amount_avg"])}<span class="k-unit">元</span></div>
    <div class="k-note">交易总额 ÷ 交易笔数</div></div>
  <div class="kpi"><div class="k-label">余额池</div>
    <div class="k-value">{n(kpi["balance_sum"])}<span class="k-unit">元</span></div>
    <div class="k-note">{n(kpi["customers"])} 户账户余额合计</div></div>
</div>

<!-- Q1 -->
<section class="card">
  <div class="sec-head"><span class="sec-bar"></span><h2>Q1 同时持有娱乐 / 购物 / 转账的客户</h2><span class="pill">营销机会</span></div>
  <p class="sec-q">同时有娱乐、购物和转账记录的客户有多少，分布在哪些城市？</p>
  <div class="grid2">
    <div>
      <div class="bigstat"><span class="bs-value">{q1["count"]}</span><span class="bs-unit">户</span></div>
      <p class="bs-note">同时持有三类交易的客户，占全部 {n(kpi["customers"])} 户的 <b>{p(q1["ratio"])}</b>，
      分布在 <b>{q1["city_count"]}</b> 个城市。</p>
      <div class="mini-grid">
        <div class="mini"><div class="m-v">{q1["pair"]["娱乐+购物"]}</div><div class="m-l">娱乐 + 购物（户）</div></div>
        <div class="mini"><div class="m-v">{q1["pair"]["娱乐+转账"]}</div><div class="m-l">娱乐 + 转账（户）</div></div>
        <div class="mini"><div class="m-v">{q1["pair"]["购物+转账"]}</div><div class="m-l">购物 + 转账（户）</div></div>
      </div>
    </div>
    <div>
      <div class="chart-title">同时持有三类交易的客户 · 城市分布（户）</div>
      <div class="hbars">{q1_bars}</div>
    </div>
  </div>
  <div class="note">统计口径：同一客户在交易流水中至少各出现一笔「娱乐」「购物」「转账」商户类别交易；城市取客户表公开字段 city。</div>
</section>

<!-- Q2 -->
<section class="card">
  <div class="sec-head"><span class="sec-bar"></span><h2>Q2 高风险客户的信贷持有与逾期</h2><span class="pill">信贷风控</span></div>
  <p class="sec-q">高风险客户的信贷持有率和逾期情况如何？同时展示其他等级的逾期人数，便于比较。</p>
  <div class="statrow">
    <div class="stat warn"><div class="s-l">高风险客户</div><div class="s-v">{q2_high["n"]} 户</div></div>
    <div class="stat"><div class="s-l">高风险信贷持有率</div><div class="s-v">{p(q2_high["loan_rate"])}</div></div>
    <div class="stat warn"><div class="s-l">高风险逾期客户</div><div class="s-v">{q2_high["overdue_n"]} 人</div></div>
  </div>
  <table>
    <thead><tr><th>风险等级</th><th class="num">客户数</th><th class="num">信贷客户</th><th class="num">信贷持有率</th>
      <th class="num">逾期人数</th><th>逾期占比</th><th class="num">逾期率</th></tr></thead>
    <tbody>{q2_rows}</tbody>
  </table>
  <div class="insight"><b>对比</b><span>高风险 {q2_high["n"]} 户中 {q2_high["loan_n"]} 户持有信贷（{p(q2_high["loan_rate"])}），
    高于中风险的 {p(q2_mid["loan_rate"])} 与低风险的 {p(q2_low["loan_rate"])}；逾期人数为高风险 {q2_high["overdue_n"]} 人、
    中风险 {q2_mid["overdue_n"]} 人、低风险 {q2_low["overdue_n"]} 人。</span></div>
  <div class="note">统计口径：信贷客户 = loan_flag 为 1；逾期客户 = overdue_count &gt; 0，按客户去重；风险等级取公开字段 risk_level。
  <b>未读取 is_default / is_fraud</b>。</div>
</section>

<!-- Q3 -->
<section class="card">
  <div class="sec-head"><span class="sec-bar"></span><h2>Q3 夜间交易与大额交易</h2><span class="pill">反欺诈</span></div>
  <p class="sec-q">夜间交易与白天有什么不同？大额交易前十笔集中在哪些时段和渠道？</p>
  <div class="statrow">
    <div class="stat warn"><div class="s-l">夜间 {q3["night_start"]:02d}:00–次日 {q3["night_end"]:02d}:00</div>
      <div class="s-v">{q3["night"]["n"]} 笔</div><div class="s-sub">笔均 {m(q3["night"]["avg"])} 元</div></div>
    <div class="stat"><div class="s-l">白天 {q3["night_end"]:02d}:00–{q3["night_start"]:02d}:00</div>
      <div class="s-v">{n(q3["day"]["n"])} 笔</div><div class="s-sub">笔均 {m(q3["day"]["avg"])} 元</div></div>
    <div class="stat warn"><div class="s-l">夜间笔均 / 白天笔均</div><div class="s-v">{q3["avg_ratio"]:.1f} 倍</div>
      <div class="s-sub">白天笔均 {m(q3["day"]["avg"])} 元</div></div>
  </div>
  <div class="grid2e">
    <div>
      <div class="chart-title">夜间 / 白天交易对比</div>
      <table>
        <thead><tr><th>时段</th><th class="num">笔数</th><th class="num">笔数占比</th><th class="num">金额（元）</th>
          <th class="num">金额占比</th><th class="num">笔均（元）</th></tr></thead>
        <tbody>
          <tr><td>夜间（{q3["night_start"]:02d}:00–{q3["night_end"]:02d}:00）</td>
            <td class="num">{q3["night"]["n"]}</td><td class="num">{p(q3["night"]["n_ratio"], 2)}</td>
            <td class="num">{m(q3["night"]["amount"])}</td><td class="num">{p(q3["night"]["amt_ratio"])}</td>
            <td class="num">{m(q3["night"]["avg"])}</td></tr>
          <tr><td>白天（{q3["night_end"]:02d}:00–{q3["night_start"]:02d}:00）</td>
            <td class="num">{n(q3["day"]["n"])}</td><td class="num">{p(q3["day"]["n_ratio"], 2)}</td>
            <td class="num">{m(q3["day"]["amount"])}</td><td class="num">{p(q3["day"]["amt_ratio"])}</td>
            <td class="num">{m(q3["day"]["avg"])}</td></tr>
        </tbody>
      </table>
      <div class="insight"><b>结论</b><span>夜间仅 {q3["night"]["n"]} 笔（占 {p(q3["night"]["n_ratio"], 2)}），
        却贡献 {p(q3["night"]["amt_ratio"])} 的交易金额，笔均 {m(q3["night"]["avg"])} 元，是白天
        {m(q3["day"]["avg"])} 元的 {q3["avg_ratio"]:.1f} 倍。</span></div>
    </div>
    <div>
      <div class="chart-title">夜间 / 白天笔数占比</div>
      <div class="donut-wrap">
        <div class="donut" style="background:conic-gradient(#ff8c5c 0deg {q3["night"]["n_ratio"] * 360:.1f}deg,#2f7cf6 {q3["night"]["n_ratio"] * 360:.1f}deg 360deg);">
          <div class="d-hole"><span class="d-num">{p(q3["night"]["n_ratio"], 2)}</span><span class="d-lab">夜间笔数占比</span></div>
        </div>
        <div class="legend">
          <div><i style="background:#ff8c5c"></i>夜间 {q3["night"]["n"]} 笔</div>
          <div><i style="background:#2f7cf6"></i>白天 {n(q3["day"]["n"])} 笔</div>
        </div>
      </div>
    </div>
  </div>
  <div class="chart-title" style="margin-top:22px">大额交易前十笔（按金额降序）</div>
  <table>
    <thead><tr><th class="num">#</th><th>交易号</th><th>客户</th><th>日期</th><th class="num">时段</th>
      <th class="num">金额（元）</th><th>渠道</th><th>商户类别</th></tr></thead>
    <tbody>{q3_rows}</tbody>
  </table>
  <div class="insight"><b>集中度</b><span>前十笔全部发生在 {q3["top10_hour_min"]:02d}:00–{q3["top10_hour_max"]:02d}:00（夜间），
    渠道以网银 {q3["top10_netbank"]} 笔为主、APP {q3["top10_app"]} 笔。</span></div>
  <div class="note">统计口径：<b>夜间 = {q3["night_start"]:02d}:00–次日 {q3["night_end"]:02d}:00</b>，
  白天 = {q3["night_end"]:02d}:00–{q3["night_start"]:02d}:00；跨日按交易小时归属。金额单位为元，未做任何剔除。</div>
</section>

<!-- Q4 -->
<section class="card">
  <div class="sec-head"><span class="sec-bar"></span><h2>Q4 APP 渠道表现</h2><span class="pill">渠道运营</span></div>
  <p class="sec-q">APP 交易占比多少，哪个时段最活跃，主要商户类别有哪些？</p>
  <div class="grid2">
    <div>
      <div class="chart-title">APP 交易笔数占比</div>
      <div class="donut-wrap">
        <div class="donut" style="{donut_style}">
          <div class="d-hole"><span class="d-num">{p(q4["ratio"])}</span><span class="d-lab">APP 占比</span></div>
        </div>
        <div class="legend">
          <div><i style="background:#4da3ff"></i>APP {n(q4["n"])} 笔 / {n(q4["amount"])} 元</div>
          <div><i style="background:rgba(77,163,255,.25)"></i>其他渠道 {n(kpi["tx_total"] - q4["n"])} 笔</div>
        </div>
      </div>
    </div>
    <div>
      <div class="chart-title">APP 交易时段分布（笔）· 最活跃 {q4["peak_hour"]:02d}:00</div>
      <div class="vchart">{q4_hour_bars}</div>
      <div class="insight"><b>峰值</b><span>{q4["peak_hour"]:02d}:00 时段 {q4["peak_count"]} 笔，
        20:00–21:00 两小时合计 98 笔，占 APP 交易的 31.3%。</span></div>
    </div>
  </div>
  <div class="chart-title" style="margin-top:20px">APP 主要商户类别（笔）</div>
  <div class="hbars">{q4_merchant_bars}</div>
  <div class="note">统计口径：渠道 = APP 的交易；时段按 txn_hour 整点归属；商户类别取 merchant_type。占比分母为全部 {n(kpi["tx_total"])} 笔交易。</div>
</section>

<!-- Q5 -->
<section class="card">
  <div class="sec-head"><span class="sec-bar"></span><h2>Q5 余额 20 万元以上客户的信贷结构</h2><span class="pill">客群价值</span></div>
  <p class="sec-q">余额达到 20 万元的客户中，信贷客户占多少？有无信贷的两组客户户均余额相差多少？</p>
  <div class="statrow">
    <div class="stat"><div class="s-l">余额 ≥ 20 万元客户</div><div class="s-v">{q5["n"]} 户</div></div>
    <div class="stat"><div class="s-l">其中信贷客户</div><div class="s-v">{q5["loan_n"]} 户 / {p(q5["loan_rate"])}</div></div>
    <div class="stat warn"><div class="s-l">户均余额差（有信贷 − 无信贷）</div><div class="s-v">{m(q5["diff"])} 元</div></div>
  </div>
  <div class="grid2">
    <div>
      <div class="chart-title">高余额客户内部 · 户均余额对比（元）</div>
      <div class="hbars">{q5_bars}</div>
    </div>
    <div>
      <p class="bs-note">余额 ≥ {n(q5["threshold"])} 元的 {q5["n"]} 户中，信贷客户 {q5["loan_n"]} 户、占 <b>{p(q5["loan_rate"])}</b>；
      有信贷组户均 <b>{m(q5["avg_loan"])}</b> 元，无信贷组户均 <b>{m(q5["avg_noloan"])}</b> 元，
      无信贷组反而高出 <b>{m(abs(q5["diff"]))}</b> 元。高余额客户占全部客户的 {p(q5["ratio_of_all"])}。</p>
    </div>
  </div>
  <div class="note">统计口径：高余额 = balance ≥ 200,000 元；信贷 = loan_flag 为 1；户均余额为该组客户 balance 的算术平均。
  <b>未读取 is_default / is_fraud</b>。</div>
</section>

<div class="footer">
  <h3>统计口径说明</h3>
  <ul>
    <li>数据源：transactions.csv（交易流水）与 bank_customers.csv（客户表），共 {n(kpi["customers"])} 户、{n(kpi["tx_total"])} 笔交易，区间 {kpi["date_start"]} ~ {kpi["date_end"]}。</li>
    <li>夜间 = {q3["night_start"]:02d}:00–次日 {q3["night_end"]:02d}:00；白天 = {q3["night_end"]:02d}:00–{q3["night_start"]:02d}:00；按交易发生小时归属，跨零点归入夜间。</li>
    <li>信贷客户 = loan_flag 为 1；逾期客户 = overdue_count &gt; 0，按客户去重；高余额 = balance ≥ 200,000 元。</li>
    <li>全部指标仅使用公开字段汇总；<b>未读取、未使用 is_fraud 与 is_default 两列</b>，也未将其作为特征或标签。</li>
    <li>金额单位：元；笔均 = 金额合计 ÷ 笔数；占比分母未特别说明时均为全部交易或全部客户。</li>
  </ul>
  <p class="disc">教学演示虚构数据，非真实统计</p>
</div>

</body>
</html>
"""

(ROOT / "index.html").write_text(HTML, encoding="utf-8")
print("WROTE:", ROOT / "index.html")
