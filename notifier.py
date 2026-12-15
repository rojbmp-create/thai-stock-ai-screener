"""Responsive HTML dashboard and optional Telegram notification."""
from __future__ import annotations
import base64
import json
import html
import logging
import math
import os
import webbrowser
from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import Path
from typing import Any
import requests
from dotenv import load_dotenv

logger = logging.getLogger(__name__)
BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")
PORTFOLIO_SIZE_THB = max(float(os.getenv("PORTFOLIO_SIZE_THB", "10000")), 0.0)
MAX_POSITIONS = max(int(os.getenv("MAX_POSITIONS", "2")), 1)
ALLOCATED_BUDGET_THB = PORTFOLIO_SIZE_THB / MAX_POSITIONS
OUTPUT_DIR = BASE_DIR / "output"
PUBLIC_DIR = BASE_DIR / "public"
REPORT_HTML_PATH = OUTPUT_DIR / "daily_report.html"


def _chart_uri(path_str: str) -> str:
    path = Path(path_str) if path_str else None
    if not path or not path.exists():
        return ""
    try:
        return "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode("ascii")
    except Exception as exc:
        logger.warning("Chart embedding failed for %s: %s", path, exc)
        return ""


def _safe(value: Any) -> str:
    return html.escape(str(value if value is not None else ""))


def _watchlist_section(watchlist: dict[str, Any] | None) -> str:
    watchlist = watchlist or {"manual": [], "ai_auto": [], "closed_history": []}
    manual, auto, history = watchlist.get("manual", [])[:10], watchlist.get("ai_auto", [])[:10], watchlist.get("closed_history", [])
    def pnl_sum(items: list[dict]) -> float:
        return sum(float(x.get("net_pnl_thb", 0) or 0) for x in items)
    def summary(items: list[dict]) -> tuple[float, float]:
        closed = [x for x in history if x.get("source") == ("manual" if items is manual else "ai_auto")]
        wins = sum(float(x.get("net_pnl_thb", 0) or 0) > 0 for x in closed)
        return (100.0 * wins / len(closed), pnl_sum(closed)) if closed else (0.0, 0.0)
    def row(item: dict, source: str) -> str:
        ticker = _safe(item.get("ticker", ""))
        data = html.escape(json.dumps(item, ensure_ascii=False), quote=True)
        status = _safe(item.get("status", "🟢 Holding"))
        action = ("<small>อยู่ใน AI Tracker แล้ว</small>" if item.get("already_ai_tracked") else f'<button class="move-manual" data-entry="{data}">+ ย้ายเข้าพอร์ตฉัน</button>') if source == "ai_auto" else f'<button class="edit-manual" data-entry="{data}">แก้ไข</button> <button class="close-manual" data-entry="{data}">ปิด</button> <button class="delete-manual" data-ticker="{ticker}">ลบ</button>'
        signal = f'<small>Signal: {_safe(item.get("signal_date", item.get("entry_date", "—")))}</small>' if source == "ai_auto" else f'<small>เข้าซื้อ: {_safe(item.get("entry_date", "—"))}</small>'
        return f'''<article class="watch-card" data-source="{source}"><header><b>{ticker}</b><span class="status">{status}</span></header>{signal}<div class="watch-grid"><span>Entry<b>{float(item.get('entry_price',0) or 0):,.2f}</b></span><span>ล่าสุด<b>{float(item.get('latest_close',0) or 0):,.2f} ({float(item.get('daily_change_pct',0) or 0):+.2f}%)</b></span><span>Net P&amp;L<b class="{'positive' if float(item.get('net_pnl_thb',0) or 0)>=0 else 'negative'}">{float(item.get('net_pnl_thb',0) or 0):+,.2f} ฿ ({float(item.get('net_pnl_pct',0) or 0):+.2f}%)</b></span><span>TP / SL<b>{_safe(item.get('target_price') or '—')} / {_safe(item.get('stop_loss') or '—')}</b></span></div><div class="watch-actions">{action}</div></article>'''
    manual_rows = "".join(row(x, "manual") for x in manual) or '<div class="empty">ยังไม่มีรายการพอร์ตจริง กดเพิ่มรายการได้สูงสุด 10 หุ้น</div>'
    auto_rows = "".join(row(x, "ai_auto") for x in auto) or '<div class="empty">ยังไม่มีหุ้น AI ที่ติดตาม</div>'
    mw, mp = summary(manual); aw, ap = summary(auto)
    closed_rows = "".join(f'<li>{_safe(x.get("ticker"))} · {_safe(x.get("source"))} · Net {_safe(x.get("net_pnl_thb",0))} ฿ · {_safe(x.get("closed_date",""))}</li>' for x in history[-50:][::-1]) or '<li>ยังไม่มีรายการปิด</li>'
    return f'''<section id="watchlist" class="watchlist"><h2>Watchlist &amp; Portfolio Tracker</h2><p>ราคาปิดล่าสุด · Net P&amp;L หักค่าธรรมเนียมไป-กลับประมาณ 0.34%</p><nav class="watch-tabs"><button class="active" data-tab="manual-panel">พอร์ตจริง ({len(manual)}/10)</button><button data-tab="auto-panel">AI แนะนำ ({len(auto)}/10)</button></nav><div id="manual-panel" class="watch-panel active"><div class="watch-total">พอร์ตจริง: Net P&amp;L {pnl_sum(manual):+,.2f} ฿</div><div id="manual-list">{manual_rows}</div><button id="add-manual">＋ เพิ่มหุ้นเอง ({len(manual)}/10)</button></div><div id="auto-panel" class="watch-panel"><div class="watch-total">AI Auto: Net P&amp;L {pnl_sum(auto):+,.2f} ฿</div><div id="auto-list">{auto_rows}</div></div><details class="closed-summary"><summary>ประวัติปิดรายการ (Closed Trades &amp; Win Rate)</summary><div class="watch-grid"><span>พอร์ตจริง Win Rate<b>{mw:.1f}% · Net {mp:+,.2f} ฿</b></span><span>AI แนะนำ Win Rate<b>{aw:.1f}% · Net {ap:+,.2f} ฿</b></span></div><ul>{closed_rows}</ul></details><div class="sync-box"><button id="copy-watchlist">Copy watchlist.json</button><button id="github-settings">ตั้งค่า Direct GitHub Sync</button><small>PAT เก็บเฉพาะใน localStorage ของเบราว์เซอร์นี้</small><span id="sync-status"></span></div></section>'''


