"""Dual-engine compatible SET/mai technical screener and 126-session chart engine."""
from __future__ import annotations

import logging
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Optional

import matplotlib
matplotlib.use("Agg")
logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)
import mplfinance as mpf
import numpy as np
import pandas as pd
import yfinance as yf

from stock_list import load_stock_symbols
from decision_engine import evaluate_breakout

logger = logging.getLogger(__name__)
BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
CHARTS_DIR = BASE_DIR / "charts"
# Keep prior cookie/crumb cache intact; a fresh cache avoids persisting stale Yahoo crumbs.
YF_CACHE_DIR = DATA_DIR / "yf_cache_v2"
MAX_WORKERS = 8
MIN_TRADING_DAYS = 200
MIN_PRICE_THB = 2.00
MAX_PRICE_THB = 50.00
MIN_TURNOVER_THB = 20_000_000.0
CHART_DAYS = 126
_YF_INIT_LOCK = threading.Lock()
_YF_REQUEST_LOCK = threading.Lock()
_YF_INITIALIZED = False
_FLOAT_CACHE: dict[str, float] = {}
_FLOAT_SOURCE_CACHE: dict[str, str] = {}
_FUNDAMENTAL_CACHE: dict[str, dict[str, Any]] = {}
_FLOAT_LOCK = threading.Lock()


def _ensure_yfinance_cache() -> None:
    global _YF_INITIALIZED
    if _YF_INITIALIZED:
        return
    with _YF_INIT_LOCK:
        if _YF_INITIALIZED:
            return
        try:
            YF_CACHE_DIR.mkdir(parents=True, exist_ok=True)
            if hasattr(yf, "set_tz_cache_location"):
                yf.set_tz_cache_location(str(YF_CACHE_DIR))
        except Exception as exc:
            logger.debug("Could not configure yfinance cache: %s", exc)
        _YF_INITIALIZED = True


def normalize_ohlcv_df(df: pd.DataFrame, symbol: str = "") -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame()
    df = df.copy()
    if isinstance(df.columns, pd.MultiIndex):
        names = {"Open", "High", "Low", "Close", "Adj Close", "Volume"}
        l0 = [str(x) for x in df.columns.get_level_values(0)]
        l1 = [str(x) for x in df.columns.get_level_values(1)]
        if any(x in names for x in l0):
            df = df.xs(symbol, axis=1, level=1) if symbol and symbol in l1 else df.droplevel(1, axis=1)
        elif any(x in names for x in l1):
            df = df.xs(symbol, axis=1, level=0) if symbol and symbol in l0 else df.droplevel(0, axis=1)
        else:
            df.columns = df.columns.get_level_values(0)
    df = df.loc[:, ~df.columns.duplicated()]
    cols = ["Open", "High", "Low", "Close", "Volume"]
    if not all(c in df.columns for c in cols):
        return pd.DataFrame()
    df = df[cols].copy()
    for col in cols:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df.dropna(subset=cols)
    df = df[(df.Close > 0) & (df.High > 0) & (df.Low > 0)]
    df.index = pd.to_datetime(df.index)
    if getattr(df.index, "tz", None) is not None:
        df.index = df.index.tz_localize(None)
    return df.sort_index()


def get_float_shares(symbol: str) -> Optional[float]:
    """Return reported public float only; shares outstanding is not a float substitute."""
    with _FLOAT_LOCK:
        if symbol in _FLOAT_CACHE:
            return _FLOAT_CACHE[symbol] or None
    value: Optional[float] = None
    source = "Unavailable"
    try:
        with _YF_REQUEST_LOCK:
            info = yf.Ticker(symbol).info or {}
        raw_float = info.get("floatShares")
        raw_shares = info.get("sharesOutstanding")
        _FUNDAMENTAL_CACHE[symbol] = {
            "roe_pct": _as_percent(info.get("returnOnEquity")),
            "revenue_growth_pct": _as_percent(info.get("revenueGrowth")),
            "debt_to_equity": _as_ratio(info.get("debtToEquity")),
            "fundamental_data_source": "Yahoo Finance Ticker.info",
        }
        if raw_float and float(raw_float) > 0:
            value, source = float(raw_float), "Yahoo Finance floatShares"
        elif raw_shares and float(raw_shares) > 0:
            # Shares outstanding is not free float. Do not fabricate a 35% proxy.
            value, source = None, "Unavailable: sharesOutstanding is not free float"
    except Exception as exc:
        logger.debug("Float data unavailable for %s: %s", symbol, exc)
    with _FLOAT_LOCK:
        _FLOAT_CACHE[symbol] = value or 0.0
        _FLOAT_SOURCE_CACHE[symbol] = source
    return value


def _as_percent(value: Any) -> Optional[float]:
    try:
        number = float(value)
        if not np.isfinite(number): return None
        return number * 100.0 if abs(number) <= 2.0 else number
    except (TypeError, ValueError):
        return None


def _as_ratio(value: Any) -> Optional[float]:
    try:
        number = float(value)
        if not np.isfinite(number): return None
        return number / 100.0 if abs(number) > 10.0 else number
    except (TypeError, ValueError):
        return None


def get_float_source(symbol: str) -> str:
    with _FLOAT_LOCK:
        return _FLOAT_SOURCE_CACHE.get(symbol, "Unavailable")


def get_fundamental_metrics(symbol: str) -> dict[str, Any]:
    with _FLOAT_LOCK:
        return dict(_FUNDAMENTAL_CACHE.get(symbol, {}))


