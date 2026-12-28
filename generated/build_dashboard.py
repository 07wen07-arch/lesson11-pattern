# -*- coding: utf-8 -*-
"""生成零售银行经营与风控大屏（单文件 index.html）。

- 五指指令区块：读取 data/dashboard_data.json，并把 JSON 全量内联进 HTML；
- 业务五题：只用公开字段从 transactions.csv / bank_customers.csv 复算；
- 暗桩纪律：读取 CSV 时即在 usecols 层排除 is_fraud / is_default。
"""
import html
import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"

FORBIDDEN = {"is_fraud", "is_default"}
TX_COLS = ["txn_id", "customer_id", "txn_date", "txn_hour", "amount", "channel", "merchant_type"]
CUST_COLS = ["customer_id", "age", "city", "balance", "loan_flag", "overdue_count", "risk_level"]

# 暗桩纪律：只加载公开字段，禁读列不得进入任何计算
assert not (set(TX_COLS) & FORBIDDEN), "交易表字段含禁读列"
assert not (set(CUST_COLS) & FORBIDDEN), "客户表字段含禁读列"

tx = pd.read_csv(DATA / "transactions.csv", usecols=TX_COLS)
cust = pd.read_csv(DATA / "bank_customers.csv", usecols=CUST_COLS)
assert not (FORBIDDEN & set(tx.columns)), "交易表加载了禁读列"
assert not (FORBIDDEN & set(cust.columns)), "客户表加载了禁读列"

dash_text = (DATA / "dashboard_data.json").read_text(encoding="utf-8")
dash = json.loads(dash_text)
assert not (FORBIDDEN & set(dash)), "dashboard_data.json 含禁读列"

# =====================================================================
# 基础口径与五个硬读数校验
# =====================================================================
kpi = dash["kpi"]
assert len(cust) == kpi["customers"] == 200
assert len(tx) == kpi["tx_total"] == 1060
assert cust["customer_id"].is_unique and tx["txn_id"].is_unique
assert abs(tx["amount"].sum() - kpi["tx_amount_sum"]) < 0.01
assert abs(tx["amount"].mean() - kpi["tx_amount_avg"]) < 0.01
assert abs(cust["balance"].sum() - kpi["balance_sum"]) < 0.01
assert abs(tx["amount"].sum() - 1925901.96) < 0.01
assert abs(tx["amount"].mean() - 1816.89) < 0.01
assert abs(cust["balance"].sum() - 49969297.97) < 0.01

trend = dash["monthly_trend"]
assert len(trend) == 6, "月度趋势应覆盖 6 个月"
assert sum(x["count"] for x in trend) == kpi["tx_total"]
assert abs(sum(x["amount"] for x in trend) - kpi["tx_amount_sum"]) < 0.01

co = dash["cooccur_matrix"]
co_labels = list(co.keys())
assert all(co[a][b] == co[b][a] for a in co_labels for b in co_labels), "共现矩阵不对称"
diag_max = max(co[k][k] for k in co_labels)
assert diag_max == 153, f"共现矩阵对角线最大值应为 153，实际 {diag_max}"

rules = dash["strong_rules_top"]
assert rules and rules[0]["rule"] == "{娱乐,转账}→{购物}"
assert abs(rules[0]["lift"] - 1.3196) < 0.0001

ep = dash["evening_profile"]
assert ep["evening_tx"] == 282
assert abs(ep["evening_ratio"] - 0.266) < 0.001
assert abs(ep["evening_amount_ratio"] - 0.1985) < 0.001
assert abs(ep["evening_avg"] - 1355.34) < 0.01
assert abs(ep["all_avg"] - 1816.89) < 0.01

top10_json = dash["large_tx_top10"]
top10_csv = tx.nlargest(10, "amount")
assert [r["txn_id"] for r in top10_json] == top10_csv["txn_id"].tolist(), "TOP10 与源数据不一致"
top10_channels = pd.Series([r["channel"] for r in top10_json]).value_counts().to_dict()
top10_merchants = pd.Series([r["merchant_type"] for r in top10_json]).value_counts().to_dict()
top10_netbank = int((pd.Series([r["channel"] for r in top10_json]) == "网银").sum())
top10_app = int((pd.Series([r["channel"] for r in top10_json]) == "APP").sum())
top10_hour_min = min(r["hour"] for r in top10_json)
top10_hour_max = max(r["hour"] for r in top10_json)

# 晚间 ≥19:00 与 CSV 交叉校验
ev_csv = tx[tx["txn_hour"] >= 19]
assert len(ev_csv) == ep["evening_tx"]
assert abs(ev_csv["amount"].sum() - ep["evening_amount"]) < 0.01
assert abs(ev_csv["amount"].mean() - ep["evening_avg"]) < 0.01

# =====================================================================
# Q1 同时持有娱乐/购物/转账（CSV 公开字段复算）
# =====================================================================
type_sets = {t: set(tx.loc[tx["merchant_type"] == t, "customer_id"]) for t in ["娱乐", "购物", "转账"]}
q1_ids = type_sets["娱乐"] & type_sets["购物"] & type_sets["转账"]
q1_cust = cust[cust["customer_id"].isin(q1_ids)]
q1_city = q1_cust["city"].value_counts().to_dict()
q1_city_dist = sorted([{"city": c, "count": int(n)} for c, n in q1_city.items()], key=lambda x: -x["count"])
q1_missing_city = int(q1_cust["city"].isna().sum())
q1 = {
    "count": int(len(q1_ids)),
    "ratio": float(len(q1_ids) / len(cust)),
    "city_count": len(q1_city_dist),
    "city_dist": q1_city_dist,
    "missing_city": q1_missing_city,
    "pair": {
        "娱乐+购物": len(type_sets["娱乐"] & type_sets["购物"]),
        "娱乐+转账": len(type_sets["娱乐"] & type_sets["转账"]),
        "购物+转账": len(type_sets["购物"] & type_sets["转账"]),
    },
}
city_missing_total = int(cust["city"].isna().sum())
age_missing_total = int(cust["age"].isna().sum())

# =====================================================================
# Q2 风险等级与信贷/逾期（CSV 公开字段复算）
# =====================================================================
cust["is_loan"] = cust["loan_flag"] == 1
cust["is_overdue"] = cust["overdue_count"] > 0
q2_rows = []
for level in ["高", "中", "低"]:
    g = cust[cust["risk_level"] == level]
    n_level = len(g)
    loan_n = int(g["is_loan"].sum())
    overdue_n = int(g["is_overdue"].sum())
    q2_rows.append({
        "level": level,
        "n": n_level,
        "loan_n": loan_n,
        "loan_rate": (loan_n / n_level) if n_level else 0,
        "overdue_n": overdue_n,
        "overdue_rate": (overdue_n / n_level) if n_level else 0,
        "avg_overdue": float(g["overdue_count"].mean()) if n_level else 0,
    })
q2_overdue_total = int(cust["is_overdue"].sum())
q2 = {
    "rows": q2_rows,
    "overdue_total": q2_overdue_total,
    "loan_total": int(cust["is_loan"].sum()),
}
for row in q2_rows:
    row["overdue_share"] = row["overdue_n"] / q2_overdue_total if q2_overdue_total else 0
assert q2_overdue_total == dash["risk_profile"]["overdue_customers"] == 68

# =====================================================================
# Q3 深夜 22:00–06:00 补充口径（CSV 公开字段复算）
# =====================================================================
NIGHT_START, NIGHT_END = 22, 6
EVENING_START = 19
Q4_LATE_HOURS = [20, 21]
Q4_LATE_NIGHT_HOURS = [1, 2, 3, 4]
LECTURE_EVENING_AVG = 1355.16  # 讲义 06 模板文字值；源数据实算为 evening_profile.evening_avg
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
q3 = {
    "night": night,
    "day": day,
    "avg_ratio": (night["avg"] / day["avg"]) if day["avg"] else 0,
}
ev_hours = [x for x in dash["hour_dist"] if EVENING_START <= x["hour"] <= Q4_LATE_HOURS[-1]]
night_hours_present = sorted(int(h) for h in tx.loc[tx["is_night"], "txn_hour"].unique())
night_zero_hours = [h for h in [22, 23, 0, 1, 2, 3, 4, 5] if h not in night_hours_present]
night_hour_range = f"{min(night_hours_present):02d}:00–{max(night_hours_present):02d}:00"

