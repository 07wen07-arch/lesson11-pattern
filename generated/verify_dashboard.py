# -*- coding: utf-8 -*-
"""生成后验收脚本：读取 index.html，逐项校验五指指令交付要求。

用法：python generated/verify_dashboard.py
失败时打印缺失项并以非零退出码结束。
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HTML_PATH = ROOT / "index.html"
JSON_PATH = ROOT / "data" / "dashboard_data.json"

REQUIRED_SECTIONS = [
    "checklist",
    "overview",
    "cooccurrence-rules",
    "top10",
    "evening",
    "q1",
    "q2",
    "q3",
    "q4",
    "q5",
]

REQUIRED_STRINGS = {
    "标题": "<title>零售银行经营与风控大屏 · 教学模拟数据 · 2026H1</title>",
    "主标题": "<h1>零售银行经营与<span>风控</span>大屏</h1>",
    "副标题": "教学模拟数据 · 2026H1",
    "页脚指令文案": "教学虚构数据 · 数据源 dashboard_data.json · 静态版（未来可切换服务器数据源）",
    "虚构数据声明": "教学演示虚构数据，非真实统计",
    "验收速览": "五指指令验收速览",
    "导航": 'class="nav"',
    "KPI-客户数": 'data-kpi="customers">200<span',
    "KPI-交易笔数": 'data-kpi="tx_total">1,060<span',
    "KPI-交易总额": 'data-kpi="tx_amount_sum">1,925,902<span',
    "KPI-笔均": 'data-kpi="tx_amount_avg">1,816.89<span',
    "KPI-余额池": 'data-kpi="balance_sum">49,969,298<span',
    "月度趋势": "月度趋势：交易笔数（蓝）与交易金额（黄）",
    "月度笔数序列": "181 / 165 / 188 / 172 / 178 / 176",
    "共现矩阵": "商户共现矩阵",
    "共现对角最大值": "153",
    "强规则首行规则": "{娱乐,转账}→{购物}",
    "强规则首行 lift": "1.3196",
    "强规则首行 support": "0.1005",
    "强规则首行 confidence": "0.6897",
    "大额 TOP10 区间": "01:00–04:00",
    "大额 TOP10 首笔": "43,690.22",
    "大额 TOP10 第10笔": "22,528.52",
    "晚间观察卡": "晚间时段观察卡（≥19:00）",
    "晚间笔数": "282 笔",
    "晚间笔数占比": "26.6%",
    "晚间金额占比": "19.9%",
    "晚间笔均": "1,355.34",
    "全天笔均": "1,816.89",
    "Q1 缺失城市": "C0034",
    "Q2 等级等于逾期": "答：等级等于逾期吗？",
    "Q2 信贷持有率": "73.3%",
    "Q2 户均逾期次数": "2.50",
    "Q3 深夜说明": "00、05、22–23 时均为 0 笔",
    "Q4 渠道横向对比": "渠道横向对比（APP / 柜台 / 网银 / ATM）",
    "Q4 柜台笔均": "1,476.10",
    "Q4 网银笔均": "2,450.03",
    "Q4 APP 晚间占比": "37.4%",
    "Q5 户均差": "-5,285.29",
    "Q5 信贷占比": "50.4%",
    "暗桩声明": "未读取、未使用 is_fraud 与 is_default 两列",
}


def main():
    errors = []
    html = HTML_PATH.read_text(encoding="utf-8")
    raw_json = json.loads(JSON_PATH.read_text(encoding="utf-8"))

    # 1. 区块 id 与导航锚点
    for sid in REQUIRED_SECTIONS:
        if f'id="{sid}"' not in html:
            errors.append(f"缺少区块 id={sid}")
    hrefs = re.findall(r'href="#([^"]+)"', html)
    ids = set(re.findall(r'id="([^"]+)"', html))
    for href in hrefs:
        if href not in ids:
            errors.append(f"导航锚点无对应目标: #{href}")
    if len([s for s in REQUIRED_SECTIONS if f'id="{s}"' in html]) != len(REQUIRED_SECTIONS):
        errors.append("区块数量不完整")

    # 2. 关键文本与硬读数
    for name, text in REQUIRED_STRINGS.items():
        if text not in html:
            errors.append(f"缺少关键内容[{name}]: {text}")

    # 3. 热力图 6×6 = 36 个单元格，且有对角高亮
    heat_cells = len(re.findall(r'class="heat-cell', html))
    if heat_cells != 36:
        errors.append(f"共现热力图单元格应为 36 个，实际 {heat_cells}")
    if 'class="heat-cell diag"' not in html:
        errors.append("共现热力图缺少对角线单元格样式")

    # 4. 内联 JSON 完整且与源文件一致
    m = re.search(r'<script type="application/json" id="dashboard-data">(.*?)</script>', html, re.S)
    if not m:
        errors.append("缺少内联 dashboard-data JSON")
    else:
        try:
            embedded = json.loads(m.group(1))
            if embedded != raw_json:
                errors.append("内联 JSON 与 data/dashboard_data.json 不一致")
            if max(embedded["cooccur_matrix"][k][k] for k in embedded["cooccur_matrix"]) != 153:
                errors.append("内联 JSON 共现对角最大值不是 153")
            if embedded["strong_rules_top"][0]["rule"] != "{娱乐,转账}→{购物}":
                errors.append("内联 JSON 强规则首行不符")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"内联 JSON 解析失败: {exc}")

    # 5. 离线单文件约束：无外链资源、无外部脚本/样式
    if re.search(r'https?://', html):
        errors.append("页面包含 http(s) 外链")
    if re.search(r'<script[^>]+src=', html):
        errors.append("页面包含外部 script src")
    if re.search(r'<link\b', html):
        errors.append("页面包含 link 外部资源")
    if 'fetch(' in html and "'data/dashboard_data.json'" not in html:
        errors.append("fetch 未指向 data/dashboard_data.json")

    # 6. 禁读列不得出现在内联数据顶层（暗桩纪律）
    for col in ("is_fraud", "is_default"):
        if col in raw_json:
            errors.append(f"dashboard_data.json 顶层含禁读列 {col}")

    if errors:
        print("FAILED:")
        for e in errors:
            print(" -", e)
        return 1
    print(f"PASS: {len(REQUIRED_SECTIONS)} sections, {len(REQUIRED_STRINGS)} key checks, "
          f"{heat_cells} heat cells, {len(hrefs)} anchors")
    print("PASS: embedded dashboard_data.json matches source; no external resources")
    return 0


if __name__ == "__main__":
    sys.exit(main())