def compute_indicators(df: pd.DataFrame, float_shares: Optional[float] = None, float_source: str = "Unavailable") -> pd.DataFrame:
    out = df.copy()
    for span in (10, 20, 50, 200):
        out[f"EMA{span}"] = out.Close.ewm(span=span, adjust=False).mean()
    out["Vol_MA20"] = out.Volume.rolling(20, min_periods=20).mean()
    out["Volume_Ratio"] = out.Volume / out.Vol_MA20.replace(0, np.nan)
    # Resistance uses only completed bars before the current bar (no look-ahead).
    out["Resistance_20"] = out.High.shift(1).rolling(20, min_periods=20).max()
    prev_close = out.Close.shift(1)
    tr = pd.concat([(out.High - out.Low), (out.High - prev_close).abs(), (out.Low - prev_close).abs()], axis=1).max(axis=1)
    out["ATR14"] = tr.ewm(alpha=1 / 14, min_periods=14, adjust=False).mean()
    out["ATR_PCT"] = out.ATR14 / out.Close * 100.0
    out["Turnover"] = out.Close * out.Volume

    direction = np.sign(out.Close.diff()).fillna(0.0)
    out["OBV"] = (direction * out.Volume).cumsum()
    out["OBV_Slope_15d"] = out.OBV.rolling(15, min_periods=15).apply(
        lambda x: float(np.polyfit(np.arange(len(x)), x, 1)[0]), raw=True
    )
    spread = (out.High - out.Low).replace(0, np.nan)
    mfm = (((out.Close - out.Low) - (out.High - out.Close)) / spread).fillna(0.0)
    mfv = mfm * out.Volume
    # Money Flow Volume is a signed-volume proxy, not observed net investor share purchases.
    out["Net_Money_Flow_Volume_20d"] = mfv.rolling(20, min_periods=20).sum()
    out["Net_Accumulated_Shares_20d"] = out["Net_Money_Flow_Volume_20d"]  # legacy alias for backtester/API compatibility
    volume20 = out.Volume.rolling(20, min_periods=20).sum().replace(0, np.nan)
    out["CMF20"] = out.Net_Money_Flow_Volume_20d / volume20
    green_vol = out.Volume.where(out.Close > out.Open, 0.0).rolling(15, min_periods=15).sum()
    red_vol = out.Volume.where(out.Close < out.Open, 0.0).rolling(15, min_periods=15).sum()
    out["Up_Down_Vol_Ratio_15d"] = green_vol / red_vol.replace(0, np.nan)
    out["Price_Change_15d_Pct"] = (out.Close / out.Close.shift(15) - 1.0) * 100.0
    out["Return_6m_Pct"] = (out.Close / out.Close.shift(126) - 1.0) * 100.0
    out["Return_3d_Pct"] = (out.Close / out.Close.shift(3) - 1.0) * 100.0
    out["High_20d"] = out.High.rolling(20, min_periods=1).max()
    out["Pullback_20d_Pct"] = (out.Close / out.High_20d - 1.0) * 100.0
    out["Range_15d_Pct"] = (out.High.rolling(15, min_periods=15).max() / out.Low.rolling(15, min_periods=15).min() - 1.0) * 100.0
    out["Float_Shares"] = float_shares if float_shares and float_shares > 0 else np.nan
    out["Float_Source"] = float_source
    out["Float_Absorption_Pct"] = out.Net_Money_Flow_Volume_20d / out.Float_Shares * 100.0
    # Track a recent breakout reference using only bars before each row.
    raw_breakout = (out.Close > out.Resistance_20) & (out.Volume_Ratio >= 1.5) & (out.EMA10 > out.EMA20) & (out.CMF20 > 0) & (out.OBV_Slope_15d > 0) & out.Resistance_20.notna()
    recent_resistance = []
    for i in range(len(out)):
        start = max(0, i - 5)
        prior = out.iloc[start:i] if i > start else out.iloc[0:0]
        events = prior.index[raw_breakout.iloc[start:i].to_numpy()] if not prior.empty else []
        recent_resistance.append(float(prior.loc[events[-1], "Resistance_20"]) if len(events) else np.nan)
    out["Prior_Breakout_Resistance"] = recent_resistance
    return out


def download_stock_data(symbol: str, period: str = "1y") -> pd.DataFrame:
    _ensure_yfinance_cache()
    for attempt in range(2):
        try:
            interval = "1wk" if period in ("3y", "weekly") else "1d"
            with _YF_REQUEST_LOCK:
                raw = yf.download(symbol, period=period, interval=interval, progress=False, auto_adjust=False, threads=False, timeout=30)
            return normalize_ohlcv_df(raw, symbol=symbol)
        except Exception as exc:
            if attempt == 0 and "locked" in str(exc).lower():
                continue
            logger.debug("Download failed for %s: %s", symbol, exc)
            return pd.DataFrame()
    return pd.DataFrame()


