"""Main entrypoint for the Thai Stock AI Screener dual-engine daily pipeline."""
from __future__ import annotations
import argparse
import ast
import logging
import json
import socket
import sys
from datetime import datetime
from pathlib import Path
import pandas as pd
from analyzer import analyze_candidates
from backtester import run_backtest
from daily_trend_radar import get_radar_tickers, run_daily_trend_radar
from news_fetcher import fetch_stock_news_bundle
from notifier import notify_results
from screener import (CUSTOM_TIMEFRAME_SPECS, analyze_wave_state, compute_indicators, detect_candlestick_patterns,
                      detect_reversal_summary,
                      download_latest_prices, evaluate_specific_tickers, extract_zigzag_pivots,
                      fetch_custom_timeframe_data, normalize_custom_ticker,
                      render_custom_timeframe_chart, screen_stocks, estimate_wave_probabilities)
from stock_list import ensure_stock_list, load_stock_symbols
from decision_engine import evaluate_decision

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR, CHARTS_DIR, OUTPUT_DIR = BASE_DIR / "data", BASE_DIR / "charts", BASE_DIR / "output"
TOP10_CSV_PATH = OUTPUT_DIR / "top10_today.csv"
WATCHLIST_PATH = BASE_DIR / "watchlist.json"
MAX_GEMINI_CANDIDATES = 15
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("app")


def check_internet_connectivity(timeout: float = 5.0) -> bool:
    for host, port in (("8.8.8.8", 53), ("1.1.1.1", 53), ("query1.finance.yahoo.com", 443)):
        try:
            with socket.create_connection((host, port), timeout=timeout):
                return True
        except OSError:
            continue
    return False


def _candidate_priority(item: dict) -> tuple:
    setup = str(item.get("setup_type", ""))
    setup_quality = 2 if "Silent_Accumulation" in setup else 1 if "Breakout" in setup or "Pullback" in setup else 0
    v5 = evaluate_decision(item)
    item.update(v5)
    wave_setup = 2 if "Wave_Pullback_Entry" in setup else 1 if "Early_Breakout" in setup else 0
    extension_penalty = 1 if item.get("overextended") else 0
    return (-extension_penalty, wave_setup, float(item.get("float_absorption_pct") or 0), float(v5.get("ranking_score", 0)), float(v5.get("trend_strength_score", 0)), float(v5.get("entry_quality_score", 0)), bool(item.get("is_daily_trend_match")), setup_quality)


def _load_watchlist() -> dict:
    if not WATCHLIST_PATH.exists():
        return {"manual": [], "ai_auto": [], "closed_history": []}
    try:
        data = json.loads(WATCHLIST_PATH.read_text(encoding="utf-8"))
        return {"manual": data.get("manual", [])[:10], "ai_auto": data.get("ai_auto", [])[:10],
                "closed_history": data.get("closed_history", [])}
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("Could not read watchlist.json; starting with empty lists: %s", exc)
        return {"manual": [], "ai_auto": [], "closed_history": []}


def _update_ai_watchlist(watchlist: dict, top_stocks: list[dict]) -> None:
    tracked = {str(x.get("ticker", "")).upper() for x in watchlist["ai_auto"]}
    for stock in top_stocks:
        ticker = str(stock.get("symbol", "")).upper()
        if not ticker or ticker in tracked or len(watchlist["ai_auto"]) >= 10:
            continue
        entry = float(stock.get("current_price", stock.get("close", 0)) or 0)
        if entry <= 0:
            continue
        watchlist["ai_auto"].append({
            "ticker": ticker, "entry_price": entry, "budget_thb": 5000,
            "target_price": stock.get("validated_take_profit", stock.get("wave_target_price")),
            "stop_loss": stock.get("validated_stop_loss", stock.get("invalidation_level")),
            "entry_date": datetime.now().astimezone().date().isoformat(),
            "note": "AI screener paper trade", "signal_date": datetime.now().astimezone().date().isoformat(),
        })
        tracked.add(ticker)