def _targeted_analysis_section(items: list[dict[str, Any]] | None) -> str:
    if not items:
        return ""
    cards = []
    for item in items:
        chart = _chart_uri(str(item.get("chart_path", "")))
        image = f'<img class="chart" src="{chart}" alt="{_safe(item.get("ticker"))} {_safe(item.get("timeframe"))} chart">' if chart else '<div class="chart-empty">ไม่มีข้อมูล/กราฟสำหรับ timeframe นี้</div>'
        patterns = [x.get("label", "") for x in item.get("reversal_summary", [])]
        probs = item.get("wave_probability", {})
        state = item.get("wave_state") or {}
        points = " → ".join(f"{p.get('label','')} {float(p.get('price',0)):.2f}" for p in state.get("pivots", []) if p.get("label"))
        wave_text = f"{state.get('current_wave', 'N/A')}: {points or item.get('pivot_summary', 'ข้อมูล pivot ไม่พอ')} | Target {state.get('target_fib', 'N/A')} / SL {state.get('invalidation', 'N/A')}"
        cards.append(f'''<article class="stock-card targeted-card"><header class="stock-head"><div><span class="badge setup">{_safe(item.get("timeframe"))}</span><h2>{_safe(item.get("ticker"))}</h2></div><div class="score"><strong>{_safe(item.get("latest_close", "N/A"))} ฿</strong><small>เปลี่ยนแปลง {_safe(item.get("change_pct", 0))}%</small></div></header><div class="wave-banner wave-wait"><b>Validated Wave State</b><span>{_safe(wave_text)}</span></div><div class="metrics"><div><small>Wave scenarios</small><b>W3 { _safe(probs.get("wave_3_continuation_pct", "N/A"))}% · Pullback {_safe(probs.get("wave_2_4_pullback_pct", "N/A"))}% · W5 {_safe(probs.get("wave_5_exhaustion_pct", "N/A"))}%</b></div><div><small>Bullish reversals / breakout markers</small><b>{_safe(", ".join(patterns) if patterns else "ไม่พบ marker ที่ผ่านกฎ")}</b></div><div><small>แท่งข้อมูล</small><b>{_safe(item.get("bar_count", 0))} bars</b></div></div>{image}</article>''')
    return '<section class="targeted-results" id="targeted-results"><header class="targeted-head"><h2 class="section-title">Targeted Multi-Timeframe Analysis</h2><button class="button-danger close-targeted" type="button">✕ ปิดผลวิเคราะห์ / กลับสู่รายงานหลัก</button></header>' + "".join(cards) + "</section>"


def _quick_analyze_box() -> str:
    frames = "".join(f'<label style="display:inline-flex;align-items:center;gap:4px;margin:4px 8px 4px 0"><input type="checkbox" name="quick-frame" value="{tf}" {"checked" if tf in ("15m", "1h", "1d") else ""}>{tf}</label>' for tf in ("15m", "30m", "1h", "4h", "1d", "1wk"))
    return f'''<section class="watchlist" id="quick-analyze"><h2>🔍 ค้นหาและวิเคราะห์หุ้นรายตัว (On-Demand Multi-Timeframe)</h2><div class="quick-bar"><div class="ticker-input-wrap"><input id="quick-tickers" type="text" placeholder="Ticker เช่น ITC,PRM" aria-label="Stock ticker"><button id="quick-clear" class="input-clear" type="button" aria-label="ล้าง ticker">✕ ล้าง</button></div><button id="quick-run" type="button">⚡ วิเคราะห์รายตัว</button><button class="button-danger close-targeted" type="button">✕ ปิดผลวิเคราะห์ / กลับสู่รายงานหลัก</button><button id="quick-copy" type="button">คัดลอกคำสั่ง CLI</button></div><div style="margin:8px 0">{frames}</div><small>Actions ใช้ GitHub PAT ที่บันทึกในเบราว์เซอร์ และต้องมีสิทธิ์ Actions: write</small><p id="quick-status" role="status"></p></section>'''