def download_latest_prices(symbols: list[str]) -> dict[str, dict[str, float]]:
    """Fetch latest close and daily percentage move for tracked symbols."""
    normalized = list(dict.fromkeys(
        s.strip().upper() if s.strip().upper().endswith(".BK") else f"{s.strip().upper()}.BK"
        for s in symbols if s and s.strip()
    ))
    if not normalized:
        return {}
    _ensure_yfinance_cache()
    results: dict[str, dict[str, float]] = {}
    batch_size = 25
    for start in range(0, len(normalized), batch_size):
        batch = normalized[start:start + batch_size]
        try:
            with _YF_REQUEST_LOCK:
                raw = yf.download(batch, period="5d", interval="1d", progress=False,
                                  auto_adjust=False, threads=False, timeout=30, group_by="ticker")
            for symbol in batch:
                frame = normalize_ohlcv_df(raw, symbol=symbol)
                if frame.empty:
                    continue
                closes = pd.to_numeric(frame["Close"], errors="coerce").dropna()
                if closes.empty:
                    continue
                latest = float(closes.iloc[-1])
                previous = float(closes.iloc[-2]) if len(closes) > 1 else latest
                change_pct = ((latest / previous) - 1.0) * 100.0 if previous else 0.0
                results[symbol] = {"latest_close": latest, "daily_change_pct": change_pct}
        except Exception as exc:
            logger.warning("Latest-price batch failed (%d-%d/%d): %s", start + 1,
                           min(start + len(batch), len(normalized)), len(normalized), exc)
        print(f"[Portfolio] Priced {min(start + len(batch), len(normalized))}/{len(normalized)} tickers", flush=True)
    return results


CUSTOM_TIMEFRAME_SPECS = {
    "15m": ("60d", "15m", True),
    "30m": ("60d", "30m", True),
    "1h": ("730d", "1h", True),
    "4h": ("730d", "1h", True),
    "1d": ("2y", "1d", False),
    "1wk": ("5y", "1wk", False),
}


def normalize_custom_ticker(ticker: str) -> str:
    value = ticker.strip().upper()
    if not value:
        raise ValueError("Ticker cannot be empty")
    return value if "." in value else f"{value}.BK"


def fetch_custom_timeframe_data(ticker: str, timeframe: str) -> pd.DataFrame:
    """Fetch bars at a user-selected timeframe, resampling 1h bars for 4h."""
    timeframe = timeframe.strip().lower()
    if timeframe not in CUSTOM_TIMEFRAME_SPECS:
        raise ValueError(f"Unsupported timeframe {timeframe!r}; choose from {', '.join(CUSTOM_TIMEFRAME_SPECS)}")
    symbol = normalize_custom_ticker(ticker)
    period, interval, intraday = CUSTOM_TIMEFRAME_SPECS[timeframe]
    _ensure_yfinance_cache()
    with _YF_REQUEST_LOCK:
        raw = yf.download(symbol, period=period, interval=interval, progress=False,
                          auto_adjust=False, threads=False, timeout=30)
    frame = normalize_ohlcv_df(raw, symbol=symbol)
    if frame.empty:
        return frame
    if intraday:
        frame = frame.loc[(frame["Volume"] > 0) & (frame["High"] > frame["Low"])].copy()
    if timeframe == "4h" and not frame.empty:
        frame = frame.resample("4h", origin="start_day", offset="9h30min", label="left", closed="left").agg(
            {"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"}
        ).dropna(subset=["Open", "High", "Low", "Close"])
        frame = frame.loc[(frame["Volume"] > 0) & (frame["High"] > frame["Low"])].copy()
    return frame


def _safe_float(row: pd.Series, key: str, default: float = 0.0) -> float:
    value = row.get(key, default)
    return default if pd.isna(value) else float(value)


def _metrics_at(df: pd.DataFrame, idx: int, setup_type: str) -> dict[str, Any]:
    r = df.iloc[idx]
    close = float(r.Close)
    atr = _safe_float(r, "ATR14")
    net = _safe_float(r, "Net_Accumulated_Shares_20d")
    float_shares = float(r["Float_Shares"]) if pd.notna(r.get("Float_Shares")) and float(r["Float_Shares"]) > 0 else None
    metric = {
        "date": df.index[idx].strftime("%Y-%m-%d"), "close": round(close, 2),
        "open": round(float(r.Open), 2), "high": round(float(r.High), 2), "low": round(float(r.Low), 2),
        "volume": int(r.Volume), "vol_ma20": round(_safe_float(r, "Vol_MA20"), 2),
        "volume_ratio": round(_safe_float(r, "Volume_Ratio"), 4) if pd.notna(r.get("Volume_Ratio")) else None,
        "resistance_20": round(float(r["Resistance_20"]), 4) if pd.notna(r.get("Resistance_20")) else None,
        "prior_breakout_resistance": round(float(r["Prior_Breakout_Resistance"]), 4) if pd.notna(r.get("Prior_Breakout_Resistance")) else None,
        "previous_cmf20": round(float(df.CMF20.iloc[idx - 1]), 4) if idx > 0 and pd.notna(df.CMF20.iloc[idx - 1]) else None,
        "previous_obv_slope_15d": round(float(df.OBV_Slope_15d.iloc[idx - 1]), 2) if idx > 0 and pd.notna(df.OBV_Slope_15d.iloc[idx - 1]) else None,
        "turnover_thb": round(_safe_float(r, "Turnover"), 2), "turnover_mb": round(_safe_float(r, "Turnover") / 1e6, 2),
        "atr14_thb": round(atr, 4), "atr_pct": round(_safe_float(r, "ATR_PCT"), 2),
        "ema10": round(_safe_float(r, "EMA10"), 2), "ema20": round(_safe_float(r, "EMA20"), 2),
        "ema50": round(_safe_float(r, "EMA50"), 2), "ema200": round(_safe_float(r, "EMA200"), 2),
        "obv": round(_safe_float(r, "OBV"), 2), "obv_slope_15d": round(_safe_float(r, "OBV_Slope_15d"), 2),
        "cmf20": round(_safe_float(r, "CMF20"), 4), "net_accumulated_shares_20d": round(net, 2),
        "net_money_flow_volume_20d": round(_safe_float(r, "Net_Money_Flow_Volume_20d"), 2),
        "float_absorption_basis": "Money Flow Volume proxy / reported Float Shares; not actual beneficial ownership flow",
        "float_shares": float_shares, "float_source": str(r.get("Float_Source", "Unavailable")),
        "float_absorption_pct": round(float(r["Float_Absorption_Pct"]), 4) if pd.notna(r.get("Float_Absorption_Pct")) else None,
        "up_down_vol_ratio_15d": round(float(r["Up_Down_Vol_Ratio_15d"]), 4) if pd.notna(r.get("Up_Down_Vol_Ratio_15d")) else None,
        "price_change_15d_pct": round(float(r["Price_Change_15d_Pct"]), 2) if pd.notna(r.get("Price_Change_15d_Pct")) else None,
        "pct_change_2d": round((close / float(df.Close.iloc[max(0, idx - 2)]) - 1) * 100, 2) if idx >= 2 else 0.0,
        "setup_type": setup_type,
        "breakout_confirmation_status": "Not Evaluated",
        "six_month_context_summary": _six_month_context(df.iloc[max(0, idx - CHART_DAYS + 1):idx + 1]),
    }
    breakout = evaluate_breakout(metric)
    metric["breakout_confirmation_status"] = breakout["status"]
    metric["false_breakout_warnings"] = breakout["warning"]
    return metric


