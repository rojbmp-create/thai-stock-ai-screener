"""Create a clearly-labelled V5 case-study report from the supplied historical CSV snapshot.
This does not fetch market data or pretend missing OHLCV fields are available.
"""
from __future__ import annotations
import math
from pathlib import Path
import pandas as pd
from decision_engine import evaluate_decision
from notifier import generate_html_report

ROOT = Path(__file__).resolve().parent
source = ROOT / "output" / "top10_today.csv"
df = pd.read_csv(source)
selected = df[df["symbol"].isin(["RBF.BK", "JTS.BK"])].copy()
records = []
for _, row in selected.iterrows():
    def value(key):
        x = row.get(key)
        try:
            x = float(x)
            return x if math.isfinite(x) else None
        except (TypeError, ValueError):
            return None
    headlines = [x.strip() for x in str(row.get("news_headlines", "")).split(" | ") if x.strip() and x.strip() != "nan"]
    stock = {
        "symbol": row["symbol"], "close": value("close"), "current_price": value("close"),
        "entry_price": value("entry_price"), "stop_loss": value("stop_loss"), "take_profit": value("take_profit"),
        "atr14_thb": value("atr14_thb"), "cmf20": value("cmf20"),
        "float_absorption_pct": value("float_absorption_pct"), "float_source": row.get("float_source", "Unavailable"),
        "up_down_vol_ratio_15d": value("up_down_vol_ratio_15d"),
        "price_change_15d_pct": value("price_change_15d_pct"),
        "news_sentiment": row.get("news_sentiment", "Neutral"),
        "trend_forecast": row.get("trend_forecast", "Sideways_Watch"),
        "confidence_pct": value("confidence_pct"), "chart_score": value("chart_score"),
        "setup_type": row.get("setup_type", "N/A"), "trend_reasoning": row.get("trend_reasoning", ""),
        "accumulation_analysis": row.get("accumulation_analysis", ""),
        "six_month_context_summary": row.get("six_month_context_summary", ""),
        "deep_trend_catalyst": row.get("deep_trend_catalyst", ""),
        "news_headlines": headlines,
        "chart_path": str(ROOT / "charts" / f"{row['symbol']}.png"),
        "data_snapshot_note": "Historical Daily Report CSV; raw OHLCV, EMA, resistance and OBV numeric fields were not retained in this export.",
    }
    decision = evaluate_decision(stock)
    stock.update(decision)
    # The report's AI narrative is retained as source commentary, not used to fill missing numeric fields.
    stock["trend_reasoning"] = str(row.get("trend_reasoning", "")) + " | V5: " + " / ".join(decision["decision_reasons"])
    stock["data_snapshot_note"] = "Source: output/top10_today.csv from Daily Report 2026-12-10 17:35. Missing raw EMA / volume / resistance / OBV values remain N/A; narrative text was not converted into numeric data."
    records.append(stock)

records.sort(key=lambda x: (0 if x["decision"] == "BUY" else 1 if x["decision"] == "WAIT" else 2, -x["ranking_score"]))
out = ROOT / "output" / "daily_report_v5_case_study.html"
report = generate_html_report(records, total_screened=12, daily_trends=[], radar_headlines=[], output_path=out)
# Add an explicit source-data limitation banner to the generated case-study report.
html = report.read_text(encoding="utf-8")
banner = ("<div style='padding:14px;margin:16px 0;background:#493b20;border:1px solid #a77b22;border-radius:10px;color:#ffe09a'>"
          "V5 CASE STUDY — Historical snapshot from 10 Dec 2026. This is not a fresh market scan. "
          "The supplied CSV does not contain raw OHLCV/EMA/20-day resistance/OBV numeric fields for both symbols. "
          "V5 therefore marks insufficient coverage as AVOID; missing values are not inferred from AI narrative."
          "</div>")
html = html.replace("<h2 class=\"section-title\">BUY", banner + "<h2 class=\"section-title\">BUY", 1) if '<h2 class="section-title">BUY' in html else html.replace("<div class=\"stats\">", banner + "<div class=\"stats\">", 1)
report.write_text(html, encoding="utf-8")
print(report)
for x in records:
    print(x["symbol"], x["decision"], "data", x["data_quality_score"], "entry", x["entry_quality_score"], "RR", x["risk_reward_ratio"], "warnings", x["false_breakout_warnings"])