def generate_html_report(top_stocks: list[dict[str, Any]], total_screened: int = 0,
                         daily_trends: list[dict[str, Any]] | None = None,
                         radar_headlines: list[dict[str, Any]] | None = None,
                         watchlist: dict[str, Any] | None = None,
                         targeted_analysis: list[dict[str, Any]] | None = None,
                         output_path: Path = REPORT_HTML_PATH) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    generated = datetime.now(ZoneInfo("Asia/Bangkok")).strftime("%d %b %Y %H:%M น. ICT")
    report_mode = "รายงานวิเคราะห์หุ้นรายตัว" if targeted_analysis else "รายงานประจำวัน (Auto-Synced)"
    trends = daily_trends or []
    trend_cards = []
    for theme in trends:
        tickers = ", ".join(theme.get("beneficiary_tickers", []))
        impact = theme.get("impact_direction", "Mixed")
        cls = "positive" if impact == "Positive" else "negative" if impact == "Negative" else "mixed"
        trend_cards.append(f"""<article class="trend-card"><div class="trend-head"><h3>{_safe(theme.get('theme_title'))}</h3><span class="impact {cls}">{_safe(impact)}</span></div>
        <p>{_safe(theme.get('news_summary'))}</p><div class="ticker-line"><b>หุ้นที่เกี่ยวข้อง:</b> {_safe(tickers)}</div>
        <p class="mechanism"><b>กลไกผลกระทบ:</b> {_safe(theme.get('mechanism_explanation'))}</p></article>""")
    if not trend_cards:
        trend_cards.append('<div class="empty">ยังไม่มีธีมข่าวที่ผ่านการวิเคราะห์จาก AI ในรอบนี้</div>')
    if radar_headlines:
        headline_html = "".join(f"<li>{_safe(x.get('title'))} <small>— {_safe(x.get('source'))}</small></li>" for x in radar_headlines[:25])
        headlines_block = f'<details class="rss-details"><summary>พาดหัวข่าวต้นทาง ({len(radar_headlines)} ข่าว)</summary><ul>{headline_html}</ul></details>'
    else:
        headlines_block = ""

    stock_cards: dict[str, list[str]] = {"BUY": [], "WAIT": [], "AVOID": []}
    decision_labels = {"BUY": "แนวโน้มดีและผ่านเกณฑ์เข้าซื้อ", "WAIT": "แนวโน้มดี / รอราคาหรือการยืนยัน", "AVOID": "แนวโน้มไม่ดี / ควรหลีกเลี่ยง"}
    for rank, stock in enumerate(top_stocks, 1):
        symbol = _safe(stock.get("symbol"))
        decision = str(stock.get("decision", "WAIT")).upper()
        if decision not in stock_cards: decision = "WAIT"
        forecast = stock.get("trend_forecast", "Sideways_Watch")
        forecast_th = {"Strong_Bullish": "ขาขึ้นเด่น", "Bullish": "มีแนวโน้มขึ้น", "Sideways_Watch": "Sideways / เฝ้าดู", "Bearish_Risk": "มีความเสี่ยงขาลง"}.get(forecast, forecast)
        forecast_cls = "positive" if forecast in ("Strong_Bullish", "Bullish") else "negative" if forecast == "Bearish_Risk" else "mixed"
        confluence = '<span class="badge confluence">✦ CONFLUENCE</span>' if stock.get("is_daily_trend_match") else ""
        chart = _chart_uri(str(stock.get("chart_path", "")))
        chart_html = f'<img class="chart" src="{chart}" alt="{symbol} 126-day candlestick chart">' if chart else '<div class="chart-empty">ไม่มีภาพกราฟ</div>'
        weekly_chart = _chart_uri(str(stock.get("chart_path_1w", "")))
        daily_chart = _chart_uri(str(stock.get("chart_path_1d", stock.get("chart_path", ""))))
        wave_signal = str(stock.get("wave_action_signal", "WAIT_PULLBACK"))
        wave_state_1d = stock.get("wave_state_1d") or {}
        wave_state_1w = stock.get("wave_state_1w") or {}
        wave_cls = "wave-buy" if wave_signal == "BUY_WAVE_START" else "wave-avoid" if wave_signal == "AVOID_WAVE_END" or wave_state_1d.get("corrective_phase") else "wave-wait"
        def describe_wave_state(state: dict, fallback: str) -> str:
            points = " → ".join(f"{p.get('label','')} {float(p.get('price',0)):.2f}" for p in state.get("pivots", []) if p.get("label"))
            return f"{state.get('current_wave', 'N/A')}: {points or state.get('summary', fallback)}"
        wave_summary = f"1D: {describe_wave_state(wave_state_1d, stock.get('elliott_wave_position', 'ยังไม่มีผลนับคลื่น'))} | 1W: {describe_wave_state(wave_state_1w, 'ยังไม่มี weekly count')}"
        if wave_state_1d.get("corrective_phase") and not wave_state_1d.get("new_cycle_setup"):
            wave_summary = "⚠️ พักฐาน A-B-C — รอย่อจบ C | " + wave_summary
        elif wave_state_1d.get("new_cycle_setup"):
            wave_summary = "🌱 จบคลื่น C / เตรียมขึ้นรอบใหม่ | " + wave_summary
        fib_targets = "100%: " + (f"{float(wave_state_1d['target_fib_100']):.2f}" if wave_state_1d.get("target_fib_100") is not None else "N/A") + " ฿ · 161.8%: " + (f"{float(wave_state_1d['target_fib_1618']):.2f}" if wave_state_1d.get("target_fib_1618") is not None else "N/A") + " ฿"
        shared_reversals = stock.get("reversal_summary") or []
        reversal_text = "; ".join(x.get("label", "") for x in shared_reversals) or stock.get("candlestick_signal_th", "ไม่พบ bullish reversal ที่ผ่านกฎ")
        weekly_html = f'<details class="chart-details" open><summary>กราฟ Weekly (1W)</summary><img class="chart" src="{weekly_chart}" alt="{symbol} Weekly Elliott Wave chart"></details>' if weekly_chart else '<details class="chart-details"><summary>กราฟ Weekly (1W)</summary><div class="chart-empty">ไม่มีภาพกราฟ 1W</div></details>'
        daily_html = f'<details class="chart-details" open><summary>กราฟ Daily (1D)</summary><img class="chart" src="{daily_chart}" alt="{symbol} Daily Elliott Wave chart"></details>' if daily_chart else '<details class="chart-details"><summary>กราฟ Daily (1D)</summary><div class="chart-empty">ไม่มีภาพกราฟ 1D</div></details>'
        wave_prob_1w = stock.get("wave_probability_1w") or {}
        wave_prob_1d = stock.get("wave_probability_1d") or {}
        def wave_probability_panel(label: str, values: dict) -> str:
            if not values:
                return f'<div class="wave-prob-empty"><b>{label}</b><p>ยังไม่มีข้อมูล OHLCV สำหรับประเมินคลื่นรอบนี้</p></div>'
            rows = (("Wave 3 ต่อ/เริ่ม Impulse", values.get("wave_3_continuation_pct", 0), "#35d39a"),
                    ("Wave 2/4 ย่อตัว", values.get("wave_2_4_pullback_pct", 0), "#57c7ee"),
                    ("Wave 5 อ่อนแรง", values.get("wave_5_exhaustion_pct", 0), "#ff737d"))
            bars = "".join(f'<div class="prob-row"><span>{title}</span><b>{int(pct)}%</b><div class="prob-track"><i style="width:{max(0,min(100,int(pct)))}%;background:{color}"></i></div></div>' for title,pct,color in rows)
            return f'<div class="wave-prob"><b>{label} — เด่นสุด: {_safe(values.get("most_likely", "ไม่ชัด"))}</b>{bars}</div>'
        absorption = stock.get("float_absorption_pct")
        absorption_text = f"{float(absorption):.2f}%" if absorption is not None and math.isfinite(float(absorption)) else "N/A"
        headlines = stock.get("news_headlines", [])
        headlines_html = "".join(f"<li>{_safe(x)}</li>" for x in headlines[:10]) or "<li>ไม่พบข่าวในช่วง 7 วัน</li>"
        reasons_html = "".join(f"<li>{_safe(x)}</li>" for x in stock.get("decision_reasons", [])) or "<li>ไม่มีเหตุผลประกอบ</li>"
        warnings_html = "".join(f"<li>{_safe(x)}</li>" for x in stock.get("false_breakout_warnings", [])) or "<li>ไม่พบคำเตือนจากข้อมูลที่มี</li>"
        missing = stock.get("missing_data", [])
        missing_html = ", ".join(_safe(x) for x in missing) if missing else "ไม่พบฟิลด์สำคัญที่ขาด"
        def fmt(key: str, digits: int = 2, suffix: str = "") -> str:
            value = stock.get(key)
            try: return f"{float(value):,.{digits}f}{suffix}" if value is not None and math.isfinite(float(value)) else "N/A"
            except (TypeError, ValueError): return "N/A"
        entry_zone = stock.get("suggested_entry_zone")
        entry_zone_text = f"{float(entry_zone[0]):.2f}–{float(entry_zone[1]):.2f}" if isinstance(entry_zone, (list, tuple)) and len(entry_zone) == 2 else fmt("entry_price")
        components = stock.get("accumulation_components", {})
        comp_html = "".join(f"<li>{_safe(k)}: {_safe(v if v is not None else 'N/A')}</li>" for k, v in components.items()) or "<li>N/A</li>"
        card = f'''<article class="stock-card">
        <header class="stock-head"><div><div class="rank">#{rank}</div><h2>{symbol}</h2>{confluence}<span class="badge setup">{_safe(stock.get('setup_type'))}</span></div>
        <div class="score"><strong class="decision decision-{decision.lower()}">{decision}</strong><small>{_safe(decision_labels[decision])}</small><span class="forecast {forecast_cls}">{_safe(forecast_th)}</span></div></header>
        <div class="score-grid">
          <div><small>Stock Quality</small><b>{fmt('stock_quality_score',1)}/100</b></div><div><small>Fundamental Quality</small><b>{fmt('fundamental_quality_score',1)}/100</b></div>
          <div><small>News Catalyst</small><b>{fmt('news_catalyst_score',1)}/100</b></div><div><small>Trend Strength</small><b>{fmt('trend_strength_score',1)}/100</b></div>
          <div><small>Accumulation Quality</small><b>{fmt('accumulation_quality_score',1)}/100</b></div><div><small>Entry Quality</small><b>{fmt('entry_quality_score',1)}/100</b></div>
          <div><small>Risk/Reward Score</small><b>{fmt('risk_reward_score',1)}/100</b></div><div><small>Data Quality</small><b>{fmt('data_quality_score',1)}/100</b></div>
        </div>
        <div class="wave-banner {wave_cls}"><b>{_safe(wave_signal)}</b><span>{_safe(wave_summary)}</span></div>
        <div class="wave-prob-grid">{wave_probability_panel('ความน่าจะเป็นคลื่น 1W',wave_prob_1w)}{wave_probability_panel('ความน่าจะเป็นคลื่น 1D',wave_prob_1d)}</div><p class="prob-note">เปอร์เซ็นต์เป็นน้ำหนักจากกฎทางเทคนิคและ ZigZag เพื่อเปรียบเทียบ 3 สถานการณ์ ไม่ใช่ความน่าจะเป็นทางสถิติหรือการรับประกันทิศทาง</p>
        <div class="metrics"><div><small>Current Price</small><b>{fmt('current_price')} ฿</b></div><div><small>Float Absorption (proxy)</small><b>{absorption_text}</b><small>{_safe(stock.get('float_source','Unavailable'))}</small></div>
        <div><small>Breakout Confirmation</small><b>{_safe(stock.get('breakout_confirmation_status','N/A'))}</b></div><div><small>Risk / Reward</small><b>{fmt('risk_reward_ratio',2)} : 1</b></div></div>
        <div class="trade-levels"><div><small>Suggested Entry Zone</small><b>{entry_zone_text}</b></div><div><small>Validated Stop Loss</small><b class="negative">{fmt('validated_stop_loss')} ฿</b><small>Risk {fmt('stop_loss_distance_pct')}%</small></div><div><small>Take Profit</small><b class="positive">{fmt('validated_take_profit')} ฿</b><small>Potential {fmt('take_profit_potential_pct')}%</small></div></div>
        <div class="position-sizing"><div><small>จำนวนหุ้นที่ซื้อ (Shares / Lots)</small><b>{fmt('shares_to_buy',0)} หุ้น / {fmt('board_lots',0)} lot</b><small>{_safe(stock.get('position_sizing_note',''))}</small></div><div><small>เงินลงทุนจริง (บาท)</small><b>{fmt('actual_capital_used')} ฿</b><small>งบต่อสถานะ {fmt('allocated_budget_thb')} ฿</small></div><div><small>กำไรสุทธิเป้าหมาย (บาท)</small><b class="positive">{fmt('projected_net_profit_thb')} ฿</b><small>หักค่าธรรมเนียมไป-กลับ 0.35%</small></div><div><small>ความเสี่ยงสูงสุด (บาท)</small><b class="negative">{fmt('max_risk_thb')} ฿</b><small>เมื่อถึง Invalidation {fmt('invalidation_level')} ฿</small></div></div>
        <div class="metrics"><div><small>Distance from EMA10</small><b>{fmt('ema10_distance_pct')}%</b></div><div><small>Distance from EMA20</small><b>{fmt('ema20_distance_pct')}%</b></div><div><small>Distance from Resistance</small><b>{fmt('resistance_distance_pct')}%</b></div><div><small>AI Fundamental Data</small><b>{_safe(stock.get('fundamental_data_source','N/A'))}</b></div></div>
        <div class="notice"><b>ทำไมระบบให้ {decision}</b><ul>{reasons_html}</ul></div>
        <div class="notice warning"><b>False Breakout / Data Warnings</b><ul>{warnings_html}</ul><p>Data coverage: {fmt('data_quality_coverage_pct',1)}% | Missing: {missing_html}</p></div>
        <div class="wave-levels"><div><small>Invalidation Level (จุดยอมแพ้)</small><b class="negative">{fmt('invalidation_level')} ฿</b></div><div><small>Wave Target (เป้าหมายคลื่นถัดไป)</small><b class="positive">{fmt('wave_target_price')} ฿</b><small>Fib extensions — {fib_targets}</small></div><div><small>กำไรสุทธิคาดการณ์คลื่น (10,000 ฿)</small><b>{fmt('expected_net_profit_thb')} ฿</b></div></div>
        <div class="notice"><b>Candlestick Signal (shared with chart)</b><p>{_safe(reversal_text)}</p></div>
        <div class="stock-content chart-pair">{weekly_html}{daily_html}<div class="analysis"><h3>แนวโน้มและเหตุผล</h3><p>{_safe(stock.get('trend_reasoning'))}</p><h3>องค์ประกอบ Accumulation Score</h3><ul>{comp_html}</ul><p>{_safe(' | '.join(stock.get('accumulation_reasons', [])))}</p><h3>สถานการณ์ย้อนหลัง 6 เดือน</h3><p>{_safe(stock.get('six_month_context_summary'))}</p><h3>Daily News Trend</h3><p>{_safe(stock.get('deep_trend_catalyst'))}</p><h3>ข่าวที่เกี่ยวข้อง</h3><ul>{headlines_html}</ul></div></div></article>'''
        stock_cards[decision].append(card)
    if not any(stock_cards.values()):
        stock_cards["WAIT"].append('<div class="empty">ไม่พบหุ้นที่ผ่านการวิเคราะห์ AI ในรอบนี้ โปรดตรวจสอบข้อมูลตลาดและ API Key</div>')
    stock_sections = []
    for decision in ("BUY", "WAIT", "AVOID"):
        cards = stock_cards[decision]
        if cards:
            stock_sections.append(f'<h2 class="section-title">{decision} — {decision_labels[decision]} ({len(cards)})</h2>{"".join(cards)}')


    html_doc = f"""<!doctype html><html lang="th"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Thai Stock AI Screener — {generated}</title>
<style>
:root{{--mobile-card-gap:12px}}.hero{{position:sticky;top:0;z-index:50;background:rgba(19,41,69,.98);backdrop-filter:blur(12px)}}body{{overflow-x:hidden}}.hero-top{{display:flex;justify-content:space-between;align-items:flex-start;gap:10px}}.hero-top h1{{flex:1;min-width:0}}.refresh-button{{flex:none;padding:6px 10px;font-size:12px;border-radius:8px;cursor:pointer;background:#18364b;color:var(--text);border:1px solid var(--line);white-space:nowrap}}.refresh-button:active{{transform:scale(.97)}}.chart-details{{min-width:0;background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:8px}}.chart-details summary{{min-height:46px;display:flex;align-items:center;padding:8px 12px;cursor:pointer;touch-action:manipulation;color:var(--cyan);font-weight:700;font-size:16px}}.chart-details .chart{{display:block;width:100%;max-width:100%;height:auto}}.watchlist{{background:var(--panel);border:1px solid var(--line);border-radius:16px;padding:16px;margin:0 0 24px}}.watchlist>p{{color:var(--muted)}}.watch-tabs{{display:flex;gap:8px;margin:12px 0}}button{{min-height:44px;padding:9px 14px;border:1px solid var(--line);border-radius:10px;background:#18364b;color:var(--text);font-size:15px;touch-action:manipulation}}button.active{{background:var(--cyan);color:#071321;font-weight:700}}.watch-panel{{display:none}}.watch-panel.active{{display:block}}.watch-card{{padding:12px;margin:10px 0;background:var(--panel2);border-radius:12px;border:1px solid var(--line)}}.watch-card header{{display:flex;justify-content:space-between;font-size:18px}}.watch-grid{{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px;margin:10px 0}}.watch-grid span{{min-width:0;background:#1c3048;padding:9px;border-radius:8px;overflow-wrap:anywhere;color:var(--muted)}}.watch-grid b{{display:block;color:var(--text)}}.watch-total{{font-size:19px;font-weight:700;color:var(--green)}}.status{{font-size:13px;color:var(--amber)}}.watch-actions{{display:flex;gap:6px;flex-wrap:wrap}}.closed-summary,.sync-box{{margin-top:12px;padding:12px;background:var(--panel2);border-radius:10px}}.sync-box{{display:flex;gap:8px;flex-wrap:wrap;align-items:center}}.sync-box small{{width:100%}}#sync-status{{color:var(--green)}}@media(max-width:768px){{.hero{{position:static;top:auto;backdrop-filter:none}}.hero-top{{align-items:center;gap:6px}}.hero-top h1{{font-size:1.15rem;line-height:1.25;margin:0 0 4px}}.refresh-button{{padding:6px 10px;font-size:12px}}.portfolio-banner{{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:6px;padding:8px;margin:8px 0}}.portfolio-banner>div{{min-width:0;flex:unset;line-height:1.15}}.portfolio-banner span{{display:inline-block;font-size:10px;line-height:1.1;white-space:nowrap}}.portfolio-banner b{{font-size:14px;line-height:1.15;white-space:nowrap}}h1{{font-size:1.15rem;line-height:1.25;margin-bottom:4px}}body{{padding:10px;font-size:16px}}.wrap{{width:100%;max-width:100%}}.hero{{padding:10px;margin-bottom:10px}}.sub{{font-size:11px;line-height:1.25}}.stock-card{{padding:12px;margin:12px 0}}.stock-head{{align-items:flex-start}}.stock-head h2{{font-size:19px}}.score{{text-align:left;justify-items:start}}.score-grid,.metrics,.trade-levels,.wave-levels,.position-sizing,.wave-prob-grid,.stats,.trend-grid,.stock-content,.chart-pair{{grid-template-columns:1fr!important}}.watch-grid{{grid-template-columns:1fr!important}}.chart-pair .analysis{{grid-column:auto}}.chart-details{{padding:5px}}.chart-details[open] .chart{{margin-top:6px}}.chart{{width:100%;height:auto}}.decision{{font-size:20px}}.wave-banner{{align-items:flex-start;flex-direction:column;font-size:16px}}.metrics>div,.trade-levels>div,.position-sizing>div{{min-width:0;overflow-wrap:anywhere}}.rss-details li{{overflow-wrap:anywhere}}.watch-tabs{{display:grid;grid-template-columns:1fr 1fr}}.watchlist{{padding:11px}}.watch-card{{padding:10px}}}}
.header-actions{{display:flex;gap:6px;align-items:center;flex-wrap:wrap;justify-content:flex-end}}.button-danger{{background:transparent;color:#ff9299;border:1px solid #ff737d;border-radius:9px;font-weight:700}}.targeted-head{{display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap}}.targeted-head .section-title{{margin:18px 0 10px}}.quick-bar{{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-top:10px}}.ticker-input-wrap{{position:relative;flex:1;min-width:180px}}#quick-tickers{{width:100%;min-height:44px;padding:8px 70px 8px 12px;border-radius:9px;border:1px solid #293c56;background:#08111f;color:#e7eef8}}.input-clear{{position:absolute;right:4px;top:4px;min-height:36px;padding:5px 8px;font-size:12px}}@media(max-width:768px){{.quick-bar>button{{font-size:13px;padding:7px 9px}}.ticker-input-wrap{{flex-basis:100%}}.targeted-head .button-danger{{width:100%}}.hero-top{{align-items:flex-start}}.header-actions{{gap:4px}}.header-actions button{{font-size:11px;padding:6px 7px}}}}
:root{{--wave-buy:#143d34;--wave-wait:#493b20;--wave-avoid:#48242b}}.portfolio-banner{{padding:16px 20px;border:1px solid #2b785d;border-radius:14px;background:linear-gradient(110deg,#10362f,#14283b);margin:0 0 22px;display:flex;justify-content:space-between;gap:14px;flex-wrap:wrap}}.portfolio-banner b{{color:var(--green);font-size:20px}}.portfolio-banner span{{color:var(--muted)}}.position-sizing{{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:9px;margin:15px 0}}.position-sizing>div{{background:#183149;border:1px solid #29425d;padding:12px;border-radius:10px}}.position-sizing small{{display:block;color:var(--muted)}}.position-sizing b{{font-size:18px}}.wave-banner{{display:flex;gap:14px;align-items:center;border-radius:10px;padding:12px 16px;margin:14px 0;font-size:17px}}.wave-buy{{background:var(--wave-buy);color:var(--green)}}.wave-wait{{background:var(--wave-wait);color:var(--amber)}}.wave-avoid{{background:var(--wave-avoid);color:var(--red)}}.wave-levels{{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:9px;margin:15px 0}}.wave-levels>div,.wave-prob,.wave-prob-empty{{background:var(--panel2);padding:12px;border-radius:10px}}.wave-levels small{{display:block;color:var(--muted)}}.wave-prob-grid{{display:grid;grid-template-columns:1fr 1fr;gap:10px}}.prob-row{{display:grid;grid-template-columns:1fr auto;gap:3px 10px;margin-top:8px;font-size:13px}}.prob-track{{grid-column:1/-1;height:7px;border-radius:99px;background:#28384c;overflow:hidden}}.prob-track i{{display:block;height:100%;border-radius:99px}}.prob-note{{font-size:11px;color:var(--muted)}}.wave-prob-empty p{{margin:5px 0;color:var(--muted)}}.chart-pair{{grid-template-columns:1fr 1fr!important}}.chart-pair .analysis{{grid-column:1/-1}}@media(max-width:850px){{.chart-pair,.wave-prob-grid{{grid-template-columns:1fr!important}}}}
:root{{--bg:#08111f;--panel:#111e30;--panel2:#17263b;--line:#293c56;--text:#e7eef8;--muted:#9cafc7;--cyan:#57c7ee;--green:#35d39a;--red:#ff737d;--amber:#f5bd59}}
*{{box-sizing:border-box}}body{{margin:0;padding:24px;background:var(--bg);color:var(--text);font:15px/1.65 "Segoe UI",Tahoma,"Noto Sans Thai",sans-serif}}.wrap{{max-width:1440px;margin:auto}}.hero{{padding:26px;border:1px solid var(--line);border-radius:18px;background:linear-gradient(120deg,#132945,#101b2c);margin-bottom:22px}}h1{{margin:0;font-size:26px}}.sub,small{{color:var(--muted)}}.stats{{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin:18px 0 28px}}.stat,.trend-card,.stock-card{{background:var(--panel);border:1px solid var(--line);border-radius:15px;padding:18px}}.stat small,.metrics small,.trade-levels small{{display:block;color:var(--muted)}}.stat b{{font-size:24px}}h2{{display:inline-block;margin:0 10px 0 0;font-size:22px}}h3{{margin:0 0 8px;color:var(--cyan);font-size:16px}}.section-title{{font-size:22px;margin:30px 0 14px}}.trend-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:12px}}.trend-head,.stock-head{{display:flex;justify-content:space-between;gap:12px;align-items:center;flex-wrap:wrap}}.impact,.badge,.forecast{{display:inline-block;border-radius:99px;padding:3px 10px;font-size:12px;font-weight:700}}.positive{{color:var(--green)}}.negative{{color:var(--red)}}.mixed{{color:var(--amber)}}.impact.positive{{background:#143d34}}.impact.negative{{background:#48242b}}.impact.mixed{{background:#493b20}}.ticker-line{{color:var(--cyan);margin:8px 0}}.mechanism{{color:#d5e0ee}}.rss-details{{margin:14px 0 26px;background:var(--panel);padding:14px;border-radius:12px;color:var(--muted)}}.stock-card{{margin:16px 0 22px;padding:20px}}.rank{{display:inline-grid;place-items:center;background:var(--cyan);color:#071321;font-weight:900;border-radius:9px;width:34px;height:30px;margin-right:8px}}.badge{{margin-right:5px}}.confluence{{background:#553d11;color:#ffe09a;border:1px solid #a77b22}}.setup{{background:#18364b;color:#8edfff}}.score{{text-align:right;display:grid;justify-items:end}}.score strong{{font-size:25px;color:var(--cyan)}}.score small{{font-size:11px}}.forecast{{margin-top:4px;background:var(--panel2)}}.metrics,.trade-levels,.score-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:9px;margin:15px 0}}.score-grid>div{{background:#1c3048;padding:10px 12px;border-radius:10px}}.score-grid small{{display:block;color:var(--muted)}}.score-grid b{{font-size:17px}}.decision{{font-size:24px;font-weight:900;padding:4px 12px;border-radius:8px}}.decision-buy{{color:#071c14;background:var(--green)}}.decision-wait{{color:#211806;background:var(--amber)}}.decision-avoid{{color:#25090c;background:var(--red)}}.notice{{background:var(--panel2);border-left:3px solid var(--cyan);padding:10px 14px;border-radius:8px;margin:10px 0}}.notice ul{{margin:5px 0;padding-left:20px}}.notice.warning{{border-left-color:var(--amber)}}.metrics>div,.trade-levels>div{{background:var(--panel2);padding:10px 12px;border-radius:10px}}.metrics b,.trade-levels b{{font-size:17px}}.stock-content{{display:grid;grid-template-columns:minmax(0,1.35fr) minmax(280px,1fr);gap:18px;align-items:start}}.chart{{width:100%;border-radius:10px;background:white}}.analysis p{{margin:0 0 13px;color:#d4deeb}}.analysis ul{{padding-left:18px;color:var(--muted);font-size:13px}}.chart-empty,.empty{{padding:28px;text-align:center;border:1px dashed var(--line);border-radius:12px;color:var(--muted)}}footer{{color:var(--muted);font-size:12px;margin:30px 0}}@media(max-width:850px){{body{{padding:12px}}.stock-content{{grid-template-columns:1fr}}.hero{{padding:18px}}}}
</style></head><body><div class="wrap"><section class="hero"><div class="hero-top"><h1>Thai Stock AI Screener — Smart Stock Decision Engine V5</h1><div class="header-actions"><button id="github-token-settings" class="refresh-button" type="button">🔑 ตั้งค่า Token</button><button id="refresh-report" class="refresh-button" type="button">🔄 รีเฟรช</button></div></div><div class="sub">อัปเดตล่าสุด: {generated} | สถานะ: {report_mode}</div><div class="portfolio-banner"><div><span>พอร์ตปัจจุบัน</span><br><b>{PORTFOLIO_SIZE_THB:,.2f} ฿</b></div><div><span>งบต่อสถานะ ({MAX_POSITIONS} positions)</span><br><b>{ALLOCATED_BUDGET_THB:,.2f} ฿</b></div><div><span>Board lot SET</span><br><b>100 หุ้น / lot</b></div></div></section>
{_watchlist_section(watchlist)}
{_quick_analyze_box()}
{_targeted_analysis_section(targeted_analysis)}
<h2 class="section-title">Daily Hot Trends &amp; Beneficiary Stocks — กระแสข่าวเด่นประจำวัน</h2><section class="trend-grid">{''.join(trend_cards)}</section>{headlines_block}
<div class="stats"><div class="stat"><small>หุ้นที่ผ่าน Technical Stage 1</small><b>{total_screened}</b></div><div class="stat"><small>Daily Hot Trends</small><b>{len(trends)}</b></div><div class="stat"><small>AI Ranked Stocks</small><b>{len(top_stocks)}</b></div><div class="stat"><small>Confluence Picks</small><b>{sum(bool(x.get('is_daily_trend_match')) for x in top_stocks)}</b></div></div>
{''.join(stock_sections)}<footer>ข้อมูลเพื่อประกอบการศึกษา ไม่ใช่คำแนะนำการลงทุนโดยตรง | ราคาและข่าวอ้างอิงข้อมูลที่ดึงได้ ณ เวลาสร้างรายงาน | ผลตอบแทนคาดการณ์ไม่รับประกัน</footer></div>
<script>
const WATCHLIST={json.dumps(watchlist or {"manual":[],"ai_auto":[],"closed_history":[]}, ensure_ascii=False)};
const REPO='rojbmp-create/thai-stock-ai-screener', FILE='watchlist.json';
function state(){{const local=JSON.parse(localStorage.getItem('thaiStockWatchlist')||'{{}}');return {{manual:local.manual||WATCHLIST.manual||[],ai_auto:WATCHLIST.ai_auto||[],closed_history:[...(WATCHLIST.closed_history||[]),...(local.closed_history||[])]}}}}
function esc(s){{return String(s??'').replace(/[&<>"']/g,c=>({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}}[c]))}}
function saveLocal(s){{localStorage.setItem('thaiStockWatchlist',JSON.stringify(s));renderManual(s.manual)}}
function renderManual(items){{const root=document.getElementById('manual-list');root.innerHTML=items.map(x=>`<article class="watch-card"><header><b>${{esc(x.ticker)}}</b><span>${{esc(x.status||'🟢 Holding')}}</span></header><div class="watch-grid"><span>Entry<b>${{esc(x.entry_price)}}</b></span><span>ล่าสุด<b>${{esc(x.latest_close||'—')}} (${{esc(x.daily_change_pct||0)}}%)</b></span><span>Net P&amp;L<b>${{esc(x.net_pnl_thb||0)}} ฿ (${{esc(x.net_pnl_pct||0)}}%)</b></span><span>TP / SL<b>${{esc(x.target_price||'—')}} / ${{esc(x.stop_loss||'—')}}</b></span></div><button data-edit="${{esc(x.ticker)}}">แก้ไข</button><button data-close="${{esc(x.ticker)}}">ปิด</button><button data-delete="${{esc(x.ticker)}}">ลบ</button></article>`).join('')||'<div class="empty">ยังไม่มีรายการ</div>';root.querySelectorAll('[data-edit]').forEach(b=>b.onclick=()=>edit(b.dataset.edit));root.querySelectorAll('[data-close]').forEach(b=>b.onclick=()=>closeTrade(b.dataset.close));root.querySelectorAll('[data-delete]').forEach(b=>b.onclick=()=>removeTrade(b.dataset.delete))}}
function persist(s){{saveLocal(s);syncGitHub(s)}}
function edit(ticker){{const s=state(),old=s.manual.find(x=>x.ticker===ticker)||{{}};const tickerValue=prompt('Ticker เช่น PRM.BK',old.ticker||'');if(!tickerValue)return;const entry=parseFloat(prompt('ราคาเข้าซื้อจริง',old.entry_price||''));if(!(entry>0))return alert('ราคาไม่ถูกต้อง');const budget=parseFloat(prompt('งบ (บาท)',old.budget_thb||5000))||5000;const target=parseFloat(prompt('TP (เว้นว่างได้)',old.target_price||''))||null;const stop=parseFloat(prompt('SL (เว้นว่างได้)',old.stop_loss||''))||null;const note=prompt('หมายเหตุ',old.note||'')||'';const item={{...old,ticker:tickerValue.toUpperCase().endsWith('.BK')?tickerValue.toUpperCase():tickerValue.toUpperCase()+'.BK',entry_price:entry,budget_thb:budget,target_price:target,stop_loss:stop,note,entry_date:old.entry_date||new Date().toISOString().slice(0,10)}};if(old.ticker)s.manual=s.manual.map(x=>x.ticker===ticker?item:x);else if(s.manual.length>=10)return alert('พอร์ตจริงครบ 10 ช่องแล้ว');else s.manual.push(item);persist(s)}}
function closeTrade(ticker){{const s=state(),item=s.manual.find(x=>x.ticker===ticker);if(!item)return;item.source='manual';item.closed_date=new Date().toISOString().slice(0,10);s.closed_history.push(item);s.manual=s.manual.filter(x=>x.ticker!==ticker);persist(s)}}
function removeTrade(ticker){{const s=state();s.manual=s.manual.filter(x=>x.ticker!==ticker);persist(s)}}
async function syncGitHub(s){{const token=localStorage.getItem('thaiStockGitHubPAT');if(!token)return;const status=document.getElementById('sync-status');try{{status.textContent='กำลัง sync…';const url=`https://api.github.com/repos/${{REPO}}/contents/${{FILE}}`;const get=await fetch(url,{{headers:{{Authorization:`Bearer ${{token}}`,Accept:'application/vnd.github+json'}}}});const old=get.ok?await get.json():null;const body=btoa(unescape(encodeURIComponent(JSON.stringify(s,null,2))));const put=await fetch(url,{{method:'PUT',headers:{{Authorization:`Bearer ${{token}}`,Accept:'application/vnd.github+json','Content-Type':'application/json'}},body:JSON.stringify({{message:'Update mobile watchlist',content:body,...(old?{{sha:old.sha}}:{{}})}})}});if(!put.ok)throw Error((await put.json()).message||put.status);status.textContent='บันทึก GitHub แล้ว'}}catch(e){{status.textContent='Sync ไม่สำเร็จ: '+e.message}}}}
document.querySelectorAll('.watch-tabs button').forEach(b=>b.onclick=()=>{{document.querySelectorAll('.watch-tabs button,.watch-panel').forEach(x=>x.classList.remove('active'));b.classList.add('active');document.getElementById(b.dataset.tab).classList.add('active')}});
document.getElementById('add-manual').onclick=()=>edit('');document.getElementById('github-settings').onclick=()=>{{const p=prompt('GitHub PAT (ต้องมี Contents: read/write เฉพาะ repo)',localStorage.getItem('thaiStockGitHubPAT')||'');if(p)localStorage.setItem('thaiStockGitHubPAT',p);else if(confirm('ลบ PAT ที่บันทึกไว้ออกจากเครื่องนี้?'))localStorage.removeItem('thaiStockGitHubPAT')}};
document.getElementById('copy-watchlist').onclick=async()=>{{const s=state();try{{await navigator.clipboard.writeText(JSON.stringify(s,null,2));document.getElementById('sync-status').textContent='คัดลอก watchlist.json แล้ว'}}catch(e){{prompt('คัดลอก JSON นี้ไปวางใน watchlist.json',JSON.stringify(s,null,2))}}}};
document.querySelectorAll('.move-manual').forEach(b=>b.onclick=()=>{{const item=JSON.parse(b.dataset.entry),s=state();if(s.manual.length>=10)return alert('พอร์ตจริงครบ 10 ช่องแล้ว');if(s.manual.some(x=>x.ticker===item.ticker))return alert('ticker นี้อยู่ในพอร์ตจริงแล้ว');const entry=parseFloat(prompt('กำหนดราคาเข้าพอร์ตจริง',item.entry_price));if(!(entry>0))return;s.manual.push({{ticker:item.ticker,entry_price:entry,budget_thb:5000,target_price:item.target_price,stop_loss:item.stop_loss,entry_date:new Date().toISOString().slice(0,10),note:'ย้ายจาก AI Auto'}});persist(s)}});
renderManual(state().manual);
document.getElementById('refresh-report').onclick=event=>{{const button=event.currentTarget;button.textContent='⟳ กำลังโหลด...';button.disabled=true;const url=new URL(window.location.href);url.searchParams.set('t',Date.now());window.location.replace(url.toString())}};
function clearTargeted(){{document.getElementById('targeted-results')?.remove();document.getElementById('quick-tickers').value='';document.getElementById('quick-status').textContent='กลับสู่รายงานหลักแล้ว';['thaiStockTargetedAnalysis','thaiStockTargeted','targetedAnalysis'].forEach(k=>localStorage.removeItem(k));const url=new URL(window.location.href);['ticker','tickers','timeframes','mode','targeted'].forEach(k=>url.searchParams.delete(k));url.searchParams.delete('t');history.replaceState(null,'',url.pathname+url.search+url.hash)}}
document.querySelectorAll('.close-targeted').forEach(button=>button.addEventListener('click',clearTargeted));
document.getElementById('quick-clear').onclick=()=>{{document.getElementById('quick-tickers').value='';document.getElementById('quick-tickers').focus()}};
document.getElementById('github-token-settings').onclick=async()=>{{let token=prompt('GitHub PAT ที่มีสิทธิ์ Actions: write สำหรับ workflow_dispatch',localStorage.getItem('thaiStockGitHubPAT')||'');if(token===null)return;token=token.trim();if(!token)return alert('กรุณาใส่ GitHub PAT');try{{const response=await fetch('https://api.github.com/user',{{headers:{{Authorization:`Bearer ${{token}}`,Accept:'application/vnd.github+json'}}}});if(!response.ok)throw Error(response.status===401?'Token ไม่ถูกต้อง (401 Bad credentials)':'ตรวจสอบ token ไม่ผ่าน ('+response.status+')');localStorage.setItem('thaiStockGitHubPAT',token);alert('บันทึกและตรวจสอบ Token แล้ว')}}catch(error){{alert(error.message)}}}};
function quickValues(){{const tickers=document.getElementById('quick-tickers').value.trim().toUpperCase().replace(/[^A-Z0-9&._,-]/g,'').split(',').filter(Boolean);const frames=[...document.querySelectorAll('input[name="quick-frame"]:checked')].map(x=>x.value);return {{tickers,frames}}}}
function quickCommand(){{const v=quickValues();return `python app.py --tickers ${{v.tickers.join(',')}} --timeframes ${{v.frames.join(',')}}`}}
document.getElementById('quick-copy').onclick=async()=>{{try{{await navigator.clipboard.writeText(quickCommand());document.getElementById('quick-status').textContent='คัดลอกคำสั่งแล้ว'}}catch(e){{prompt('คัดลอกคำสั่งนี้',quickCommand())}}}};
document.getElementById('quick-run').onclick=async()=>{{const status=document.getElementById('quick-status'),v=quickValues();if(!v.tickers.length||!v.frames.length)return status.textContent='กรอก ticker และเลือก timeframe อย่างน้อยหนึ่งรายการ';let token=localStorage.getItem('thaiStockGitHubPAT');if(!token){{token=prompt('GitHub PAT ต้องมีสิทธิ์ Actions: write');if(!token)return;localStorage.setItem('thaiStockGitHubPAT',token)}}status.textContent='กำลังส่งคำสั่ง... รอประมาณ 30-45 วินาทีแล้วกดรีเฟรช';try{{const response=await fetch('https://api.github.com/repos/rojbmp-create/thai-stock-ai-screener/actions/workflows/daily_scan.yml/dispatches',{{method:'POST',headers:{{Authorization:`Bearer ${{token}}`,Accept:'application/vnd.github+json','Content-Type':'application/json','X-GitHub-Api-Version':'2022-11-28'}},body:JSON.stringify({{ref:'main',inputs:{{tickers:v.tickers.join(','),timeframes:v.frames.join(',')}}}})}});if(response.status===401)throw Error('Token ไม่ถูกต้อง (401 Bad credentials) — กด 🔑 ตั้งค่า Token เพื่อบันทึกใหม่');if(response.status===403)throw Error('Token ไม่มีสิทธิ์ Actions: write หรือ repo access');if(response.status!==204)throw Error(`${{response.status}} ${{await response.text()}}`);status.textContent='ส่งงานแล้ว — รอประมาณ 30-45 วินาที แล้วกด 🔄 รีเฟรช'}}catch(e){{status.textContent='ส่ง workflow ไม่สำเร็จ: '+e.message}}}};
</script></body></html>"""
    output_path.write_text(html_doc, encoding="utf-8")
    logger.info("Generated HTML dashboard: %s", output_path)
    PUBLIC_DIR.mkdir(parents=True, exist_ok=True)
    firebase_index = PUBLIC_DIR / "index.html"
    firebase_index.write_text(html_doc, encoding="utf-8")
    logger.info("Copied mobile report for Firebase Hosting: %s", firebase_index)
    return output_path