def _six_month_context(hist: pd.DataFrame) -> str:
    if hist.empty:
        return "ไม่มีข้อมูลย้อนหลังเพียงพอ"
    start, end = float(hist.Close.iloc[0]), float(hist.Close.iloc[-1])
    pct = (end / start - 1) * 100 if start else 0.0
    hi, lo = float(hist.High.max()), float(hist.Low.min())
    return f"126 วัน: ราคาเปลี่ยน {pct:+.2f}% | กรอบสูงสุด-ต่ำสุด {lo:.2f}-{hi:.2f} บาท | ปิดล่าสุด {end:.2f} บาท"


def extract_zigzag_pivots(df: pd.DataFrame, threshold_pct: float) -> list[dict[str, Any]]:
    """Extract alternating confirmed swing pivots using a close-to-extreme reversal threshold."""
    if df.empty or len(df) < 3:
        return []
    pivots: list[dict[str, Any]] = []
    direction = 0
    start_high_i = start_low_i = 0
    start_high = start_low = float(df.Close.iloc[0])
    extreme_i = 0
    extreme = start_high
    threshold = threshold_pct / 100.0
    for i in range(1, len(df)):
        price = float(df.Close.iloc[i])
        if direction == 0:
            if price > start_high:
                start_high_i, start_high = i, price
            if price < start_low:
                start_low_i, start_low = i, price
            if price >= start_low * (1 + threshold):
                pivots.append({"type": "low", "date": df.index[start_low_i].strftime("%Y-%m-%d"), "price": round(start_low, 4)})
                direction, extreme_i, extreme = 1, i, price
            elif price <= start_high * (1 - threshold):
                pivots.append({"type": "high", "date": df.index[start_high_i].strftime("%Y-%m-%d"), "price": round(start_high, 4)})
                direction, extreme_i, extreme = -1, i, price
        elif direction == 1:
            if price >= extreme:
                extreme_i, extreme = i, price
            elif price <= extreme * (1 - threshold):
                pivots.append({"type": "high", "date": df.index[extreme_i].strftime("%Y-%m-%d"), "price": round(extreme, 4)})
                direction, extreme_i, extreme = -1, i, price
        else:
            if price <= extreme:
                extreme_i, extreme = i, price
            elif price >= extreme * (1 + threshold):
                pivots.append({"type": "low", "date": df.index[extreme_i].strftime("%Y-%m-%d"), "price": round(extreme, 4)})
                direction, extreme_i, extreme = 1, i, price
    if not pivots or pivots[-1]["date"] != df.index[extreme_i].strftime("%Y-%m-%d"):
        pivots.append({"type": "high" if direction >= 0 else "low", "date": df.index[extreme_i].strftime("%Y-%m-%d"), "price": round(extreme, 4)})
    return pivots


def detect_candlestick_patterns(df: pd.DataFrame) -> dict[str, list[str]]:
    if len(df) < 3:
        return {"bullish": [], "bearish": []}
    a, b, c = (df.iloc[-3], df.iloc[-2], df.iloc[-1])
    body = abs(float(c.Close) - float(c.Open)); rng = max(float(c.High) - float(c.Low), 1e-9)
    lower = min(float(c.Open), float(c.Close)) - float(c.Low)
    upper = float(c.High) - max(float(c.Open), float(c.Close))
    prev_body = abs(float(b.Close) - float(b.Open))
    bullish, bearish = [], []
    if c.Close > c.Open and b.Close < b.Open and c.Open <= b.Close and c.Close >= b.Open: bullish.append("Bullish_Engulfing")
    if lower >= 2 * max(body, 1e-9) and upper <= rng * .25 and c.Close >= c.Open: bullish.append("Hammer")
    if a.Close < a.Open and prev_body <= abs(float(a.Close)-float(a.Open))*.5 and c.Close > c.Open and c.Close > (float(a.Open)+float(a.Close))/2: bullish.append("Morning_Star")
    if b.Close < b.Open and c.Close > c.Open and c.Open < b.Close and c.Close > (float(b.Open)+float(b.Close))/2: bullish.append("Piercing_Line")
    near_20d_high = float(c.High) >= float(df.High.tail(20).max()) * .97
    if upper > rng*.6 and c.Close <= c.Open:
        if body <= rng*.1 and near_20d_high: bearish.append("Doji_At_Top")
        elif near_20d_high: bearish.append("Shooting_Star")
    if c.Close < c.Open and b.Close > b.Open and c.Open >= b.Close and c.Close <= b.Open: bearish.append("Bearish_Engulfing")
    if a.Close > a.Open and prev_body <= abs(float(a.Close)-float(a.Open))*.5 and c.Close < c.Open and c.Close < (float(a.Open)+float(a.Close))/2: bearish.append("Evening_Star")
    if body <= rng*.1 and lower >= rng*.6 and upper <= rng*.1: bullish.append("Dragonfly_Doji")
    return {"bullish": bullish, "bearish": bearish}


