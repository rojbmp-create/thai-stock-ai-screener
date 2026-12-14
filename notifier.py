"""Responsive HTML dashboard and optional Telegram notification."""
from __future__ import annotations
import base64
import html
import logging
import math
import os
import webbrowser
from datetime import datetime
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


def generate_html_report(top_stocks: list[dict[str, Any]], total_screened: int = 0,
                         daily_trends: list[dict[str, Any]] | None = None,
                         radar_headlines: list[dict[str, Any]] | None = None,
                         output_path: Path = REPORT_HTML_PATH) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    generated = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")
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
        wave_cls = "wave-buy" if wave_signal == "BUY_WAVE_START" else "wave-avoid" if wave_signal == "AVOID_WAVE_END" else "wave-wait"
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
        <div class="wave-banner {wave_cls}"><b>{_safe(wave_signal)}</b><span>{_safe(stock.get('elliott_wave_position','ยังไม่มีผลนับคลื่น'))}</span></div>
        <div class="wave-prob-grid">{wave_probability_panel('ความน่าจะเป็นคลื่น 1W',wave_prob_1w)}{wave_probability_panel('ความน่าจะเป็นคลื่น 1D',wave_prob_1d)}</div><p class="prob-note">เปอร์เซ็นต์เป็นน้ำหนักจากกฎทางเทคนิคและ ZigZag เพื่อเปรียบเทียบ 3 สถานการณ์ ไม่ใช่ความน่าจะเป็นทางสถิติหรือการรับประกันทิศทาง</p>
        <div class="metrics"><div><small>Current Price</small><b>{fmt('current_price')} ฿</b></div><div><small>Float Absorption (proxy)</small><b>{absorption_text}</b><small>{_safe(stock.get('float_source','Unavailable'))}</small></div>
        <div><small>Breakout Confirmation</small><b>{_safe(stock.get('breakout_confirmation_status','N/A'))}</b></div><div><small>Risk / Reward</small><b>{fmt('risk_reward_ratio',2)} : 1</b></div></div>
        <div class="trade-levels"><div><small>Suggested Entry Zone</small><b>{entry_zone_text}</b></div><div><small>Validated Stop Loss</small><b class="negative">{fmt('validated_stop_loss')} ฿</b><small>Risk {fmt('stop_loss_distance_pct')}%</small></div><div><small>Take Profit</small><b class="positive">{fmt('validated_take_profit')} ฿</b><small>Potential {fmt('take_profit_potential_pct')}%</small></div></div>
        <div class="position-sizing"><div><small>จำนวนหุ้นที่ซื้อ (Shares / Lots)</small><b>{fmt('shares_to_buy',0)} หุ้น / {fmt('board_lots',0)} lot</b><small>{_safe(stock.get('position_sizing_note',''))}</small></div><div><small>เงินลงทุนจริง (บาท)</small><b>{fmt('actual_capital_used')} ฿</b><small>งบต่อสถานะ {fmt('allocated_budget_thb')} ฿</small></div><div><small>กำไรสุทธิเป้าหมาย (บาท)</small><b class="positive">{fmt('projected_net_profit_thb')} ฿</b><small>หักค่าธรรมเนียมไป-กลับ 0.35%</small></div><div><small>ความเสี่ยงสูงสุด (บาท)</small><b class="negative">{fmt('max_risk_thb')} ฿</b><small>เมื่อถึง Invalidation {fmt('invalidation_level')} ฿</small></div></div>
        <div class="metrics"><div><small>Distance from EMA10</small><b>{fmt('ema10_distance_pct')}%</b></div><div><small>Distance from EMA20</small><b>{fmt('ema20_distance_pct')}%</b></div><div><small>Distance from Resistance</small><b>{fmt('resistance_distance_pct')}%</b></div><div><small>AI Fundamental Data</small><b>{_safe(stock.get('fundamental_data_source','N/A'))}</b></div></div>
        <div class="notice"><b>ทำไมระบบให้ {decision}</b><ul>{reasons_html}</ul></div>
        <div class="notice warning"><b>False Breakout / Data Warnings</b><ul>{warnings_html}</ul><p>Data coverage: {fmt('data_quality_coverage_pct',1)}% | Missing: {missing_html}</p></div>
        <div class="wave-levels"><div><small>Invalidation Level (จุดยอมแพ้)</small><b class="negative">{fmt('invalidation_level')} ฿</b></div><div><small>Wave Target (เป้าหมายคลื่นถัดไป)</small><b class="positive">{fmt('wave_target_price')} ฿</b></div><div><small>กำไรสุทธิคาดการณ์คลื่น (10,000 ฿)</small><b>{fmt('expected_net_profit_thb')} ฿</b></div></div>
        <div class="notice"><b>Candlestick Signal</b><p>{_safe(stock.get('candlestick_signal_th','ไม่มีรูปแบบแท่งเทียนที่ยืนยัน'))}</p></div>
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
:root{{--mobile-card-gap:12px}}.hero{{position:sticky;top:0;z-index:50;background:rgba(19,41,69,.98);backdrop-filter:blur(12px)}}body{{overflow-x:hidden}}.chart-details{{min-width:0;background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:8px}}.chart-details summary{{min-height:46px;display:flex;align-items:center;padding:8px 12px;cursor:pointer;touch-action:manipulation;color:var(--cyan);font-weight:700;font-size:16px}}.chart-details .chart{{display:block;width:100%;max-width:100%;height:auto}}@media(max-width:768px){{body{{padding:10px;font-size:16px}}.wrap{{width:100%;max-width:100%}}.hero{{padding:12px;margin-bottom:10px}}h1{{font-size:20px;line-height:1.3}}.sub{{font-size:12px}}.portfolio-banner{{padding:9px;gap:7px;margin:8px 0}}.portfolio-banner>div{{flex:1 1 125px}}.portfolio-banner b{{font-size:15px}}.stock-card{{padding:12px;margin:12px 0}}.stock-head{{align-items:flex-start}}.stock-head h2{{font-size:19px}}.score{{text-align:left;justify-items:start}}.score-grid,.metrics,.trade-levels,.wave-levels,.position-sizing,.wave-prob-grid,.stats,.trend-grid,.stock-content,.chart-pair{{grid-template-columns:1fr!important}}.chart-pair .analysis{{grid-column:auto}}.chart-details{{padding:5px}}.chart-details[open] .chart{{margin-top:6px}}.chart{{width:100%;height:auto}}.decision{{font-size:20px}}.wave-banner{{align-items:flex-start;flex-direction:column;font-size:16px}}.metrics>div,.trade-levels>div,.position-sizing>div{{min-width:0;overflow-wrap:anywhere}}.rss-details li{{overflow-wrap:anywhere}}}}
:root{{--wave-buy:#143d34;--wave-wait:#493b20;--wave-avoid:#48242b}}.portfolio-banner{{padding:16px 20px;border:1px solid #2b785d;border-radius:14px;background:linear-gradient(110deg,#10362f,#14283b);margin:0 0 22px;display:flex;justify-content:space-between;gap:14px;flex-wrap:wrap}}.portfolio-banner b{{color:var(--green);font-size:20px}}.portfolio-banner span{{color:var(--muted)}}.position-sizing{{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:9px;margin:15px 0}}.position-sizing>div{{background:#183149;border:1px solid #29425d;padding:12px;border-radius:10px}}.position-sizing small{{display:block;color:var(--muted)}}.position-sizing b{{font-size:18px}}.wave-banner{{display:flex;gap:14px;align-items:center;border-radius:10px;padding:12px 16px;margin:14px 0;font-size:17px}}.wave-buy{{background:var(--wave-buy);color:var(--green)}}.wave-wait{{background:var(--wave-wait);color:var(--amber)}}.wave-avoid{{background:var(--wave-avoid);color:var(--red)}}.wave-levels{{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:9px;margin:15px 0}}.wave-levels>div,.wave-prob,.wave-prob-empty{{background:var(--panel2);padding:12px;border-radius:10px}}.wave-levels small{{display:block;color:var(--muted)}}.wave-prob-grid{{display:grid;grid-template-columns:1fr 1fr;gap:10px}}.prob-row{{display:grid;grid-template-columns:1fr auto;gap:3px 10px;margin-top:8px;font-size:13px}}.prob-track{{grid-column:1/-1;height:7px;border-radius:99px;background:#28384c;overflow:hidden}}.prob-track i{{display:block;height:100%;border-radius:99px}}.prob-note{{font-size:11px;color:var(--muted)}}.wave-prob-empty p{{margin:5px 0;color:var(--muted)}}.chart-pair{{grid-template-columns:1fr 1fr!important}}.chart-pair .analysis{{grid-column:1/-1}}@media(max-width:850px){{.chart-pair,.wave-prob-grid{{grid-template-columns:1fr!important}}}}
:root{{--bg:#08111f;--panel:#111e30;--panel2:#17263b;--line:#293c56;--text:#e7eef8;--muted:#9cafc7;--cyan:#57c7ee;--green:#35d39a;--red:#ff737d;--amber:#f5bd59}}
*{{box-sizing:border-box}}body{{margin:0;padding:24px;background:var(--bg);color:var(--text);font:15px/1.65 "Segoe UI",Tahoma,"Noto Sans Thai",sans-serif}}.wrap{{max-width:1440px;margin:auto}}.hero{{padding:26px;border:1px solid var(--line);border-radius:18px;background:linear-gradient(120deg,#132945,#101b2c);margin-bottom:22px}}h1{{margin:0;font-size:26px}}.sub,small{{color:var(--muted)}}.stats{{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin:18px 0 28px}}.stat,.trend-card,.stock-card{{background:var(--panel);border:1px solid var(--line);border-radius:15px;padding:18px}}.stat small,.metrics small,.trade-levels small{{display:block;color:var(--muted)}}.stat b{{font-size:24px}}h2{{display:inline-block;margin:0 10px 0 0;font-size:22px}}h3{{margin:0 0 8px;color:var(--cyan);font-size:16px}}.section-title{{font-size:22px;margin:30px 0 14px}}.trend-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:12px}}.trend-head,.stock-head{{display:flex;justify-content:space-between;gap:12px;align-items:center;flex-wrap:wrap}}.impact,.badge,.forecast{{display:inline-block;border-radius:99px;padding:3px 10px;font-size:12px;font-weight:700}}.positive{{color:var(--green)}}.negative{{color:var(--red)}}.mixed{{color:var(--amber)}}.impact.positive{{background:#143d34}}.impact.negative{{background:#48242b}}.impact.mixed{{background:#493b20}}.ticker-line{{color:var(--cyan);margin:8px 0}}.mechanism{{color:#d5e0ee}}.rss-details{{margin:14px 0 26px;background:var(--panel);padding:14px;border-radius:12px;color:var(--muted)}}.stock-card{{margin:16px 0 22px;padding:20px}}.rank{{display:inline-grid;place-items:center;background:var(--cyan);color:#071321;font-weight:900;border-radius:9px;width:34px;height:30px;margin-right:8px}}.badge{{margin-right:5px}}.confluence{{background:#553d11;color:#ffe09a;border:1px solid #a77b22}}.setup{{background:#18364b;color:#8edfff}}.score{{text-align:right;display:grid;justify-items:end}}.score strong{{font-size:25px;color:var(--cyan)}}.score small{{font-size:11px}}.forecast{{margin-top:4px;background:var(--panel2)}}.metrics,.trade-levels,.score-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:9px;margin:15px 0}}.score-grid>div{{background:#1c3048;padding:10px 12px;border-radius:10px}}.score-grid small{{display:block;color:var(--muted)}}.score-grid b{{font-size:17px}}.decision{{font-size:24px;font-weight:900;padding:4px 12px;border-radius:8px}}.decision-buy{{color:#071c14;background:var(--green)}}.decision-wait{{color:#211806;background:var(--amber)}}.decision-avoid{{color:#25090c;background:var(--red)}}.notice{{background:var(--panel2);border-left:3px solid var(--cyan);padding:10px 14px;border-radius:8px;margin:10px 0}}.notice ul{{margin:5px 0;padding-left:20px}}.notice.warning{{border-left-color:var(--amber)}}.metrics>div,.trade-levels>div{{background:var(--panel2);padding:10px 12px;border-radius:10px}}.metrics b,.trade-levels b{{font-size:17px}}.stock-content{{display:grid;grid-template-columns:minmax(0,1.35fr) minmax(280px,1fr);gap:18px;align-items:start}}.chart{{width:100%;border-radius:10px;background:white}}.analysis p{{margin:0 0 13px;color:#d4deeb}}.analysis ul{{padding-left:18px;color:var(--muted);font-size:13px}}.chart-empty,.empty{{padding:28px;text-align:center;border:1px dashed var(--line);border-radius:12px;color:var(--muted)}}footer{{color:var(--muted);font-size:12px;margin:30px 0}}@media(max-width:850px){{body{{padding:12px}}.stock-content{{grid-template-columns:1fr}}.hero{{padding:18px}}}}
</style></head><body><div class="wrap"><section class="hero"><h1>Thai Stock AI Screener — Smart Stock Decision Engine V5</h1><div class="sub">Dual-Engine + Breakout Confirmation + Accumulation + Entry Quality | Generated: {generated}</div><div class="portfolio-banner"><div><span>พอร์ตปัจจุบัน</span><br><b>{PORTFOLIO_SIZE_THB:,.2f} ฿</b></div><div><span>งบต่อสถานะ ({MAX_POSITIONS} positions)</span><br><b>{ALLOCATED_BUDGET_THB:,.2f} ฿</b></div><div><span>Board lot SET</span><br><b>100 หุ้น / lot</b></div></div></section>
<h2 class="section-title">Daily Hot Trends &amp; Beneficiary Stocks — กระแสข่าวเด่นประจำวัน</h2><section class="trend-grid">{''.join(trend_cards)}</section>{headlines_block}
<div class="stats"><div class="stat"><small>หุ้นที่ผ่าน Technical Stage 1</small><b>{total_screened}</b></div><div class="stat"><small>Daily Hot Trends</small><b>{len(trends)}</b></div><div class="stat"><small>AI Ranked Stocks</small><b>{len(top_stocks)}</b></div><div class="stat"><small>Confluence Picks</small><b>{sum(bool(x.get('is_daily_trend_match')) for x in top_stocks)}</b></div></div>
{''.join(stock_sections)}<footer>ข้อมูลเพื่อประกอบการศึกษา ไม่ใช่คำแนะนำการลงทุนโดยตรง | ราคาและข่าวอ้างอิงข้อมูลที่ดึงได้ ณ เวลาสร้างรายงาน | ผลตอบแทนคาดการณ์ไม่รับประกัน</footer></div></body></html>"""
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
                   radar_headlines: list[dict[str, Any]] | None = None) -> Path:
    path = generate_html_report(top_stocks, total_screened, daily_trends, radar_headlines)
    if open_browser:
        try:
            webbrowser.open(path.resolve().as_uri())
        except Exception as exc:
            logger.warning("Could not open report in browser: %s", exc)
    send_telegram_alert(top_stocks)
    return path