def send_telegram_alert(top_stocks: list[dict[str, Any]]) -> bool:
    load_dotenv(BASE_DIR / ".env")
    token, chat_id = os.getenv("TELEGRAM_BOT_TOKEN", "").strip(), os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        logger.info("Telegram is not configured; skipping alert")
        return False
    date = datetime.now().strftime("%Y-%m-%d")
    lines = [f"Thai Stock AI Screener — Top {len(top_stocks)} ({date})"]
    for i, stock in enumerate(top_stocks, 1):
        confluence = " [CONFLUENCE]" if stock.get("is_daily_trend_match") else ""
        lines.append(f"{i}. {stock.get('symbol')} | {stock.get('decision','WAIT')} | Trend {stock.get('trend_strength_score','N/A')} | EntryQ {stock.get('entry_quality_score','N/A')} | R/R {stock.get('risk_reward_ratio','N/A')} | Confidence {stock.get('confidence_pct')}%")
    web_report_url = os.getenv("WEB_REPORT_URL", "").strip()
    if web_report_url:
        lines.append(f'<a href="{_safe(web_report_url)}">เปิดรายงานพร้อมกราฟ 1W/1D บนมือถือ</a>')
    message = "\n".join(lines)[:3900]
    try:
        response = requests.post(f"https://api.telegram.org/bot{token}/sendMessage", json={"chat_id": chat_id, "text": message, "parse_mode": "HTML", "disable_web_page_preview": False}, timeout=15)
        response.raise_for_status()
        return True
    except Exception as exc:
        logger.warning("Telegram alert failed: %s", exc)
        return False


def notify_results(top_stocks: list[dict[str, Any]], total_screened: int = 0, open_browser: bool = True,
                   daily_trends: list[dict[str, Any]] | None = None,
                   radar_headlines: list[dict[str, Any]] | None = None,
                   watchlist: dict[str, Any] | None = None,
                   targeted_analysis: list[dict[str, Any]] | None = None) -> Path:
    path = generate_html_report(top_stocks, total_screened, daily_trends, radar_headlines, watchlist, targeted_analysis)
    if open_browser:
        try:
            webbrowser.open(path.resolve().as_uri())
        except Exception as exc:
            logger.warning("Could not open report in browser: %s", exc)
    send_telegram_alert(top_stocks)
    return path