def estimate_wave_probabilities(df: pd.DataFrame, threshold_pct: float = 3.0) -> dict[str, Any]:
    """Rule-based scenario weights from trend, pullback, extension, pivots and candles.

    These are heuristic relative likelihoods, not statistically calibrated probabilities.
    """
    if df.empty or len(df) < 30:
        return {"wave_3_continuation_pct": 34, "wave_2_4_pullback_pct": 33, "wave_5_exhaustion_pct": 33,
                "most_likely": "ข้อมูลไม่พอ", "method": "heuristic; insufficient history"}
    ind = compute_indicators(df) if "EMA20" not in df else df
    r = ind.iloc[-1]
    close = float(r.Close)
    ema10, ema20 = float(r.get("EMA10", close)), float(r.get("EMA20", close))
    ema50, ema200 = float(r.get("EMA50", close)), float(r.get("EMA200", close))
    ret20 = (close / float(ind.Close.iloc[-21]) - 1) * 100 if len(ind) > 21 else 0.0
    ret6 = float(r.get("Return_6m_Pct", 0) or 0) if pd.notna(r.get("Return_6m_Pct", np.nan)) else 0.0
    high20 = float(ind.High.tail(20).max())
    pullback = (close / high20 - 1) * 100 if high20 else 0.0
    patterns = detect_candlestick_patterns(ind)
    pivots = extract_zigzag_pivots(ind, threshold_pct)
    highs = [p["price"] for p in pivots if p["type"] == "high"]
    lows = [p["price"] for p in pivots if p["type"] == "low"]
    uptrend = close > ema200 or ema50 > ema200
    bullish_alignment = ema10 > ema20 > ema50
    accel = (16 if uptrend else 0) + (12 if bullish_alignment else 0) + min(max(ret20, 0), 12) * 1.4
    correction = (20 if uptrend else 0) + (16 if -12 <= pullback <= -3 else 0) + (12 if patterns["bullish"] else 0)
    exhaustion = max(ret6 - 15, 0) * 1.1 + max(ret20 - 8, 0) * .8 + (18 if patterns["bearish"] else 0) + (12 if pullback <= -8 else 0)
    if len(highs) >= 2 and highs[-1] > highs[-2] and len(lows) >= 2 and lows[-1] > lows[-2]: accel += 12
    if pivots and pivots[-1]["type"] == "low" and uptrend: correction += 8
    if len(highs) >= 2 and highs[-1] <= highs[-2] and ret6 > 15: exhaustion += 10
    scores = np.array([max(accel, 1), max(correction, 1), max(exhaustion, 1)], dtype=float)
    # Softmax limits false precision and guarantees the three alternatives sum to 100.
    weights = np.exp((scores - scores.max()) / 18.0); weights = weights / weights.sum() * 100
    rounded = np.rint(weights).astype(int); rounded[np.argmax(weights)] += 100 - int(rounded.sum())
    labels = ["Wave 3 ต่อเนื่อง/เริ่ม Impulse", "Wave 2/4 ย่อตัว", "Wave 5 ปลายคลื่น/อ่อนแรง"]
    probabilities = {"wave_3_continuation_pct": int(rounded[0]), "wave_2_4_pullback_pct": int(rounded[1]),
                     "wave_5_exhaustion_pct": int(rounded[2]), "most_likely": labels[int(np.argmax(weights))],
                     "method": "heuristic; not statistically calibrated"}
    return probabilities


def _zigzag_addplot(df: pd.DataFrame, pivots: list[dict[str, Any]]):
    series = pd.Series(np.nan, index=df.index, dtype=float)
    for pivot in pivots:
        ts = pd.Timestamp(pivot["date"])
        if ts in series.index: series.loc[ts] = pivot["price"]
    return mpf.make_addplot(series, color="magenta", width=1.2, linestyle="dashed", marker="o", markersize=20)


def _wave_labels(pivots: list[dict[str, Any]]) -> list[str]:
    """Assign readable heuristic Elliott labels to the latest six alternating pivots."""
    labels = [""] * len(pivots)
    if not pivots:
        return labels
    start = max(0, len(pivots) - 6)
    recent = pivots[start:]
    if len(recent) >= 2 and recent[0].get("type") == recent[-1].get("type"):
        start += 1
        recent = pivots[start:]
    tags = ["0", "W1", "W2", "W3", "W4", "W5"] if len(recent) >= 5 else ["0", "A", "B", "C"]
    tags = tags[-len(recent):]
    for offset, tag in enumerate(tags):
        labels[start + offset] = tag
    return labels