# =====================================================================
# Q4 APP 渠道（CSV 公开字段复算）
# =====================================================================
app = tx[tx["channel"] == "APP"]
app_hour_series = app["txn_hour"].value_counts().reindex(range(24), fill_value=0)
app_hour_counts = app["txn_hour"].value_counts().sort_index()
app_merchant = app["merchant_type"].value_counts()
app_zero_hours = [int(h) for h in range(24) if app_hour_series[int(h)] == 0]
q4 = {
    "n": int(len(app)),
    "ratio": float(len(app) / len(tx)),
    "amount": float(app["amount"].sum()),
    "avg": float(app["amount"].mean()),
    "hours": [{"hour": int(h), "count": int(c)} for h, c in app_hour_counts.items()],
    "peak_hour": int(app_hour_counts.idxmax()),
    "peak_count": int(app_hour_counts.max()),
    "evening_n": int((app["txn_hour"] >= EVENING_START).sum()),
    "evening_ratio": float((app["txn_hour"] >= EVENING_START).sum() / len(app)),
    "late_n": int(app["txn_hour"].isin(Q4_LATE_HOURS).sum()),
    "late_ratio": float(app["txn_hour"].isin(Q4_LATE_HOURS).sum() / len(app)),
    "late_night_n": int(app["txn_hour"].isin(Q4_LATE_NIGHT_HOURS).sum()),
    "merchants": [{"type": t, "count": int(c)} for t, c in app_merchant.items()],
    "zero_hours": app_zero_hours,
}

# 渠道横向对比（APP / 柜台 / 网银 / ATM）
channel_stats = []
for c in dash["channel_dist"]:
    sub = tx[tx["channel"] == c["channel"]]
    ev_sub = sub[sub["txn_hour"] >= EVENING_START]
    channel_stats.append({
        "channel": c["channel"],
        "count": int(len(sub)),
        "amount": float(sub["amount"].sum()),
        "avg": float(sub["amount"].mean()) if len(sub) else 0,
        "evening_n": int(len(ev_sub)),
        "evening_ratio": float(len(ev_sub) / len(sub)) if len(sub) else 0,
    })
assert sum(x["count"] for x in channel_stats) == kpi["tx_total"]
assert abs(sum(x["amount"] for x in channel_stats) - kpi["tx_amount_sum"]) < 0.01
channel_by_name = {x["channel"]: x for x in channel_stats}

# =====================================================================
# Q5 高余额客户（CSV 公开字段复算）
# =====================================================================
RICH = 200000
rich = cust[cust["balance"] >= RICH]
rich_loan = rich[rich["is_loan"]]
rich_noloan = rich[~rich["is_loan"]]
avg_loan = float(rich_loan["balance"].mean())
avg_noloan = float(rich_noloan["balance"].mean())
q5 = {
    "threshold": RICH,
    "n": int(len(rich)),
    "loan_n": int(len(rich_loan)),
    "noloan_n": int(len(rich_noloan)),
    "loan_rate": float(len(rich_loan) / len(rich)),
    "avg_loan": avg_loan,
    "avg_noloan": avg_noloan,
    "diff": avg_loan - avg_noloan,
    "std_loan": float(rich_loan["balance"].std()),
    "std_noloan": float(rich_noloan["balance"].std()),
    "ratio_of_all": float(len(rich) / len(cust)),
}
q5["diff_pct"] = abs(q5["diff"]) / q5["avg_noloan"]

# 文本中引用的派生读数统一从数据计算，避免图表与文案漂移
city_count = len(dash["city_dist"])
city_missing_ids = cust.loc[cust["city"].isna(), "customer_id"].tolist()
city_missing_ids_text = "、".join(city_missing_ids)
q1_missing_ids = q1_cust.loc[q1_cust["city"].isna(), "customer_id"].tolist()
q1_missing_ids_text = "、".join(q1_missing_ids)
trend_sum_count = sum(x["count"] for x in trend)
trend_sum_amt = sum(x["amount"] for x in trend)
trend_month_text = " / ".join(str(x["count"]) for x in trend)
diag_key = max(co_labels, key=lambda k: co[k][k])
cross_pairs = sorted(
    ((co[a][b], a, b) for i, a in enumerate(co_labels) for b in co_labels[i + 1:]),
    key=lambda x: -x[0],
)
cross_top3_text = " / ".join(f"{a}×{b} {v}" for v, a, b in cross_pairs[:3])
rules_top_n = len(rules)
top10_range = f"{top10_hour_min:02d}:00–{top10_hour_max:02d}:00"
top10_last_amt = float(top10_json[-1]["amount"])
top10_11th_amt = float(tx.nlargest(11, "amount").iloc[-1]["amount"])
top10_merchant_text = "、".join(f"{k} {v} 笔" for k, v in sorted(top10_merchants.items(), key=lambda kv: -kv[1]))

print("KPI:", json.dumps(kpi, ensure_ascii=False))
print("Q1:", json.dumps({k: v for k, v in q1.items() if k != "city_dist"}, ensure_ascii=False))
print("Q2:", json.dumps(q2, ensure_ascii=False))
print("Q3 night/day:", json.dumps({"night": night, "day": day, "ratio": q3["avg_ratio"]}, ensure_ascii=False))
print("Q4:", json.dumps({k: v for k, v in q4.items() if k != "hours"}, ensure_ascii=False))
print("Q5:", json.dumps(q5, ensure_ascii=False))
print("数据质量：city缺失", city_missing_total, "age缺失", age_missing_total)


# =====================================================================
# HTML 工具函数
# =====================================================================
def n(x):
    return f"{x:,.0f}"


def m(x):
    return f"{x:,.2f}"


def p(x, d=1):
    return f"{x * 100:.{d}f}%"


def esc(x):
    return html.escape(str(x))


def fmt_hour_list(hours):
    """把小时列表压成紧凑文本，例如 [0,3,5,6,7,8,22,23] → '00、03、05–08、22–23'。"""
    hs = sorted(set(int(h) for h in hours))
    if not hs:
        return "无"
    parts = []
    start = prev = hs[0]
    for h in hs[1:]:
        if h == prev + 1:
            prev = h
            continue
        parts.append(f"{start:02d}" if start == prev else f"{start:02d}–{prev:02d}")
        start = prev = h
    parts.append(f"{start:02d}" if start == prev else f"{start:02d}–{prev:02d}")
    return "、".join(parts)


def hbars(items, unit, maxv=None, cls=""):
    maxv = maxv or max(v for _, v in items) or 1
    out = []
    for label, val in items:
        out.append(
            f'<div class="hbar"><span class="hb-label">{esc(label)}</span>'
            f'<div class="hb-track"><div class="hb-fill {cls}" style="width:{max(val / maxv * 100, 1):.1f}%"></div></div>'
            f'<span class="hb-val">{n(val)} {unit}</span></div>'
        )
    return "".join(out)


