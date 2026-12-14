"""
backtester.py
-------------
Historical Backtester for the Stage 1 SET/mai strategy (ATR% >= 2.0%, Breakout & Pullback)
over the past 180 calendar days.

Trade Rules:
- Enter at next trading day's Open price after a signal triggers.
- Stop Loss: entry_price - (1.0 * ATR14), capped at max -3.5% risk (checked against intraday Low).
- Take Profit: entry_price + (1.5 * ATR14) above entry price (checked against intraday High).
- Time Stop: Exit at Day 3's Close if neither SL nor TP is hit by Day 3.
- Deduct 0.35% round-trip commission per trade.
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Optional

import numpy as np
import pandas as pd

from screener import (
    MAX_WORKERS,
    MIN_TRADING_DAYS,
    compute_indicators,
    download_stock_data,
    evaluate_stage1_at_index,
)
from stock_list import load_stock_symbols

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = BASE_DIR / "output"
BACKTEST_CSV_PATH = OUTPUT_DIR / "backtest_results.csv"

LOOKBACK_CALENDAR_DAYS = 180
ATR_SL_MULTIPLIER = 1.0      # 1.0 * ATR14
MAX_STOP_LOSS_PCT = 0.035    # capped at max -3.5% risk
ATR_TP_MULTIPLIER = 1.5      # +1.5 * ATR14 (1.5:1 R:R)
MAX_HOLD_DAYS = 3            # Day 1, Day 2, Day 3
ROUND_TRIP_COMMISSION = 0.0035  # 0.35%
INITIAL_CAPITAL_THB = 10_000.0


def _simulate_symbol(symbol: str, cutoff_date: pd.Timestamp) -> list[dict[str, Any]]:
    """Download 2y data (for EMA200 warmup) and simulate Stage 1 trades over last 180 days."""
    df = download_stock_data(symbol, period="2y")
    if df.empty or len(df) < MIN_TRADING_DAYS + 10:
        return []

    df_ind = compute_indicators(df)
    trades: list[dict[str, Any]] = []
    n = len(df_ind)
    idx = MIN_TRADING_DAYS - 1

    while idx < n - MAX_HOLD_DAYS:
        signal_date = df_ind.index[idx]
        if signal_date < cutoff_date:
            idx += 1
            continue

        signal_info = evaluate_stage1_at_index(df_ind, idx)
        if signal_info is None:
            idx += 1
            continue

        entry_idx = idx + 1
        entry_price = float(df_ind["Open"].iloc[entry_idx])
        if np.isnan(entry_price) or entry_price <= 0:
            idx += 1
            continue

        atr14 = float(signal_info["atr14_thb"])
        stop_loss = max(
            entry_price - (ATR_SL_MULTIPLIER * atr14),
            entry_price * (1.0 - MAX_STOP_LOSS_PCT),
        )
        take_profit = entry_price + (ATR_TP_MULTIPLIER * atr14)

        exit_idx = entry_idx + MAX_HOLD_DAYS - 1
        exit_price = float(df_ind["Close"].iloc[exit_idx])
        exit_reason = "Time_Stop_Day3"

        # Simulate Day 1 (t+1), Day 2 (t+2), Day 3 (t+3)
        for day_offset in range(MAX_HOLD_DAYS):
            bar_idx = entry_idx + day_offset
            bar_low = float(df_ind["Low"].iloc[bar_idx])
            bar_high = float(df_ind["High"].iloc[bar_idx])

            # Conservative intraday check: Stop Loss checked before Take Profit
            if bar_low <= stop_loss:
                exit_idx = bar_idx
                # If gapped below SL at open, fill at open; otherwise fill at SL
                bar_open = float(df_ind["Open"].iloc[bar_idx])
                exit_price = min(bar_open, stop_loss) if day_offset == 0 or bar_open < stop_loss else stop_loss
                exit_reason = "Stop_Loss"
                break
            if bar_high >= take_profit:
                exit_idx = bar_idx
                bar_open = float(df_ind["Open"].iloc[bar_idx])
                exit_price = max(bar_open, take_profit) if bar_open > take_profit else take_profit
                exit_reason = "Take_Profit"
                break

        gross_ret = (exit_price - entry_price) / entry_price
        net_ret = gross_ret - ROUND_TRIP_COMMISSION
        pnl_10k_thb = INITIAL_CAPITAL_THB * net_ret
        hold_days = (exit_idx - entry_idx) + 1

        trades.append({
            "symbol": symbol,
            "signal_date": signal_date.strftime("%Y-%m-%d"),
            "setup_type": signal_info["setup_type"],
            "atr_pct": signal_info["atr_pct"],
            "turnover_mb": signal_info["turnover_mb"],
            "entry_date": df_ind.index[entry_idx].strftime("%Y-%m-%d"),
            "entry_price": round(entry_price, 4),
            "stop_loss": round(stop_loss, 4),
            "take_profit": round(take_profit, 4),
            "exit_date": df_ind.index[exit_idx].strftime("%Y-%m-%d"),
            "exit_price": round(exit_price, 4),
            "exit_reason": exit_reason,
            "hold_days": hold_days,
            "gross_return_pct": round(gross_ret * 100.0, 2),
            "net_return_pct": round(net_ret * 100.0, 2),
            "pnl_per_10k_thb": round(pnl_10k_thb, 2),
        })

        # Avoid overlapping positions in the same symbol until after exit day
        idx = exit_idx + 1

    return trades


def _compute_performance_stats(df_sub: pd.DataFrame) -> dict[str, Any]:
    """Compute trade count, win rate, average win/loss, profit factor, and net P&L for a slice."""
    total = len(df_sub)
    if total == 0:
        return {
            "trades": 0,
            "wins": 0,
            "losses": 0,
            "win_rate_pct": 0.0,
            "avg_win_pct": 0.0,
            "avg_loss_pct": 0.0,
            "profit_factor": 0.0,
            "net_pnl_thb": 0.0,
        }

    wins = df_sub[df_sub["net_return_pct"] > 0]
    losses = df_sub[df_sub["net_return_pct"] <= 0]
    win_rate = (len(wins) / total) * 100.0
    avg_win_pct = float(wins["net_return_pct"].mean()) if not wins.empty else 0.0
    avg_loss_pct = float(losses["net_return_pct"].mean()) if not losses.empty else 0.0

    gross_win_sum = float(wins["net_return_pct"].sum()) if not wins.empty else 0.0
    gross_loss_abs = abs(float(losses["net_return_pct"].sum())) if not losses.empty else 0.0
    profit_factor = (gross_win_sum / gross_loss_abs) if gross_loss_abs > 0 else float("inf")
    net_pnl_thb = float(df_sub["pnl_per_10k_thb"].sum())

    return {
        "trades": total,
        "wins": len(wins),
        "losses": len(losses),
        "win_rate_pct": win_rate,
        "avg_win_pct": avg_win_pct,
        "avg_loss_pct": avg_loss_pct,
        "profit_factor": profit_factor,
        "net_pnl_thb": net_pnl_thb,
    }


def run_backtest(
    tickers: Optional[list[str]] = None,
    days: int = LOOKBACK_CALENDAR_DAYS,
    max_workers: int = MAX_WORKERS,
) -> dict[str, Any]:
    """
    Run the 180-day historical backtest across SET/mai stocks, save trade logs
    to `output/backtest_results.csv`, and print a comprehensive summary.
    """
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    if tickers is None:
        tickers = load_stock_symbols()

    cutoff_date = pd.Timestamp((datetime.now() - timedelta(days=days)).date())
    logger.info(
        "Running %d-day historical backtest (since %s) across %d stocks...",
        days,
        cutoff_date.strftime("%Y-%m-%d"),
        len(tickers),
    )

    all_trades: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        future_map = {executor.submit(_simulate_symbol, sym, cutoff_date): sym for sym in tickers}
        for future in as_completed(future_map):
            sym = future_map[future]
            try:
                trades = future.result()
                if trades:
                    all_trades.extend(trades)
            except Exception as exc:
                logger.warning("Backtest error on %s: %s", sym, exc)

    if not all_trades:
        empty_df = pd.DataFrame(columns=[
            "symbol", "signal_date", "setup_type", "atr_pct", "turnover_mb",
            "entry_date", "entry_price", "stop_loss", "take_profit",
            "exit_date", "exit_price", "exit_reason", "hold_days",
            "gross_return_pct", "net_return_pct", "pnl_per_10k_thb",
        ])
        empty_df.to_csv(BACKTEST_CSV_PATH, index=False, encoding="utf-8-sig")
        print("\n=== BACKTEST SUMMARY ===")
        print("No trades triggered in the last 180 days.")
        return {"total_trades": 0, "csv_path": str(BACKTEST_CSV_PATH)}

    df_trades = pd.DataFrame(all_trades).sort_values(["entry_date", "symbol"]).reset_index(drop=True)
    df_trades.to_csv(BACKTEST_CSV_PATH, index=False, encoding="utf-8-sig")

    overall = _compute_performance_stats(df_trades)
    total_trades = overall["trades"]
    win_rate = overall["win_rate_pct"]
    avg_win_pct = overall["avg_win_pct"]
    avg_loss_pct = overall["avg_loss_pct"]
    profit_factor = overall["profit_factor"]
    fixed_cum_pnl_thb = overall["net_pnl_thb"]

    # Simulated compounded equity on a 10,000 THB account
    equity = INITIAL_CAPITAL_THB
    for ret_pct in df_trades["net_return_pct"]:
        equity *= (1.0 + float(ret_pct) / 100.0)
    compounded_pnl_thb = equity - INITIAL_CAPITAL_THB

    exit_counts = df_trades["exit_reason"].value_counts().to_dict()

    # Breakdown by setup type (Breakout vs Pullback, plus any combined setup)
    setup_order = ["Breakout", "Pullback", "Breakout + Pullback"]
    setup_breakdown: dict[str, dict[str, Any]] = {}
    for setup_name in setup_order:
        sub = df_trades[df_trades["setup_type"] == setup_name]
        if sub.empty and setup_name == "Breakout + Pullback":
            continue
        setup_breakdown[setup_name] = _compute_performance_stats(sub)

    print("\n" + "=" * 68)
    print(f"  THAI STOCK STAGE-1 BACKTEST SUMMARY (Last {days} Calendar Days)")
    print("=" * 68)
    print(f"  Total Trades           : {total_trades}")
    print(f"  Win Rate               : {win_rate:.2f}% ({overall['wins']}W / {overall['losses']}L)")
    print(f"  Average Win            : {avg_win_pct:+.2f}%")
    print(f"  Average Loss           : {avg_loss_pct:+.2f}%")
    pf_str = f"{profit_factor:.2f}" if np.isfinite(profit_factor) else "INF"
    print(f"  Profit Factor          : {pf_str}")
    print(f"  Exit Breakdown         : {exit_counts}")
    print(f"  Cumulative P&L (Fixed 10k/trade) : {fixed_cum_pnl_thb:+,.2f} THB")
    print(f"  Compounded Equity (10k start)    : {equity:,.2f} THB ({compounded_pnl_thb:+,.2f} THB)")
    print("-" * 68)
    print("  PERFORMANCE BY SETUP TYPE (10,000 THB Fixed Position / Trade)")
    print("-" * 68)
    print(f"  {'Setup':<20} {'Trades':>7} {'Win Rate':>10} {'Prof.Factor':>12} {'Net P&L (THB)':>15}")
    for setup_name, st in setup_breakdown.items():
        st_pf = f"{st['profit_factor']:.2f}" if np.isfinite(st['profit_factor']) else "INF"
        print(
            f"  {setup_name:<20} {st['trades']:>7d} {st['win_rate_pct']:>9.2f}% "
            f"{st_pf:>12} {st['net_pnl_thb']:>+15,.2f}"
        )
    print("-" * 68)
    print(f"  Trade Log Saved To     : {BACKTEST_CSV_PATH}")
    print("=" * 68 + "\n")

    return {
        "total_trades": total_trades,
        "win_rate_pct": round(win_rate, 2),
        "avg_win_pct": round(avg_win_pct, 2),
        "avg_loss_pct": round(avg_loss_pct, 2),
        "profit_factor": round(profit_factor, 2) if np.isfinite(profit_factor) else None,
        "fixed_cum_pnl_thb": round(fixed_cum_pnl_thb, 2),
        "compounded_final_thb": round(equity, 2),
        "setup_breakdown": {
            k: {
                "trades": v["trades"],
                "win_rate_pct": round(v["win_rate_pct"], 2),
                "profit_factor": round(v["profit_factor"], 2) if np.isfinite(v["profit_factor"]) else None,
                "net_pnl_thb": round(v["net_pnl_thb"], 2),
            }
            for k, v in setup_breakdown.items()
        },
        "csv_path": str(BACKTEST_CSV_PATH),
    }


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    run_backtest()