def _draw_chart_annotations(ax, frame: pd.DataFrame, pivots: list[dict[str, Any]],
                            threshold: float, target_price: float | None = None,
                            invalidation_price: float | None = None) -> None:
    """Draw wave pivot labels, optional risk levels, and bullish reversal markers."""
    visible_start = frame.index[0]
    labels = _wave_labels(pivots)
    index_by_day = {pd.Timestamp(ts).strftime("%Y-%m-%d"): ts for ts in frame.index}
    visible_pivots = []
    y_span = max(float(frame.High.max() - frame.Low.min()), float(frame.Close.mean()) * .05, .01)
    for pivot, label in zip(pivots, labels):
        ts = index_by_day.get(pivot["date"])
        if ts is None or ts < visible_start:
            continue
        price = float(pivot["price"])
        visible_pivots.append((ts, price))
        if not label:
            continue
        is_high = pivot["type"] == "high"
        ax.annotate(
            f"{label}\n{price:.2f}", (int(frame.index.get_loc(ts)), price),
            xytext=(0, 13 if is_high else -17), textcoords="offset points",
            ha="center", va="bottom" if is_high else "top", fontsize=7,
            fontweight="bold", color="white",
            bbox={"boxstyle": "round,pad=0.25", "fc": "#7a1fa2", "ec": "white", "lw": .6, "alpha": .96},
            arrowprops={"arrowstyle": "-", "color": "#7a1fa2", "lw": .7},
            annotation_clip=False, zorder=8,
        )
    # Until the AI trade plan is available, display heuristic Fibonacci levels
    # from the latest swing impulse and its correction low.
    recent = [(p["type"], float(p["price"])) for p in pivots[-5:]]
    if len(recent) >= 3:
        lows = [price for kind, price in recent if kind == "low"]
        highs = [price for kind, price in recent if kind == "high"]
        if target_price is None and len(lows) >= 2 and highs:
            target_price = lows[-1] + abs(highs[-1] - lows[-2]) * 1.618
        if invalidation_price is None and lows:
            invalidation_price = lows[-1]
    latest_reversals: list[tuple[pd.Timestamp, str, float]] = []
    # Show pattern labels on bars within the recent 20-bar window; pattern tests use
    # the same 3-candle rules as the screener and only annotate confirmed bars.
    begin = max(2, len(frame) - 20)
    for idx in range(begin, len(frame)):
        found = detect_candlestick_patterns(frame.iloc[idx - 2:idx + 1])["bullish"]
        if not found:
            continue
        row = frame.iloc[idx]
        ts = frame.index[idx]
        near_swing_low = any(t <= ts and abs(price - float(row.Low)) <= y_span * .07 for t, price in visible_pivots)
        if near_swing_low or idx >= len(frame) - 5:
            display = found[0].replace("Bullish_", "").replace("_", " ")
            latest_reversals.append((ts, display, float(row.Low)))
    compact_reversals: list[tuple[pd.Timestamp, str, float]] = []
    for candidate in latest_reversals:
        if compact_reversals and frame.index.get_loc(candidate[0]) - frame.index.get_loc(compact_reversals[-1][0]) <= 3:
            compact_reversals[-1] = candidate
        else:
            compact_reversals.append(candidate)
    for ts, name, low in compact_reversals:
        ax.annotate(f"▲ {name}", (int(frame.index.get_loc(ts)), low),
                    xytext=(0, -25), textcoords="offset points", ha="center",
                    fontsize=7, color="#064d32", fontweight="bold",
                    bbox={"boxstyle": "round,pad=0.25", "fc": "#9ef0c5", "ec": "#087e4b", "lw": .6},
                    arrowprops={"arrowstyle": "-|>", "color": "#087e4b", "lw": .8},
                    annotation_clip=False, zorder=9)
    for level, text, color in ((target_price, "Target", "#008f68"),
                               (invalidation_price, "SL / Invalidation", "#dc3545")):
        if level is not None and np.isfinite(level) and level > 0:
            ax.axhline(float(level), color=color, linestyle="--", linewidth=1.0, alpha=.9)
            ax.text(.995, float(level), f" {text} {float(level):.2f}", transform=ax.get_yaxis_transform(),
                    ha="right", va="bottom", fontsize=7, color=color,
                    bbox={"boxstyle": "round,pad=0.2", "fc": "white", "ec": color, "alpha": .9})


def _render_candles_with_annotations(symbol: str, frame: pd.DataFrame, path: Path,
                                     label: str, threshold: float, emas: list[str],
                                     target_price: float | None = None,
                                     invalidation_price: float | None = None,
                                     tail_bars: int | None = None) -> None:
    import matplotlib.pyplot as plt

    plot_df = frame.tail(tail_bars or (156 if label == "1W" else CHART_DAYS)).copy()
    pivots = extract_zigzag_pivots(frame, threshold)
    adds = [mpf.make_addplot(plot_df[col], color=color, width=1)
            for col, color in zip(emas, ["blue", "orange", "green", "purple"])
            if col in plot_df and plot_df[col].notna().any()]
    zigzag = pd.Series(np.nan, index=plot_df.index, dtype=float)
    visible = []
    for pivot in pivots:
        ts = next((i for i in plot_df.index if i.strftime("%Y-%m-%d") == pivot["date"]), None)
        if ts is not None:
            visible.append((ts, float(pivot["price"])))
    for (start_ts, start_price), (end_ts, end_price) in zip(visible, visible[1:]):
        segment = plot_df.index[(plot_df.index >= start_ts) & (plot_df.index <= end_ts)]
        if len(segment) > 1:
            zigzag.loc[segment] = np.linspace(start_price, end_price, len(segment))
    for ts, price in visible:
        zigzag.loc[ts] = price
    if zigzag.notna().any():
        adds.append(mpf.make_addplot(zigzag, color="#a020f0", width=1.5, linestyle="dashed"))
    fig, axes = mpf.plot(plot_df, type="candle", style="charles", volume=True, addplot=adds or None,
                         title=f"{symbol} — {label} Elliott Wave & Reversal Candles",
                         ylabel="THB", figsize=(13, 7), returnfig=True, tight_layout=True)
    ax = axes[0]
    recent = [(p["type"], float(p["price"])) for p in pivots[-5:]]
    if len(recent) >= 3:
        lows = [price for kind, price in recent if kind == "low"]
        highs = [price for kind, price in recent if kind == "high"]
        if target_price is None and len(lows) >= 2 and highs:
            target_price = lows[-1] + abs(highs[-1] - lows[-2]) * 1.618
        if invalidation_price is None and lows:
            invalidation_price = lows[-1]
    _draw_chart_annotations(ax, plot_df, pivots, threshold, target_price, invalidation_price)
    levels = [float(x) for x in (target_price, invalidation_price) if x is not None and np.isfinite(x) and x > 0]
    ymin, ymax = float(plot_df.Low.min()), float(plot_df.High.max())
    if levels:
        ymin, ymax = min(ymin, *levels), max(ymax, *levels)
    span = max(ymax - ymin, float(plot_df.Close.mean()) * .05, .01)
    ax.set_ylim(ymin - span * .15, ymax + span * .15)
    fig.savefig(path, dpi=180, bbox_inches="tight", pad_inches=.22)
    plt.close(fig)