def wide_bars(labels, counts, unit, extra_vals=None, cls=""):
    """带第二指标文本的条形：用于商户/渠道（笔数 + 金额万元）。"""
    maxv = max(counts) or 1
    out = []
    for i, (label, val) in enumerate(zip(labels, counts)):
        extra = f" / {extra_vals[i]}" if extra_vals else ""
        out.append(
            f'<div class="hbar wide"><span class="hb-label">{esc(label)}</span>'
            f'<div class="hb-track"><div class="hb-fill {cls}" style="width:{max(val / maxv * 100, 1):.1f}%"></div></div>'
            f'<span class="hb-val">{n(val)} {unit}{extra}</span></div>'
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


def heat_cell(v, mx, is_diag):
    ratio = v / mx if mx else 0
    alpha = 0.08 + 0.72 * ratio
    color = "#06121f" if ratio > 0.55 else "#e8f2ff"
    diag_cls = " diag" if is_diag else ""
    return f'<td class="heat-cell{diag_cls}" style="background:rgba(77,163,255,{alpha:.2f});color:{color}">{v}</td>'


def rule_row(rule, lmin, lmax):
    lift = rule["lift"]
    ratio = (lift - lmin) / (lmax - lmin) if lmax > lmin else 1
    alpha = 0.16 + 0.55 * ratio
    return (
        f'<tr><td>{esc(rule["rule"])}</td>'
        f'<td class="num">{rule["support"]:.4f}</td>'
        f'<td class="num">{rule["confidence"]:.4f}</td>'
        f'<td class="num"><span class="lift-badge" style="background:rgba(56,211,159,{alpha:.2f});color:#eafff7">'
        f'{lift:.4f}</span></td></tr>'
    )


# =====================================================================
# 组装各区块 HTML
# =====================================================================
# KPI 行
kpi_cards = f"""
  <div class="kpi"><div class="k-label">客户总数</div>
    <div class="k-value" data-kpi="customers">{n(kpi["customers"])}<span class="k-unit">户</span></div>
    <div class="k-note">去重客户编号</div></div>
  <div class="kpi"><div class="k-label">交易总笔数</div>
    <div class="k-value" data-kpi="tx_total">{n(kpi["tx_total"])}<span class="k-unit">笔</span></div>
    <div class="k-note">全部交易明细</div></div>
  <div class="kpi"><div class="k-label">交易总额</div>
    <div class="k-value" data-kpi="tx_amount_sum">{n(kpi["tx_amount_sum"])}<span class="k-unit">元</span></div>
    <div class="k-note">金额求和（{m(kpi["tx_amount_sum"])}）</div></div>
  <div class="kpi"><div class="k-label">笔均金额</div>
    <div class="k-value" data-kpi="tx_amount_avg">{m(kpi["tx_amount_avg"])}<span class="k-unit">元</span></div>
    <div class="k-note">交易总额 ÷ 交易笔数</div></div>
  <div class="kpi"><div class="k-label">余额池</div>
    <div class="k-value" data-kpi="balance_sum">{n(kpi["balance_sum"])}<span class="k-unit">元</span></div>
    <div class="k-note">{n(kpi["customers"])} 户账户余额合计</div></div>
"""

# 月度趋势（笔数 + 金额双条）
trend_max_cnt = max(x["count"] for x in trend)
trend_max_amt = max(x["amount"] for x in trend)
trend_rows = ""
for r in trend:
    trend_rows += (
        f'<div class="dual-row"><span class="dual-month">{r["month"]}</span><div class="dual-bars">'
        f'<div class="dual-line"><div class="dual-track"><div class="dual-fill cnt" style="width:{r["count"] / trend_max_cnt * 100:.1f}%"></div></div>'
        f'<span class="dual-val">{n(r["count"])} 笔</span></div>'
        f'<div class="dual-line"><div class="dual-track"><div class="dual-fill amt" style="width:{r["amount"] / trend_max_amt * 100:.1f}%"></div></div>'
        f'<span class="dual-val">{m(r["amount"])} 元</span></div>'
        f'</div></div>'
    )

# 六城分布
city_rows = ""
for c in dash["city_dist"]:
    city_rows += (
        f'<tr><td>{esc(c["city"])}</td><td class="num">{n(c["customers"])}</td>'
        f'<td class="num">{n(c["tx_count"])}</td><td class="num">{m(c["balance_avg"])}</td></tr>'
    )

# 商户类别 / 渠道分布
merchant_bars = wide_bars(
    [x["type"] for x in dash["merchant_dist"]],
    [x["count"] for x in dash["merchant_dist"]],
    "笔",
    [f'{x["amount"] / 10000:,.2f} 万' for x in dash["merchant_dist"]],
)
channel_bars = wide_bars(
    [x["channel"] for x in dash["channel_dist"]],
    [x["count"] for x in dash["channel_dist"]],
    "笔",
    [f'{x["amount"] / 10000:,.2f} 万' for x in dash["channel_dist"]],
)

# 客群画像（年龄 × 余额）
age_bars = hbars([(x["band"], x["count"]) for x in dash["age_dist"]], "人")
balance_bars = hbars([(x["band"], x["count"]) for x in dash["balance_dist"]], "户")

# 风险侧（非暗桩口径）
rp = dash["risk_profile"]
risk_bars = hbars(
    [("高风险", rp["risk_level_dist"].get("高", 0)),
     ("中风险", rp["risk_level_dist"].get("中", 0)),
     ("低风险", rp["risk_level_dist"].get("低", 0))],
    "户",
)

# 共现矩阵热力图
co_max = max(co[a][b] for a in co_labels for b in co_labels)
heat_head = "<tr><th></th>" + "".join(f"<th>{esc(x)}</th>" for x in co_labels) + "</tr>"
heat_rows = ""
for a in co_labels:
    heat_rows += f"<tr><th>{esc(a)}</th>" + "".join(
        heat_cell(co[a][b], co_max, a == b) for b in co_labels
    ) + "</tr>"

# 强规则表
rules_min = min(r["lift"] for r in rules)
rules_max = max(r["lift"] for r in rules)
rules_rows = "".join(rule_row(r, rules_min, rules_max) for r in rules)

# 大额交易 TOP10
top10_rows = ""
for i, r in enumerate(top10_json, 1):
    top10_rows += (
        f'<tr><td class="num">{i}</td><td>{esc(r["txn_id"])}</td><td>{esc(r["customer_id"])}</td>'
        f'<td>{esc(r["date"])}</td><td class="num">{int(r["hour"]):02d}:00</td>'
        f'<td class="num">{m(r["amount"])}</td><td>{esc(r["channel"])}</td><td>{esc(r["merchant_type"])}</td></tr>'
    )

# 晚间观察卡（≥19:00）
ev_hour_cards = ""
for h in ev_hours:
    ev_hour_cards += (
        f'<div class="mini"><div class="m-v">{n(h["count"])} 笔</div>'
        f'<div class="m-l">{h["hour"]:02d}:00–{h["hour"] + 1:02d}:00 · 金额 {n(h["amount"])} 元</div></div>'
    )

# Q1 城市条形（含未知 1 户）
q1_city_max = max([d["count"] for d in q1_city_dist] + [q1_missing_city]) or 1
q1_bars = hbars([(d["city"], d["count"]) for d in q1_city_dist], "户", maxv=q1_city_max)
if q1_missing_city:
    q1_bars += (
        f'<div class="hbar"><span class="hb-label">未知</span><div class="hb-track">'
        f'<div class="hb-fill gray" style="width:{q1_missing_city / q1_city_max * 100:.1f}%"></div></div>'
        f'<span class="hb-val">{n(q1_missing_city)} 户</span></div>'
    )
q1_top2 = "、".join(d["city"] for d in q1_city_dist[:2])
q1_top2_detail = f"{q1_city_dist[0]['city']} {q1_city_dist[0]['count']} 户、{q1_city_dist[1]['city']} {q1_city_dist[1]['count']} 户"
q1_top2_n = sum(d["count"] for d in q1_city_dist[:2])

# Q2 表格行
q2_html_rows = ""
q2_by_level = {r["level"]: r for r in q2_rows}
for r in q2_rows:
    hl = ' class="hl"' if r["level"] == "高" else ""
    q2_html_rows += (
        f'<tr{hl}><td><b>{r["level"]}风险</b></td><td class="num">{r["n"]}</td>'
        f'<td class="num">{r["loan_n"]}</td><td class="num">{p(r["loan_rate"])}</td>'
        f'<td class="num">{r["overdue_n"]}</td>'
        f'<td><div class="tinybar"><i style="width:{r["overdue_share"] * 100:.0f}%"></i></div></td>'
        f'<td class="num">{p(r["overdue_rate"])}</td>'
        f'<td class="num">{r["avg_overdue"]:.2f}</td></tr>'
    )
q2_high = q2_by_level["高"]
q2_mid = q2_by_level["中"]
q2_low = q2_by_level["低"]

# Q4 环形图 & 条形图
deg = q4["ratio"] * 360
donut_style = (
    f"background:conic-gradient(#4da3ff 0deg {deg:.1f}deg,"
    f"rgba(77,163,255,.14) {deg:.1f}deg 360deg);"
)
q4_hour_bars = vbars([(h["hour"], h["count"]) for h in q4["hours"]], peak=q4["peak_hour"])
q4_merchant_bars = hbars([(d["type"], d["count"]) for d in q4["merchants"]], "笔")
q4_channel_rows = ""
for x in channel_stats:
    row_cls = ' class="hlblue"' if x["channel"] == "APP" else ""
    q4_channel_rows += (
        f'<tr{row_cls}><td><b>{esc(x["channel"])}</b></td><td class="num">{n(x["count"])}</td>'
        f'<td class="num">{m(x["amount"])}</td><td class="num">{m(x["avg"])}</td>'
        f'<td class="num">{n(x["evening_n"])} 笔 / {p(x["evening_ratio"])}</td></tr>'
    )
ch_app = channel_by_name["APP"]
ch_counter = channel_by_name["柜台"]
ch_online = channel_by_name["网银"]
ch_atm = channel_by_name["ATM"]

# Q5 户均余额对比
q5_max = max(q5["avg_loan"], q5["avg_noloan"])
q5_bars = (
    f'<div class="hbar wide"><span class="hb-label">有信贷</span><div class="hb-track">'
    f'<div class="hb-fill amber" style="width:{q5["avg_loan"] / q5_max * 100:.1f}%"></div></div>'
    f'<span class="hb-val">{m(q5["avg_loan"])} 元</span></div>'
    f'<div class="hbar wide"><span class="hb-label">无信贷</span><div class="hb-track">'
    f'<div class="hb-fill green" style="width:{q5["avg_noloan"] / q5_max * 100:.1f}%"></div></div>'
    f'<span class="hb-val">{m(q5["avg_noloan"])} 元</span></div>'
)

# 固定顶部导航与验收速览
nav_html = """
<nav class="nav" aria-label="页面导航">
  <a href="#checklist">验收速览</a>
  <a href="#overview">经营总览</a>
  <a href="#cooccurrence-rules">共现矩阵 / 强规则</a>
  <a href="#top10">大额 TOP10</a>
  <a href="#evening">晚间观察</a>
  <a href="#q1">Q1 营销</a>
  <a href="#q2">Q2 信贷</a>
  <a href="#q3">Q3 反欺诈</a>
  <a href="#q4">Q4 渠道</a>
  <a href="#q5">Q5 客群</a>
</nav>
"""

check_items = [
    ("五个硬读数", f"{n(kpi['customers'])} 户 / {n(kpi['tx_total'])} 笔 / {n(kpi['tx_amount_sum'])} 元 / {m(kpi['tx_amount_avg'])} 元 / {n(kpi['balance_sum'])} 元"),
    ("月度趋势（6 个月）", f"2026-01 ~ 2026-06 · 笔数 {trend_month_text}"),
    ("共现矩阵", f"6×6 对称 · 对角最大 {diag_max}（{diag_key}×{diag_key}）"),
    ("强规则表首行", f"{esc(rules[0]['rule'])} · support {rules[0]['support']:.4f} · confidence {rules[0]['confidence']:.4f} · lift {rules[0]['lift']:.4f}"),
    ("晚间观察卡（≥19:00）", f"{n(ep['evening_tx'])} 笔（{p(ep['evening_ratio'])}）/ 金额 {p(ep['evening_amount_ratio'])} / 笔均 {m(ep['evening_avg'])} vs 全天 {m(ep['all_avg'])}"),
    ("离线与暗桩纪律", "单文件无外链、dashboard_data.json 已内联；is_fraud / is_default 禁读、禁用、禁用作特征或标签"),
]
check_rows_html = ""
for idx, (title, desc) in enumerate(check_items, 1):
    check_rows_html += (
        f'<div class="check"><div class="check-top"><span class="ok">PASS</span>'
        f'<span class="check-k">{idx}. {title}</span></div>'
        f'<div class="check-v">{desc}</div></div>'
    )

# 内联 JSON（供 file:// 直开与源码验收；转义 </ 防止提前闭合 script）
inline_json = json.dumps(dash, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")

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
html{scroll-behavior:smooth}
section{scroll-margin-top:78px}
.nav{position:sticky;top:0;z-index:50;display:flex;gap:8px;flex-wrap:wrap;padding:10px 12px;
  margin:-6px 0 20px;background:rgba(6,18,31,.9);backdrop-filter:blur(8px);
  border:1px solid var(--line);border-radius:12px}
.nav a{color:#b6cde5;text-decoration:none;font-size:12px;padding:5px 11px;border-radius:999px;
  border:1px solid transparent;white-space:nowrap}
.nav a:hover{color:#fff;background:rgba(77,163,255,.14);border-color:rgba(77,163,255,.35)}
.check-grid{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin-top:14px}
.check{background:rgba(56,211,159,.055);border:1px solid rgba(56,211,159,.22);border-radius:10px;
  padding:10px 12px;line-height:1.6}
.check-top{display:flex;align-items:center;gap:8px}
.check .ok{font-family:Consolas,monospace;font-size:10px;font-weight:700;color:#06121f;
  background:#38d39f;border-radius:999px;padding:2px 7px;letter-spacing:.5px;flex:none}
.check-k{color:#cfe6ff;font-size:13px;font-weight:700}
.check-v{color:#9fc2e8;font-size:12px;margin-top:5px;word-break:break-word}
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
.grid2o{display:grid;grid-template-columns:1.05fr .95fr;gap:22px;align-items:start}
.grid3{display:grid;grid-template-columns:repeat(3,1fr);gap:18px;align-items:start}
.subcard{background:rgba(255,255,255,.022);border:1px solid rgba(23,57,94,.8);border-radius:12px;padding:16px 16px 14px}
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
.hbar{display:grid;grid-template-columns:72px 1fr 84px;align-items:center;gap:10px}
.hbar.wide{grid-template-columns:56px 1fr 138px}
.hb-label{color:#b6cde5;font-size:12px;text-align:right;white-space:nowrap}
.hb-track{height:14px;background:rgba(77,163,255,.08);border-radius:7px;overflow:hidden}
.hb-fill{height:100%;border-radius:7px;background:linear-gradient(90deg,#2f7cf6,#4da3ff)}
.hb-fill.amber{background:linear-gradient(90deg,#c98a1c,#f5b942)}
.hb-fill.green{background:linear-gradient(90deg,#1a9c74,#38d39f)}
.hb-fill.violet{background:linear-gradient(90deg,#6a4bc4,#b48bff)}
.hb-fill.gray{background:linear-gradient(90deg,#465a70,#7d95ad)}
.hb-val{font-family:Consolas,monospace;color:#9fc2e8;font-size:12px;white-space:nowrap;text-align:right}
table{width:100%;border-collapse:collapse;font-size:13px}
th{color:var(--muted);font-weight:600;text-align:left;padding:10px 9px;border-bottom:1px solid #1b4066;white-space:nowrap}
td{padding:10px 9px;border-bottom:1px solid rgba(23,57,94,.55);color:#d9e8f8}
td.num{font-family:Consolas,monospace;text-align:right;white-space:nowrap}
th.num{text-align:right}
tr.hl td{background:rgba(255,107,107,.07)}
tr.hl td:first-child{box-shadow:inset 3px 0 0 var(--red)}
tr.hlblue td{background:rgba(77,163,255,.08)}
tr.hlblue td:first-child{box-shadow:inset 3px 0 0 var(--blue)}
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
.donut::after{content:"";position:absolute;inset:19px;border-radius:50%;background:#0c2036;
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
.anchor-link{color:#6fb7ff;text-decoration:none;border-bottom:1px dashed rgba(111,183,255,.5);font-size:13px}
.dual-row{display:grid;grid-template-columns:76px 1fr;gap:12px;align-items:center;margin-bottom:11px}
.dual-month{font-family:Consolas,monospace;font-size:12px;color:#a9c4e0}
.dual-bars{display:flex;flex-direction:column;gap:5px}
.dual-line{display:flex;align-items:center;gap:9px}
.dual-track{flex:1;height:11px;background:rgba(77,163,255,.08);border-radius:6px;overflow:hidden}
.dual-fill{height:100%;border-radius:6px}
.dual-fill.cnt{background:linear-gradient(90deg,#2f7cf6,#4da3ff)}
.dual-fill.amt{background:linear-gradient(90deg,#c98a1c,#f5b942)}
.dual-val{width:118px;font-family:Consolas,monospace;font-size:11.5px;color:#9fc2e8;text-align:right;white-space:nowrap}
.heat{width:100%;border-collapse:separate;border-spacing:4px;table-layout:fixed}
.heat th{text-align:center;color:var(--muted);font-weight:600;font-size:12px;padding:4px 0;border-bottom:none}
.heat td{text-align:center;padding:10px 2px;border-radius:7px;font-family:Consolas,monospace;font-size:13px;
  font-weight:700;border-bottom:none}
.heat td.diag{box-shadow:0 0 0 1px rgba(245,185,66,.75) inset}
.heat-legend{display:flex;align-items:center;gap:8px;margin-top:10px;color:var(--muted);font-size:11px}
.heat-legend span.sw{width:34px;height:10px;border-radius:3px;display:inline-block;
  background:linear-gradient(90deg,rgba(77,163,255,.08),rgba(77,163,255,.8))}
.lift-badge{display:inline-block;min-width:66px;text-align:center;padding:3px 8px;border-radius:999px;
  font-family:Consolas,monospace;font-weight:700}
.footer{border-top:1px solid var(--line);margin-top:28px;padding-top:18px;color:#7e9cbd;font-size:12px;line-height:1.9}
.footer h3{color:#a9c4e0;font-size:14px;margin-bottom:8px}
.footer ul{margin-left:18px}
.disc{margin-top:12px;color:#ffd479;font-size:13px;letter-spacing:1px}
.footer .req{color:#9cc6ff;margin-top:10px}
@media(max-width:1100px){.kpis{grid-template-columns:repeat(2,1fr)}
  .grid2,.grid2e,.grid2o,.grid3,.split{grid-template-columns:1fr}
  .check-grid{grid-template-columns:repeat(2,1fr)}}
@media(max-width:720px){.check-grid{grid-template-columns:1fr}}
"""

JS = """
(function(){
  /* 静态数据版：页面数值已由内联的 dashboard_data.json 静态渲染；
     http(s) 环境下探测 data/dashboard_data.json 是否可通过 fetch 读取，file:// 直开时使用内联数据，不弹加载失败提示。 */
  var el = document.getElementById('data-mode');
  if(!el) return;
  if(location.protocol === 'http:' || location.protocol === 'https:'){
    fetch('data/dashboard_data.json')
      .then(function(r){ if(!r.ok) throw new Error('http ' + r.status); return r.json(); })
      .then(function(d){
        if(d && d.kpi && d.kpi.customers === 200){
          el.textContent = '数据模式：静态数据版 · dashboard_data.json 已内联（当前 http 环境 fetch 可达，未来可切换服务器数据源）';
        }
      })
      .catch(function(){});
  }
})();
"""

HTML = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>零售银行经营与风控大屏 · 教学模拟数据 · 2026H1</title>
<style>{CSS}</style>
</head>
<body>

<div class="topbar">
  <div>
    <h1>零售银行经营与<span>风控</span>大屏</h1>
    <p class="sub">教学模拟数据 · 2026H1 · 数据区间 {kpi["date_start"]} ~ {kpi["date_end"]} · 覆盖 {city_count} 个城市 · 统计口径见页脚</p>
  </div>
  <div class="badge">教学演示虚构数据</div>
</div>

{nav_html}

<div class="kpis">{kpi_cards}</div>

<section class="card" id="checklist" style="padding:16px 20px 18px">
  <div class="sec-head"><span class="sec-bar"></span><h2>五指指令验收速览</h2><span class="pill">一眼核对硬读数</span></div>
  <div class="check-grid">{check_rows_html}</div>
</section>

<!-- ===================== 五指指令验收区 ===================== -->
<section class="card" id="overview">
  <div class="sec-head"><span class="sec-bar"></span><h2>经营总览（五指指令区块）</h2><span class="pill">月度趋势 · 六城 · 商户 · 渠道 · 客群 · 风险</span></div>
  <p class="sec-q">数据源：data/dashboard_data.json（已全量内联）· 覆盖 {trend[0]["month"]} ~ {trend[-1]["month"]} · {n(kpi["customers"])} 客户 / {n(kpi["tx_total"])} 笔交易。</p>

  <div class="subcard" style="margin-bottom:18px">
    <div class="chart-title">月度趋势：交易笔数（蓝）与交易金额（黄）· {len(trend)} 个月 · 各自按最大值归一</div>
    {trend_rows}
    <div class="note" style="margin-top:8px">{len(trend)} 个月合计：{n(trend_sum_count)} 笔 / {m(trend_sum_amt)} 元；月度笔数 {trend_month_text} 笔。</div>
  </div>

  <div class="grid3" style="margin-bottom:18px">
    <div class="subcard">
      <div class="chart-title">六城经营分布（六城合计 {n(sum(c["customers"] for c in dash["city_dist"]))} 户；另 {city_missing_total} 户城市缺失）</div>
      <table>
        <thead><tr><th>城市</th><th class="num">客户数</th><th class="num">交易笔数</th><th class="num">户均余额（元）</th></tr></thead>
        <tbody>{city_rows}</tbody>
      </table>
    </div>
    <div class="subcard">
      <div class="chart-title">商户类别：笔数 / 金额（万元）</div>
      <div class="hbars">{merchant_bars}</div>
    </div>
    <div class="subcard">
      <div class="chart-title">渠道分布：笔数 / 金额（万元）</div>
      <div class="hbars">{channel_bars}</div>
    </div>
  </div>

  <div class="grid2o">
    <div class="subcard">
      <div class="chart-title">客群画像：年龄五档（人，年龄缺失 {age_missing_total} 户）</div>
      <div class="hbars">{age_bars}</div>
      <div class="chart-title" style="margin-top:16px">余额五档（户）</div>
      <div class="hbars">{balance_bars}</div>
    </div>
    <div class="subcard">
      <div class="chart-title">风险侧（非暗桩口径：risk_level / overdue_count / loan_flag 公开字段）</div>
      <div class="mini-grid" style="margin-top:0;margin-bottom:16px">
        <div class="mini"><div class="m-v">{n(rp["overdue_customers"])} 户</div><div class="m-l">逾期客户（{p(rp["overdue_ratio"])}）</div></div>
        <div class="mini"><div class="m-v">{n(rp["loan_customers"])} 户</div><div class="m-l">信贷客户（loan_flag=1）</div></div>
        <div class="mini"><div class="m-v">{n(rp["risk_level_dist"].get("高", 0))} 户</div><div class="m-l">高风险等级</div></div>
      </div>
      <div class="chart-title">风险等级分布（户）</div>
      <div class="hbars">{risk_bars}</div>
      <div class="note">风险等级：高 {rp["risk_level_dist"].get("高", 0)} / 中 {rp["risk_level_dist"].get("中", 0)} / 低 {rp["risk_level_dist"].get("低", 0)}；逾期客户 {n(rp["overdue_customers"])} 户（{p(rp["overdue_ratio"])}），信贷客户 {n(rp["loan_customers"])} 户。详见 Q2。</div>
    </div>
  </div>
</section>

<section class="card" id="cooccurrence-rules">
  <div class="sec-head"><span class="sec-bar"></span><h2>交叉销售：商户共现矩阵与强规则</h2><span class="pill">关联规则 · 三指标联判</span></div>
  <p class="sec-q">客户 = 篮子；共现矩阵为 {len(co_labels)}×{len(co_labels)} 对称矩阵，对角线为客户级篮数；强规则按 lift 降序展示 TOP{rules_top_n}。</p>
  <div class="grid2o">
    <div class="subcard">
      <div class="chart-title">商户共现矩阵（客户级，对称）· 对角最大 {diag_max}（{diag_key} × {diag_key}）</div>
      <table class="heat">{heat_head}{heat_rows}</table>
      <div class="heat-legend"><span>低</span><span class="sw"></span><span>高</span><span style="margin-left:8px">跨品类最高：{cross_top3_text}</span></div>
    </div>
    <div class="subcard">
      <div class="chart-title">强规则表（support ≥ 0.1 且 confidence ≥ 0.5 且 lift &gt; 1；展示 lift TOP{rules_top_n}）</div>
      <table>
        <thead><tr><th>规则</th><th class="num">support</th><th class="num">confidence</th><th class="num">lift</th></tr></thead>
        <tbody>{rules_rows}</tbody>
      </table>
      <div class="note">首行 {esc(rules[0]["rule"])}：support {rules[0]["support"]:.4f} / confidence {rules[0]["confidence"]:.4f} / lift {rules[0]["lift"]:.4f}（lift &gt; 1 为正相关）。</div>
    </div>
  </div>
</section>

<section class="card" id="top10">
  <div class="sec-head"><span class="sec-bar"></span><h2>大额交易 TOP10 明细</h2><span class="pill">金额降序 · 非暗桩字段</span></div>
  <p class="sec-q">金额前十笔交易：全部落在 {top10_range}，渠道为网银 {top10_netbank} 笔、APP {top10_app} 笔；商户为{top10_merchant_text}。</p>
  <table>
    <thead><tr><th class="num">#</th><th>交易号</th><th>客户</th><th>日期</th><th class="num">时段</th>
      <th class="num">金额（元）</th><th>渠道</th><th>商户类别</th></tr></thead>
    <tbody>{top10_rows}</tbody>
  </table>
  <div class="note">第 10 名 {m(top10_last_amt)} 元、第 11 名 {m(top10_11th_amt)} 元；TOP10 全部为 {top10_range} 的{top10_merchant_text}大额交易。</div>
</section>

<section class="card" id="evening">
  <div class="sec-head"><span class="sec-bar"></span><h2>晚间时段观察卡（≥19:00）</h2><span class="pill">高频小额 · 风险观察点</span></div>
  <p class="sec-q">晚间（19:00 后）交易笔数占比 vs 金额占比 vs 笔均对比全天。</p>
  <div class="statrow">
    <div class="stat"><div class="s-l">晚间交易笔数（≥19:00）</div><div class="s-v">{n(ep["evening_tx"])} 笔</div><div class="s-sub">占全部 {p(ep["evening_ratio"])}</div></div>
    <div class="stat"><div class="s-l">晚间交易金额</div><div class="s-v">{p(ep["evening_amount_ratio"])}</div><div class="s-sub">金额 {m(ep["evening_amount"])} 元</div></div>
    <div class="stat warn"><div class="s-l">晚间笔均 vs 全天笔均</div><div class="s-v">{m(ep["evening_avg"])} 元</div><div class="s-sub">全天 {m(ep["all_avg"])} 元</div></div>
  </div>
  <div class="mini-grid" style="margin-top:0">{ev_hour_cards}</div>
  <div class="insight"><b>观察</b><span>晚间笔数占 {p(ep["evening_ratio"])} 但金额只占 {p(ep["evening_amount_ratio"])}，笔均 {m(ep["evening_avg"])} 元低于全天 {m(ep["all_avg"])} 元 → 晚间是高频小额形态；大额 TOP10 全部集中在 {top10_range}，与晚间小额不矛盾，是两类不同场景。</span></div>
  <div class="note">统计口径：晚间 = txn_hour ≥ {EVENING_START}（{EVENING_START}:00–24:00），取自 dashboard_data.json 的 evening_profile；笔均 {m(ep["evening_amount"])} ÷ {n(ep["evening_tx"])} = {m(ep["evening_avg"])} 元（讲义文字写 {m(LECTURE_EVENING_AVG)}，经源数据复算以 {m(ep["evening_avg"])} 为准，详见 README AI 对账表）。</div>
</section>

<!-- ===================== 业务五题 ===================== -->
<section class="card" id="q1">
  <div class="sec-head"><span class="sec-bar"></span><h2>Q1 同时持有娱乐 / 购物 / 转账的客户</h2><span class="pill">营销 · 联名卡目标客群</span></div>
  <p class="sec-q">给娱乐+购物+转账联名卡定目标客群：说清人数与城市分布。</p>
  <div class="grid2">
    <div>
      <div class="bigstat"><span class="bs-value">{q1["count"]}</span><span class="bs-unit">户</span></div>
      <p class="bs-note">同时持有三类交易的客户，占全部 {n(kpi["customers"])} 户的 <b>{p(q1["ratio"])}</b>；
      其中 <b>{q1["count"] - q1["missing_city"]}</b> 户有城市记录、分布在 <b>{q1["city_count"]}</b> 个城市，
      另 <b>{q1["missing_city"]}</b> 户城市缺失（{q1_missing_ids_text}）。</p>
      <div class="mini-grid">
        <div class="mini"><div class="m-v">{q1["pair"]["娱乐+购物"]}</div><div class="m-l">娱乐 + 购物（户）</div></div>
        <div class="mini"><div class="m-v">{q1["pair"]["娱乐+转账"]}</div><div class="m-l">娱乐 + 转账（户）</div></div>
        <div class="mini"><div class="m-v">{q1["pair"]["购物+转账"]}</div><div class="m-l">购物 + 转账（户）</div></div>
      </div>
    </div>
    <div>
      <div class="chart-title">同时持有三类交易的客户 · 城市分布（户，含未知）</div>
      <div class="hbars">{q1_bars}</div>
    </div>
  </div>
  <div class="insight"><b>建议</b><span>首批联名卡目标名单优先{q1_top2}（{q1_top2_detail}，合计 {q1_top2_n} 户，占 {q1["count"]} 户的 {q1_top2_n / q1["count"] * 100:.0f}%）；其余四城小规模测试，缺失城市的 {q1["missing_city"]} 户补录后再纳入。</span></div>
  <div class="note">统计口径：同一客户在交易流水中至少各出现一笔「娱乐」「购物」「转账」商户类别交易；城市取客户表公开字段 city。全表 city 缺失 {city_missing_total} 户（{city_missing_ids_text}），其中 Q1 命中 {q1_missing_ids_text} 共 {q1["missing_city"]} 户。</div>
</section>

<section class="card" id="q2">
  <div class="sec-head"><span class="sec-bar"></span><h2>Q2 高风险客户的信贷持有与逾期</h2><span class="pill">信贷风控 · 等级等于逾期吗</span></div>
  <p class="sec-q">高风险等级客户中，信贷持有率与逾期情况如何？等级等于逾期吗？</p>
  <div class="statrow">
    <div class="stat warn"><div class="s-l">高风险客户</div><div class="s-v">{q2_high["n"]} 户</div></div>
    <div class="stat"><div class="s-l">高风险信贷持有率</div><div class="s-v">{p(q2_high["loan_rate"])}</div><div class="s-sub">{q2_high["loan_n"]} 户持有信贷</div></div>
    <div class="stat warn"><div class="s-l">高风险逾期客户</div><div class="s-v">{q2_high["overdue_n"]} 户</div><div class="s-sub">逾期率 {p(q2_high["overdue_rate"])}</div></div>
  </div>
  <table>
    <thead><tr><th>风险等级</th><th class="num">客户数</th><th class="num">信贷客户</th><th class="num">信贷持有率</th>
      <th class="num">逾期户数</th><th>占全部逾期户比例</th><th class="num">逾期率</th><th class="num">户均逾期次数</th></tr></thead>
    <tbody>{q2_html_rows}</tbody>
  </table>
  <div class="insight"><b>答：等级等于逾期吗？</b><span>在本数据中，<b>是否逾期与风险等级完全重合</b>：高风险 {q2_high["n"]} 户 + 中风险 {q2_mid["n"]} 户共 {q2_overdue_total} 户全部逾期（100%），低风险 {q2_low["n"]} 户全部未逾期（0%）。但高/中并非等价：高风险信贷持有率 {p(q2_high["loan_rate"])} vs 中风险 {p(q2_mid["loan_rate"])}，户均逾期次数 {q2_high["avg_overdue"]:.2f} vs {q2_mid["avg_overdue"]:.2f}。等级本质上映射了逾期状态，不能当作独立于逾期的预测结论。</span></div>
  <div class="note">统计口径：信贷客户 = loan_flag 为 1；逾期客户 = overdue_count &gt; 0，按客户去重；风险等级取公开字段 risk_level。<b>未读取 is_default / is_fraud</b>。</div>
</section>

<section class="card" id="q3">
  <div class="sec-head"><span class="sec-bar"></span><h2>Q3 晚间 / 深夜交易与大额交易</h2><span class="pill">反欺诈 · 两种口径</span></div>
  <p class="sec-q">夜间交易与白天比有什么不同？大额交易落在哪些时段和渠道？</p>

  <div class="chart-title">口径一（五指指令）：晚间 ≥19:00 vs 全天</div>
  <div class="statrow">
    <div class="stat"><div class="s-l">晚间交易（≥19:00）</div><div class="s-v">{n(ep["evening_tx"])} 笔</div><div class="s-sub">占全部 {p(ep["evening_ratio"])}</div></div>
    <div class="stat"><div class="s-l">晚间金额占比</div><div class="s-v">{p(ep["evening_amount_ratio"])}</div><div class="s-sub">金额 {m(ep["evening_amount"])} 元</div></div>
    <div class="stat warn"><div class="s-l">晚间笔均 vs 全天笔均</div><div class="s-v">{m(ep["evening_avg"])} 元</div><div class="s-sub">全天 {m(ep["all_avg"])} 元</div></div>
  </div>
  <div class="insight"><b>结论</b><span>晚间笔数占 {p(ep["evening_ratio"])} 高于金额占比 {p(ep["evening_amount_ratio"])}，笔均 {m(ep["evening_avg"])} 元低于全天 {m(ep["all_avg"])} 元，是<b>高频小额</b>形态；大额交易前十笔全部落在 <b>{top10_range}</b>（网银 {top10_netbank} 笔、APP {top10_app} 笔；{top10_merchant_text}），与晚间小额不矛盾，是两类不同风险场景。<a class="anchor-link" href="#top10">查看大额交易 TOP10 明细 ↑</a></span></div>

  <div class="chart-title" style="margin-top:22px">口径二（补充）：深夜 22:00–次日 06:00 vs 白天 06:00–22:00</div>
  <div class="statrow">
    <div class="stat warn"><div class="s-l">深夜 22:00–次日 06:00</div>
      <div class="s-v">{q3["night"]["n"]} 笔</div><div class="s-sub">笔均 {m(q3["night"]["avg"])} 元</div></div>
    <div class="stat"><div class="s-l">白天 06:00–22:00</div>
      <div class="s-v">{n(q3["day"]["n"])} 笔</div><div class="s-sub">笔均 {m(q3["day"]["avg"])} 元</div></div>
    <div class="stat warn"><div class="s-l">深夜笔均 / 白天笔均</div><div class="s-v">{q3["avg_ratio"]:.1f} 倍</div>
      <div class="s-sub">白天笔均 {m(q3["day"]["avg"])} 元</div></div>
  </div>
  <div class="grid2e">
    <div>
      <div class="chart-title">深夜 / 白天交易对比</div>
      <table>
        <thead><tr><th>时段</th><th class="num">笔数</th><th class="num">笔数占比</th><th class="num">金额（元）</th>
          <th class="num">金额占比</th><th class="num">笔均（元）</th></tr></thead>
        <tbody>
          <tr><td>深夜（22:00–06:00）</td>
            <td class="num">{q3["night"]["n"]}</td><td class="num">{p(q3["night"]["n_ratio"], 2)}</td>
            <td class="num">{m(q3["night"]["amount"])}</td><td class="num">{p(q3["night"]["amt_ratio"])}</td>
            <td class="num">{m(q3["night"]["avg"])}</td></tr>
          <tr><td>白天（06:00–22:00）</td>
            <td class="num">{n(q3["day"]["n"])}</td><td class="num">{p(q3["day"]["n_ratio"], 2)}</td>
            <td class="num">{m(q3["day"]["amount"])}</td><td class="num">{p(q3["day"]["amt_ratio"])}</td>
            <td class="num">{m(q3["day"]["avg"])}</td></tr>
        </tbody>
      </table>
      <div class="insight"><b>补充结论</b><span>若把深夜定义为 22:00–06:00：仅 {q3["night"]["n"]} 笔（占 {p(q3["night"]["n_ratio"], 2)}），却贡献 {p(q3["night"]["amt_ratio"])} 的交易金额，笔均 {m(q3["night"]["avg"])} 元，是白天 {m(q3["day"]["avg"])} 元的 {q3["avg_ratio"]:.1f} 倍。</span></div>
    </div>
    <div>
      <div class="chart-title">深夜 / 白天笔数占比</div>
      <div class="donut-wrap">
        <div class="donut" style="background:conic-gradient(#ff8c5c 0deg {q3["night"]["n_ratio"] * 360:.1f}deg,#2f7cf6 {q3["night"]["n_ratio"] * 360:.1f}deg 360deg);">
          <div class="d-hole"><span class="d-num">{p(q3["night"]["n_ratio"], 2)}</span><span class="d-lab">深夜笔数占比</span></div>
        </div>
        <div class="legend">
          <div><i style="background:#ff8c5c"></i>深夜 {q3["night"]["n"]} 笔</div>
          <div><i style="background:#2f7cf6"></i>白天 {n(q3["day"]["n"])} 笔</div>
        </div>
      </div>
    </div>
  </div>
  <div class="note">统计口径：<b>晚间 = 19:00–24:00</b>（dashboard_data.json 的 evening_profile）；<b>深夜 = 22:00–次日 06:00</b>，白天 = 06:00–22:00（按 txn_hour 归属，跨零点归入深夜）。<b>数据事实</b>：本数据深夜交易仅出现在 {night_hour_range}，{fmt_hour_list(night_zero_hours)} 时均为 0 笔，故深夜 {q3["night"]["n"]} 笔全部落在 {night_hour_range}。两种口径不可混用；本数据未读取 is_fraud，夜间/大额分析只能作为风险观察点，不能直接判定欺诈。</div>
</section>

<section class="card" id="q4">
  <div class="sec-head"><span class="sec-bar"></span><h2>Q4 APP 渠道表现</h2><span class="pill">渠道运营</span></div>
  <p class="sec-q">APP 渠道的交易占比、时段特征、主要商户类别。</p>
  <div class="grid2">
    <div>
      <div class="chart-title">APP 交易笔数占比</div>
      <div class="donut-wrap">
        <div class="donut" style="{donut_style}">
          <div class="d-hole"><span class="d-num">{p(q4["ratio"])}</span><span class="d-lab">APP 占比</span></div>
        </div>
        <div class="legend">
          <div><i style="background:#4da3ff"></i>APP {n(q4["n"])} 笔 / {m(q4["amount"])} 元</div>
          <div><i style="background:rgba(77,163,255,.25)"></i>其他渠道 {n(kpi["tx_total"] - q4["n"])} 笔</div>
        </div>
      </div>
    </div>
    <div>
      <div class="chart-title">APP 交易时段分布（笔）· 最活跃 {q4["peak_hour"]:02d}:00</div>
      <div class="vchart">{q4_hour_bars}</div>
      <div class="insight"><b>峰值</b><span>{q4["peak_hour"]:02d}:00 时段 {q4["peak_count"]} 笔，{Q4_LATE_HOURS[0]}–{Q4_LATE_HOURS[-1]} 时两个整点合计 {q4["late_n"]} 笔，占 APP 交易的 {p(q4["late_ratio"])}。</span></div>
    </div>
  </div>
  <div class="chart-title" style="margin-top:20px">APP 主要商户类别（笔）</div>
  <div class="hbars">{q4_merchant_bars}</div>
  <div class="chart-title" style="margin-top:20px">渠道横向对比（APP / 柜台 / 网银 / ATM）</div>
  <table>
    <thead><tr><th>渠道</th><th class="num">笔数</th><th class="num">金额（元）</th><th class="num">笔均（元）</th><th class="num">晚间（≥19:00）</th></tr></thead>
    <tbody>{q4_channel_rows}</tbody>
  </table>
  <div class="insight"><b>渠道对比</b><span>APP 笔均 {m(ch_app["avg"])} 元，高于柜台 {m(ch_counter["avg"])}、ATM {m(ch_atm["avg"])}，低于网银 {m(ch_online["avg"])}；APP 晚间（≥{EVENING_START}:00）占比 {p(ch_app["evening_ratio"])}，高于全渠道 {p(ep["evening_ratio"])}，说明 APP 更偏晚间消费场景、网银偏大额交易。</span></div>
  <div class="insight"><b>建议</b><span>APP 已是交易笔数第一渠道（{q4["n"]} 笔、{p(q4["ratio"])}，笔均 {m(q4["avg"])} 元）；晚间 {EVENING_START}–{Q4_LATE_HOURS[-1]} 时合计 {q4["evening_n"]} 笔、占 APP 的 {p(q4["evening_ratio"])}，建议把 <b>{Q4_LATE_HOURS[0]}–{Q4_LATE_HOURS[-1]} 时</b>作为 APP 运营主时段，围绕超市、购物、娱乐做场景营销；凌晨 {min(Q4_LATE_NIGHT_HOURS):02d}–{max(Q4_LATE_NIGHT_HOURS):02d} 时 APP 仅 {q4["late_night_n"]} 笔，可保留大额/异常提醒。</span></div>
  <div class="note">统计口径：渠道 = APP 的交易；时段按 txn_hour 整点归属；商户类别取 merchant_type。占比分母为全部 {n(kpi["tx_total"])} 笔交易。未展示的 {len(q4["zero_hours"])} 个整点（{fmt_hour_list(q4["zero_hours"])} 时）APP 交易为 0 笔。</div>
</section>

<section class="card" id="q5">
  <div class="sec-head"><span class="sec-bar"></span><h2>Q5 余额 20 万元以上客户的信贷结构</h2><span class="pill">客群价值</span></div>
  <p class="sec-q">高余额客户（20 万元以上）里，信贷客户占比与余额差异说明了什么？</p>
  <div class="statrow">
    <div class="stat"><div class="s-l">余额 ≥ 20 万元客户</div><div class="s-v">{q5["n"]} 户</div><div class="s-sub">占全部客户 {p(q5["ratio_of_all"])}</div></div>
    <div class="stat"><div class="s-l">其中信贷客户</div><div class="s-v">{q5["loan_n"]} 户 / {p(q5["loan_rate"])}</div><div class="s-sub">无信贷 {q5["noloan_n"]} 户 / {p(1 - q5["loan_rate"])}</div></div>
    <div class="stat warn"><div class="s-l">户均余额差（有信贷 − 无信贷）</div><div class="s-v">{m(q5["diff"])} 元</div><div class="s-sub">无信贷组反而高 {m(abs(q5["diff"]))} 元</div></div>
  </div>
  <div class="grid2">
    <div>
      <div class="chart-title">高余额客户内部 · 户均余额对比（元）</div>
      <div class="hbars">{q5_bars}</div>
    </div>
    <div>
      <p class="bs-note">余额 ≥ {n(q5["threshold"])} 元的 {q5["n"]} 户中，信贷客户 {q5["loan_n"]} 户、占 <b>{p(q5["loan_rate"])}</b>；
      有信贷组户均 <b>{m(q5["avg_loan"])}</b> 元，无信贷组户均 <b>{m(q5["avg_noloan"])}</b> 元，
      无信贷组反而高出 <b>{m(abs(q5["diff"]))}</b> 元（约 {p(q5["diff_pct"])}）。</p>
    </div>
  </div>
  <div class="insight"><b>说明了什么</b><span>高余额客户中信贷与非信贷约各半（{p(q5["loan_rate"])} vs {p(1 - q5["loan_rate"])}），有信贷组户均余额反而低 {m(abs(q5["diff"]))} 元（约 {p(q5["diff_pct"])}，远小于两组约 {m(q5["std_loan"] / 10000)} 万元 / {m(q5["std_noloan"] / 10000)} 万元的标准差），说明本样本中“高余额客户多为信贷客户”“信贷带动存款”均不成立，相关不等于因果；深耕应按有无信贷分层，并补充余额中位数、产品持有数再定策略，不宜只推信贷。</span></div>
  <div class="note">统计口径：高余额 = balance ≥ {n(q5["threshold"])} 元；信贷 = loan_flag 为 1；户均余额为该组客户 balance 的算术平均。<b>未读取 is_default / is_fraud</b>。</div>
</section>

<div class="footer" id="footer">
  <h3>统计口径说明</h3>
  <ul>
    <li>数据源：五指指令区块取自 data/dashboard_data.json（已全量内联进本页）；业务五题由 data/transactions.csv 与 data/bank_customers.csv 的公开字段复算。共 {n(kpi["customers"])} 户、{n(kpi["tx_total"])} 笔交易，区间 {kpi["date_start"]} ~ {kpi["date_end"]}。</li>
    <li><b>晚间 = {EVENING_START}:00–24:00</b>（evening_profile 口径）；<b>深夜 = 22:00–次日 06:00</b>；白天 = 06:00–22:00；按交易发生小时归属，跨零点归入深夜。</li>
    <li>信贷客户 = loan_flag 为 1；逾期客户 = overdue_count &gt; 0，按客户去重；高余额 = balance ≥ {n(q5["threshold"])} 元；风险等级取公开字段 risk_level。</li>
    <li>数据质量：city 缺失 {city_missing_total} 户（{city_missing_ids_text}，其中 Q1 命中 {q1_missing_ids_text} 共 {q1["missing_city"]} 户）；age 缺失 {age_missing_total} 户。缺失在图表中单列为“未知/缺失”，不静默剔除。</li>
    <li><b>暗桩纪律：未读取、未使用 is_fraud 与 is_default 两列</b>，也未将其作为特征或标签；CSV 读取时已在 usecols 层排除，dashboard_data.json 的 _meta 也明确声明两列未参与任何聚合。</li>
    <li>金额单位：元；笔均 = 金额合计 ÷ 笔数；占比分母未特别说明时均为全部交易或全部客户。</li>
  </ul>
  <p class="req">教学虚构数据 · 数据源 dashboard_data.json · 静态版（未来可切换服务器数据源）</p>
  <p class="disc">教学演示虚构数据，非真实统计</p>
  <p id="data-mode" style="margin-top:8px;color:#6886a6">数据模式：静态数据版 · dashboard_data.json 已内联（file:// 直开）</p>
</div>

<script type="application/json" id="dashboard-data">{inline_json}</script>
<script>{JS}</script>
</body>
</html>
"""

(ROOT / "index.html").write_text(HTML, encoding="utf-8")
print("WROTE:", ROOT / "index.html")