def _refresh_watchlist_prices(watchlist: dict, only_tickers: set[str] | None = None) -> dict:
    for key in ("manual", "ai_auto"):
        watchlist[key] = [x for x in watchlist.get(key, []) if isinstance(x, dict) and x.get("ticker")][:10]
    symbols = [x["ticker"] for key in ("manual", "ai_auto") for x in watchlist[key]
               if only_tickers is None or str(x["ticker"]).upper() in only_tickers]
    prices = download_latest_prices(symbols)
    commission = 0.0034
    for key in ("manual", "ai_auto"):
        for item in watchlist[key]:
            price = prices.get(str(item["ticker"]).upper(), {})
            latest = float(price.get("latest_close", item.get("latest_close", item.get("entry_price", 0))) or 0)
            entry = float(item.get("entry_price", 0) or 0)
            budget = float(item.get("budget_thb", 5000) or 5000)
            shares = int(budget // entry) if entry > 0 else 0
            capital = shares * entry
            gross = shares * (latest - entry)
            fee = capital * commission
            item.update({"latest_close": latest, "daily_change_pct": float(price.get("daily_change_pct", 0)),
                         "shares": shares, "net_pnl_thb": round(gross - fee, 2),
                         "net_pnl_pct": round((gross - fee) / capital * 100, 2) if capital else 0.0})
            target, stop = float(item.get("target_price") or 0), float(item.get("stop_loss") or 0)
            item["status"] = "🎯 Hit TP" if target and latest >= target else "🛑 Hit SL" if stop and latest <= stop else "⚠️ Near SL" if stop and latest <= stop * 1.03 else "🟢 Holding"
    WATCHLIST_PATH.write_text(json.dumps(watchlist, ensure_ascii=False, indent=2), encoding="utf-8")
    return watchlist


def _read_previous_top10() -> list[dict]:
    if not TOP10_CSV_PATH.exists():
        return []
    try:
        rows = pd.read_csv(TOP10_CSV_PATH).sort_values("rank").to_dict("records")
    except Exception as exc:
        logger.warning("Could not preserve previous Top 10 report data: %s", exc)
        return []
    list_fields = {"zigzag_1w", "zigzag_1d", "decision_reasons", "false_breakout_warnings", "accumulation_reasons", "missing_data", "news_headlines", "matched_daily_trends"}
    dict_fields = {"candlestick_patterns", "wave_probability_1w", "wave_probability_1d", "accumulation_components", "suggested_entry_zone", "wave_state_1d", "wave_state_1w"}
    list_fields.add("reversal_summary")
    for row in rows:
        for key in list_fields | dict_fields:
            value = row.get(key)
            if isinstance(value, str) and value.strip():
                try:
                    row[key] = ast.literal_eval(value)
                except (ValueError, SyntaxError):
                    pass
    return rows


def run_targeted_analysis(tickers: list[str], timeframes: list[str], open_browser: bool = False) -> None:
    normalized_tickers = list(dict.fromkeys(normalize_custom_ticker(t) for t in tickers if t.strip()))
    normalized_frames = list(dict.fromkeys(t.strip().lower() for t in timeframes if t.strip()))
    if not normalized_tickers:
        raise ValueError("Provide at least one ticker")
    if not normalized_frames or any(tf not in CUSTOM_TIMEFRAME_SPECS for tf in normalized_frames):
        raise ValueError(f"Choose timeframes from: {', '.join(CUSTOM_TIMEFRAME_SPECS)}")

    results = []
    for ticker in normalized_tickers:
        for timeframe in normalized_frames:
            logger.info("Targeted analysis: %s %s", ticker, timeframe)
            raw = fetch_custom_timeframe_data(ticker, timeframe)
            if raw.empty or len(raw) < 10:
                logger.warning("Insufficient bars for %s %s", ticker, timeframe)
                results.append({"ticker": ticker, "timeframe": timeframe, "bar_count": len(raw), "chart_path": ""})
                continue
            frame = compute_indicators(raw)
            threshold = 5.0 if timeframe == "1wk" else 3.0
            pivots = extract_zigzag_pivots(frame, threshold)
            wave_state = analyze_wave_state(frame, threshold, pivots)
            reversal_summary = detect_reversal_summary(frame, wave_state)
            wave_state["reversal_summary"] = reversal_summary
            patterns = detect_candlestick_patterns(frame)
            probs = estimate_wave_probabilities(frame, threshold)
            chart = render_custom_timeframe_chart(ticker, timeframe, frame, wave_state=wave_state,
                                                  reversal_summary=reversal_summary)
            close = float(frame.Close.iloc[-1])
            prev = float(frame.Close.iloc[-2]) if len(frame) > 1 else close
            results.append({"ticker": ticker, "timeframe": timeframe, "latest_close": round(close, 2),
                            "change_pct": round((close / prev - 1) * 100, 2) if prev else 0,
                            "bar_count": len(frame), "candlestick_patterns": patterns,
                            "wave_probability": probs, "pivot_summary": wave_state.get("summary", "ข้อมูล pivot ไม่พอ"),
                            "wave_state": wave_state, "reversal_summary": reversal_summary,
                            "chart_path": str(chart)})

    watchlist = _load_watchlist()
    watchlist = _refresh_watchlist_prices(watchlist, set(normalized_tickers))
    report = notify_results(_read_previous_top10(), total_screened=0, open_browser=open_browser,
                            watchlist=watchlist, targeted_analysis=results)
    logger.info("Targeted analysis complete. Report: %s", report)


def run_daily_pipeline(refresh_stocks: bool = False, open_browser: bool = True) -> None:
    """Run top-down radar first, then full-market bottom-up scan, news synthesis and report."""
    logger.info("=== Starting Thai Stock AI Screener Dual-Engine Pipeline ===")
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    logger.info("Step 1/5: Daily Top-Down Trend Radar")
    try:
        radar = run_daily_trend_radar(max_headlines=25)
    except Exception as exc:
        logger.warning("Daily Trend Radar failed; continuing with neutral catalyst baseline: %s", exc)
        radar = {
            "generated_at": datetime.now().astimezone().isoformat(),
            "headlines": [],
            "themes": [],
            "error": str(exc),
            "catalyst_baseline": "Neutral",
        }
    themes = radar.get("themes", [])
    radar_tickers = get_radar_tickers(radar)
    logger.info("Radar found %d headlines, %d hot themes and %d beneficiary tickers", len(radar.get("headlines", [])), len(themes), len(radar_tickers))

    logger.info("Step 2/5: Load and screen full SET/mai market")
    ensure_stock_list(force_refresh=refresh_stocks)
    tickers = load_stock_symbols()
    if not tickers:
        raise RuntimeError("No SET/mai tickers loaded from data/thai_stocks.csv")
    logger.info("Loaded %d SET/mai symbols from %s; starting full-market Stage 1 scan", len(tickers), DATA_DIR / "thai_stocks.csv")
    screened = screen_stocks(tickers=tickers, render_charts=True)
    logger.info("Stage 1 qualifying candidates: %d / %d full-market tickers", len(screened), len(tickers))

    logger.info("Step 3/5: Evaluate radar-mapped tickers regardless of Stage-1 trigger")
    radar_candidates = evaluate_specific_tickers(radar_tickers, render_charts=True) if radar_tickers else []
    merged: dict[str, dict] = {x["symbol"]: x for x in screened}
    for item in radar_candidates:
        merged.setdefault(item["symbol"], item)
    candidates = list(merged.values())
    for candidate in candidates:
        candidate["is_daily_trend_match"] = candidate["symbol"] in radar_tickers
    # V5 pre-ranking favours trend and executable entry quality before the limited AI synthesis.
    candidates.sort(key=_candidate_priority, reverse=True)
    selected = candidates[:MAX_GEMINI_CANDIDATES]
    logger.info("Merged %d unique candidates (%d technical + %d radar-only); analyzing at most %d", len(candidates), len(screened), len(radar_candidates), MAX_GEMINI_CANDIDATES)

    logger.info("Step 4/5: Fetch company and sector news, then Gemini synthesis")
    candidates_with_news = []
    for idx, candidate in enumerate(selected, 1):
        logger.info("Fetching 7-day news %d/%d: %s", idx, len(selected), candidate["symbol"])
        bundle = fetch_stock_news_bundle(candidate["symbol"], days=7, max_items=5)
        candidates_with_news.append((candidate, bundle))
    try:
        top10 = analyze_candidates(candidates_with_news, top_n=10, daily_trends=themes, max_candidates=MAX_GEMINI_CANDIDATES)
    except RuntimeError as exc:
        logger.error("AI analysis unavailable: %s", exc)
        top10 = []

    watchlist = _load_watchlist()
    _update_ai_watchlist(watchlist, top10)
    watchlist = _refresh_watchlist_prices(watchlist)
    if top10:
        tracked_ai = {str(x.get("ticker", "")).upper() for x in watchlist["ai_auto"]}
        for stock in top10:
            if str(stock.get("symbol", "")).upper() in tracked_ai:
                stock["already_ai_tracked"] = True

    csv_rows = []
    for rank, item in enumerate(top10, 1):
        row = {k: v for k, v in item.items() if k not in ("news_headlines", "matched_daily_trends")}
        row["rank"] = rank
        row["news_headlines"] = " | ".join(item.get("news_headlines", []))
        row["matched_daily_trends"] = " | ".join(item.get("matched_daily_trends", []))
        csv_rows.append(row)
    pd.DataFrame(csv_rows).to_csv(TOP10_CSV_PATH, index=False, encoding="utf-8-sig")
    logger.info("Saved Top 10 CSV: %s", TOP10_CSV_PATH)

    logger.info("Step 5/5: Generate and open HTML dashboard")
    report = notify_results(top10, total_screened=len(screened), open_browser=open_browser,
                            daily_trends=themes, radar_headlines=radar.get("headlines", []), watchlist=watchlist,
                            targeted_analysis=None)
    logger.info("Dual-Engine pipeline complete. Report: %s", report)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Thai Stock AI Screener — SET/mai Dual-Engine Analyst")
    parser.add_argument("--backtest", action="store_true", help="Run historical backtest instead of daily screening")
    parser.add_argument("--refresh-stocks", action="store_true", help="Force refresh SET/mai stock-list cache")
    parser.add_argument("--no-browser", action="store_true", help="Generate report without opening browser")
    parser.add_argument("--tickers", help="Comma-separated tickers, e.g. ITC,PRM")
    parser.add_argument("--timeframes", default="15m,1h,1d", help="Comma-separated timeframes: 15m,30m,1h,4h,1d,1wk")
    return parser.parse_args()


def main() -> int:
    for directory in (DATA_DIR, CHARTS_DIR, OUTPUT_DIR):
        directory.mkdir(parents=True, exist_ok=True)
    args = parse_args()
    if not check_internet_connectivity():
        logger.error("No internet connectivity detected")
        return 1
    try:
        if args.tickers:
            run_targeted_analysis(args.tickers.split(","), args.timeframes.split(","), open_browser=not args.no_browser)
        elif args.backtest:
            ensure_stock_list(force_refresh=args.refresh_stocks)
            run_backtest()
        else:
            run_daily_pipeline(refresh_stocks=args.refresh_stocks, open_browser=not args.no_browser)
        return 0
    except KeyboardInterrupt:
        logger.info("Interrupted by user")
        return 130
    except Exception as exc:
        logger.exception("Fatal pipeline error: %s", exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