def render_multi_charts(symbol: str, daily: pd.DataFrame, weekly: pd.DataFrame, output_dir: Path = CHARTS_DIR) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    paths = output_dir / f"{symbol}_1W.png", output_dir / f"{symbol}_1D.png"
    for frame, path, label, emas, threshold in ((weekly, paths[0], "1W", [], 5.0),
                                                (daily, paths[1], "1D", ["EMA10", "EMA20", "EMA50", "EMA200"], 3.0)):
        if frame.empty:
            continue
        _render_candles_with_annotations(symbol, frame, path, label, threshold, emas)
    return paths


def evaluate_stage1_at_index(df: pd.DataFrame, idx: int) -> Optional[dict[str, Any]]:
    if idx + 1 < MIN_TRADING_DAYS or idx < 20:
        return None
    r = df.iloc[idx]
    required = ["Open", "High", "Low", "Close", "Volume", "EMA10", "EMA20", "EMA50", "EMA200", "Vol_MA20", "ATR14", "Turnover"]
    if any(pd.isna(r.get(k)) for k in required):
        return None
    close, volume, vol_ma = float(r.Close), float(r.Volume), float(r.Vol_MA20)
    if not (MIN_PRICE_THB <= close <= MAX_PRICE_THB) or float(r.Turnover) < MIN_TURNOVER_THB or vol_ma <= 0:
        return None
    prev10 = float(df.High.iloc[idx - 10:idx].max())
    ret6 = float(r.Return_6m_Pct) if pd.notna(r.get("Return_6m_Pct")) else 0.0
    reversal = bool(detect_candlestick_patterns(df.iloc[max(0,idx-2):idx+1])["bullish"])
    breakout = close > prev10 and volume > 1.5 * vol_ma and ret6 <= 25.0
    swing_lows = extract_zigzag_pivots(df.iloc[:idx+1], 3.0)
    prior_support = next((float(p["price"]) for p in reversed(swing_lows) if p["type"] == "low"), float(r.EMA20))
    uptrend = close > float(r.EMA200) or float(r.EMA50) > float(r.EMA200)
    near_average = min(abs(close / float(r.EMA10)-1), abs(close / float(r.EMA20)-1)) <= .025
    near_support = abs(float(r.Low) / prior_support - 1) <= .025
    pullback = uptrend and reversal and (near_average or near_support)
    silent_fields = ["CMF20", "Float_Absorption_Pct", "Up_Down_Vol_Ratio_15d", "OBV_Slope_15d", "Price_Change_15d_Pct"]
    tight_range = pd.notna(r.get("Range_15d_Pct")) and float(r.Range_15d_Pct) <= 7.0 and -3.0 <= float(r.Price_Change_15d_Pct) <= 4.0
    silent = all(pd.notna(r.get(k)) for k in silent_fields) and float(r.CMF20) > 0.05 and float(r.Float_Absorption_Pct) >= 3.0 and float(r.Up_Down_Vol_Ratio_15d) >= 1.30 and tight_range and close >= float(r.EMA50)
    setups = [name for flag, name in ((breakout, "Early_Breakout"), (pullback, "Wave_Pullback_Entry"), (silent, "Silent_Accumulation")) if flag]
    if not setups:
        return None
    return _metrics_at(df, idx, " + ".join(setups))


def render_chart(symbol: str, df: pd.DataFrame, output_dir: Path = CHARTS_DIR) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / f"{symbol}.png"
    _render_candles_with_annotations(symbol, df, path, "1D", 3.0,
                                     ["EMA10", "EMA20", "EMA50", "EMA200"])
    return path


def render_custom_timeframe_chart(ticker: str, timeframe: str, frame: pd.DataFrame,
                                  output_dir: Path = CHARTS_DIR) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / f"{ticker}_{timeframe}_custom.png"
    threshold = 5.0 if timeframe == "1wk" else 3.0
    emas = [c for c in ("EMA10", "EMA20", "EMA50", "EMA200") if c in frame]
    bars = 320 if timeframe in {"15m", "30m", "1h", "4h"} else 260
    _render_candles_with_annotations(ticker, frame, path, timeframe, threshold, emas, tail_bars=bars)
    return path


def _prepare_symbol(symbol: str, require_setup: bool, render_charts: bool) -> Optional[dict[str, Any]]:
    symbol = symbol.strip().upper()
    if not symbol.endswith(".BK"):
        symbol += ".BK"
    df = download_stock_data(symbol, period="1y")
    if df.empty or len(df) < MIN_TRADING_DAYS:
        return None
    float_shares = get_float_shares(symbol)
    fundamental_metrics = get_fundamental_metrics(symbol)
    ind = compute_indicators(df, float_shares=float_shares, float_source=get_float_source(symbol))
    # Apply the liquidity gate before fetching the longer weekly history.
    last = ind.iloc[-1]
    if not (MIN_PRICE_THB <= float(last.Close) <= MAX_PRICE_THB) or float(last.Turnover) < MIN_TURNOVER_THB:
        return None
    weekly_raw = download_stock_data(symbol, period="3y")
    weekly = compute_indicators(weekly_raw, float_shares=float_shares, float_source=get_float_source(symbol)) if not weekly_raw.empty else pd.DataFrame()
    daily_pivots = extract_zigzag_pivots(ind, 3.0)
    weekly_pivots = extract_zigzag_pivots(weekly, 5.0) if not weekly.empty else []
    daily_wave_probability = estimate_wave_probabilities(ind, 3.0)
    weekly_wave_probability = estimate_wave_probabilities(weekly, 5.0) if not weekly.empty else {}
    candle_signals = detect_candlestick_patterns(ind)
    current = ind.iloc[-1]
    ret6 = float(current.Return_6m_Pct) if pd.notna(current.Return_6m_Pct) else 0.0
    ret3 = float(current.Return_3d_Pct) if pd.notna(current.Return_3d_Pct) else 0.0
    pulled_back = float(current.Pullback_20d_Pct) <= -5.0
    overextended = (ret6 > 25.0 or ret3 > 6.5) and not pulled_back
    if require_setup and overextended:
        return None
    metrics = evaluate_stage1_at_index(ind, len(ind) - 1) if require_setup else None
    if not require_setup:
        metrics = _metrics_at(ind, len(ind) - 1, "Daily Trend Radar")
    if metrics is None:
        return None
    metrics["symbol"] = symbol
    metrics.update({"return_6m_pct": round(ret6,2), "return_3d_pct": round(ret3,2), "pullback_20d_pct": round(float(current.Pullback_20d_Pct),2), "overextended": overextended,
                    "candlestick_patterns": candle_signals, "zigzag_1d": daily_pivots, "zigzag_1w": weekly_pivots,
                    "wave_probability_1d": daily_wave_probability, "wave_probability_1w": weekly_wave_probability})
    metrics.update(fundamental_metrics)
    if render_charts:
        try:
            weekly_path, daily_path = render_multi_charts(symbol, ind, weekly) if not weekly.empty else (Path(""), render_chart(symbol, ind))
            metrics["chart_path"] = str(daily_path)
            metrics["chart_path_1w"] = str(weekly_path) if str(weekly_path) != "." else ""
            metrics["chart_path_1d"] = str(daily_path)
        except Exception as exc:
            logger.warning("Chart rendering failed for %s: %s", symbol, exc)
            metrics["chart_path"] = ""
    else:
        metrics["chart_path"] = ""
        metrics["chart_path_1w"] = metrics["chart_path_1d"] = ""
    return metrics


def _run_pool(tickers: list[str], require_setup: bool, max_workers: int, render_charts: bool) -> list[dict[str, Any]]:
    normalized = list(dict.fromkeys(t.strip().upper() if t.strip().upper().endswith(".BK") else f"{t.strip().upper()}.BK" for t in tickers if t.strip()))
    results: list[dict[str, Any]] = []
    batch_size = max(1, max_workers * 4)
    for batch_start in range(0, len(normalized), batch_size):
        batch = normalized[batch_start:batch_start + batch_size]
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futures = {pool.submit(_prepare_symbol, sym, require_setup, render_charts): sym for sym in batch}
            for future in as_completed(futures):
                try:
                    result = future.result()
                    if result:
                        results.append(result)
                except Exception as exc:
                    logger.warning("Error processing %s: %s", futures[future], exc)
        completed = min(batch_start + len(batch), len(normalized))
        print(f"[Progress] Processed {completed}/{len(normalized)} tickers", flush=True)
    return sorted(results, key=lambda x: x.get("turnover_mb", 0), reverse=True)


def screen_stocks(tickers: Optional[list[str]] = None, max_workers: int = MAX_WORKERS, render_charts: bool = True) -> list[dict[str, Any]]:
    tickers = load_stock_symbols() if tickers is None else tickers
    logger.info("Screening %d SET/mai tickers for Breakout, Pullback and Silent Accumulation", len(tickers))
    results = _run_pool(tickers, True, max_workers, render_charts)
    logger.info("Stage 1 complete: %d / %d stocks passed", len(results), len(tickers))
    return results


def evaluate_specific_tickers(tickers: list[str], max_workers: int = 4, render_charts: bool = True) -> list[dict[str, Any]]:
    """Build six-month metrics and 126-day charts for radar-mapped tickers, even without a Stage-1 setup."""
    if not tickers:
        return []
    logger.info("Evaluating %d Daily Trend Radar beneficiary tickers", len(tickers))
    return _run_pool(tickers, False, max_workers, render_charts)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    found = screen_stocks()
    for item in found:
        absorption = item.get("float_absorption_pct")
        absorption_text = f"{absorption:.2f}%" if absorption is not None else "N/A"
        print(f"{item['symbol']:<12} {item['close']:>7.2f} THB | {item['setup_type']} | Absorption proxy {absorption_text}")
