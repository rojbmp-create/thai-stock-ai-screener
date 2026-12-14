"""Deterministic Smart Stock Decision Engine V5.

No brokerage integration. All decisions use only data supplied as-of the evaluation bar.
Future follow-through is accepted only as an explicitly supplied later bar; callers must
not attach it to a historical signal until that later bar has closed.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Mapping, Optional

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "decision_config.json"
DEFAULT_CONFIG: dict[str, Any] = {
    "weights": {
        "fundamental_quality": 20,
        "news_catalyst": 5,
        "trend_strength": 25,
        "accumulation_quality": 15,
        "entry_quality": 20,
        "risk_reward": 10,
        "data_quality": 5,
    },
    "thresholds": {
        "buy_min_stock_quality": 45,
        "buy_min_trend_strength": 60,
        "buy_min_entry_quality": 65,
        "buy_min_risk_reward": 1.5,
        "buy_min_data_quality": 60,
        "overextension_vs_entry_pct": 3.0,
        "max_ema10_distance_pct": 5.0,
        "max_ema20_distance_pct": 8.0,
        "breakout_volume_ratio": 1.5,
        "resistance_lookback": 20,
        "round_trip_fee_pct": 0.35,
        "portfolio_thb": 10000.0,
    },
    "version": 5,
}


def load_config(path: str | Path | None = None) -> dict[str, Any]:
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    target = Path(path) if path else CONFIG_PATH
    if target.exists():
        with target.open("r", encoding="utf-8") as f:
            user_cfg = json.load(f)
        for section in ("weights", "thresholds"):
            if isinstance(user_cfg.get(section), dict):
                cfg[section].update(user_cfg[section])
    weights = cfg["weights"]
    if any(float(v) < 0 for v in weights.values()) or not math.isclose(sum(map(float, weights.values())), 100.0, abs_tol=0.01):
        raise ValueError("decision_config weights must be non-negative and sum to 100")
    return cfg


def _num(data: Mapping[str, Any], *keys: str) -> Optional[float]:
    for key in keys:
        value = data.get(key)
        if value is None or value == "":
            continue
        try:
            x = float(value)
            if math.isfinite(x):
                return x
        except (TypeError, ValueError):
            continue
    return None


def _clamp(x: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, x))


def _score_from_sign(value: Optional[float], positive: float = 1.0, negative: float = -1.0) -> Optional[float]:
    if value is None:
        return None
    if value > positive * 0.0:
        return 100.0
    if value < negative * 0.0:
        return 0.0
    return 50.0


def evaluate_breakout(
    bar: Mapping[str, Any],
    follow_through: Mapping[str, Any] | None = None,
    volume_multiple: float = 1.5,
) -> dict[str, Any]:
    """Classify breakout using current completed bar; optionally confirm with a later closed bar."""
    close = _num(bar, "close", "Close")
    high = _num(bar, "high", "High")
    prior_resistance = _num(bar, "prior_breakout_resistance", "Prior_Breakout_Resistance")
    ema10_now, ema20_now = _num(bar, "ema10", "EMA10"), _num(bar, "ema20", "EMA20")
    if prior_resistance is not None and close is not None and close < prior_resistance:
        warnings = ["Price closed back below the recent breakout resistance"]
        if ema10_now is not None and close < ema10_now: warnings.append("Price fell below EMA10 after breakout")
        if ema20_now is not None and close < ema20_now: warnings.append("Price fell below EMA20 after breakout")
        prev_cmf, now_cmf = _num(bar, "previous_cmf20"), _num(bar, "cmf20", "CMF20")
        prev_obv, now_obv = _num(bar, "previous_obv_slope_15d"), _num(bar, "obv_slope_15d", "OBV_Slope_15d")
        if prev_cmf is not None and now_cmf is not None and now_cmf < prev_cmf: warnings.append("CMF20 is weakening after breakout")
        if prev_obv is not None and now_obv is not None and now_obv < prev_obv: warnings.append("OBV slope is weakening after breakout")
        return {"status": "Failed Breakout", "warning": warnings, "resistance": prior_resistance}
    resistance = _num(bar, "resistance", "resistance_20", "Resistance_20")
    volume_ratio = _num(bar, "volume_ratio", "Volume_Ratio")
    if volume_ratio is None:
        vol, vol_ma = _num(bar, "volume", "Volume"), _num(bar, "vol_ma20", "Vol_MA20")
        volume_ratio = vol / vol_ma if vol is not None and vol_ma and vol_ma > 0 else None
    ema10, ema20 = _num(bar, "ema10", "EMA10"), _num(bar, "ema20", "EMA20")
    cmf, obv = _num(bar, "cmf20", "CMF20"), _num(bar, "obv_slope_15d", "OBV_Slope_15d")
    if close is None or resistance is None:
        return {"status": "Breakout Pending Confirmation", "warning": ["Missing close or historical resistance"], "resistance": resistance}
    pierced = high is not None and high > resistance
    held = close > resistance
    if pierced and not held:
        return {"status": "Failed Breakout", "warning": ["Intraday high broke resistance but close finished back below it"], "resistance": resistance}
    if not held:
        return {"status": "No Breakout", "warning": [], "resistance": resistance}
    reasons = []
    if volume_ratio is None or volume_ratio < volume_multiple:
        reasons.append("Breakout volume did not meet threshold")
    if ema10 is None or ema20 is None or ema10 <= ema20:
        reasons.append("EMA10 is not above EMA20")
    if cmf is None or cmf <= 0:
        reasons.append("CMF20 is not positive")
    if obv is None or obv <= 0:
        reasons.append("OBV slope is not positive")
    if reasons:
        return {"status": "Potential Breakout", "warning": reasons, "resistance": resistance}
    if follow_through is None:
        return {"status": "Breakout Pending Confirmation", "warning": ["Breakout bar passed; next completed session is required for follow-through"], "resistance": resistance}
    ft_close = _num(follow_through, "close", "Close")
    ft_volume = _num(follow_through, "volume", "Volume")
    ft_vol_ma = _num(follow_through, "vol_ma20", "Vol_MA20")
    if ft_close is not None and ft_close > resistance and ft_volume is not None and ft_vol_ma is not None and ft_vol_ma > 0 and ft_volume >= ft_vol_ma:
        return {"status": "Confirmed Breakout", "warning": [], "resistance": resistance}
    return {"status": "Failed Breakout", "warning": ["Next session failed to hold above resistance with supporting volume"], "resistance": resistance}


def accumulation_quality(data: Mapping[str, Any]) -> dict[str, Any]:
    cmf = _num(data, "cmf20", "CMF20")
    obv = _num(data, "obv_slope_15d", "OBV_Slope_15d")
    absorption = _num(data, "float_absorption_pct", "Float_Absorption_Pct")
    net = _num(data, "net_money_flow_volume_20d", "Net_Money_Flow_Volume_20d", "net_accumulated_shares_20d", "Net_Accumulated_Shares_20d")
    updown = _num(data, "up_down_vol_ratio_15d", "Up_Down_Vol_Ratio_15d")
    parts: dict[str, Any] = {}
    reasons: list[str] = []
    parts["cmf20"] = None if cmf is None else round(_clamp((cmf + 0.2) / 0.6 * 100), 1)
    parts["obv_slope_15d"] = None if obv is None else (100.0 if obv > 0 else 0.0 if obv < 0 else 50.0)
    parts["float_absorption"] = None if absorption is None else round(_clamp(absorption / 5.0 * 100), 1)
    parts["net_money_flow_volume_20d_proxy"] = None if net is None else (100.0 if net > 0 else 0.0 if net < 0 else 50.0)
    parts["up_down_volume_ratio_15d"] = None if updown is None else round(_clamp(updown / 2.0 * 100), 1)
    weights = {"cmf20": 25, "obv_slope_15d": 25, "float_absorption": 20, "net_money_flow_volume_20d_proxy": 15, "up_down_volume_ratio_15d": 15}
    available = [(parts[k], w) for k, w in weights.items() if parts[k] is not None]
    coverage = sum(w for _, w in available)
    score = (sum(float(v) * w for v, w in available) / coverage * coverage / 100.0) if coverage else None
    # score is intentionally coverage-adjusted: missing inputs cannot silently produce a full score.
    if cmf is not None: reasons.append(f"CMF20 {'positive' if cmf > 0 else 'negative' if cmf < 0 else 'neutral'} ({cmf:.3f})")
    if obv is not None: reasons.append(f"OBV slope 15d {'positive' if obv > 0 else 'negative' if obv < 0 else 'flat'}")
    if absorption is None: reasons.append("Float Shares / Float Absorption: N/A (not treated as 0%)")
    else: reasons.append(f"Float Absorption {absorption:.2f}% ({data.get('float_source', 'source unknown')})")
    if net is not None: reasons.append(f"20-day net Money Flow Volume proxy {net:,.0f} (not actual net shares / not proof of large-investor accumulation)")
    if updown is not None: reasons.append(f"Up/Down Volume Ratio 15d {updown:.2f}")
    return {"score": round(score, 1) if score is not None else None, "coverage_pct": round(coverage, 1), "components": parts, "reasons": reasons}


def _data_quality(data: Mapping[str, Any]) -> dict[str, Any]:
    fields = [
        ("close", "close", "Close"), ("ema10", "ema10", "EMA10"), ("ema20", "ema20", "EMA20"),
        ("ema50", "ema50", "EMA50"), ("ema200", "ema200", "EMA200"), ("atr14", "atr14_thb", "ATR14"),
        ("volume", "volume", "Volume"), ("volume_ma20", "vol_ma20", "Vol_MA20"),
        ("resistance", "resistance", "resistance_20", "Resistance_20"), ("cmf20", "cmf20", "CMF20"),
        ("obv_slope", "obv_slope_15d", "OBV_Slope_15d"), ("net_accumulated", "net_money_flow_volume_20d", "Net_Money_Flow_Volume_20d", "net_accumulated_shares_20d", "Net_Accumulated_Shares_20d"),
        ("up_down_volume", "up_down_vol_ratio_15d", "Up_Down_Vol_Ratio_15d"),
        ("float_absorption", "float_absorption_pct", "Float_Absorption_Pct"),
    ]
    present = [name for name, *keys in fields if _num(data, *keys) is not None]
    missing = [name for name, *keys in fields if _num(data, *keys) is None]
    return {"score": round(len(present) / len(fields) * 100, 1), "coverage_pct": round(len(present) / len(fields) * 100, 1), "present": present, "missing": missing}


def _trend_score(data: Mapping[str, Any], breakout_status: str) -> tuple[float, list[str]]:
    score, total = 0.0, 0.0
    reasons: list[str] = []
    close = _num(data, "close", "Close")
    emas = [_num(data, k.lower(), k) for k in ("EMA10", "EMA20", "EMA50", "EMA200")]
    if all(x is not None for x in emas):
        total += 35
        score += 35 if emas[0] > emas[1] > emas[2] > emas[3] else 22 if emas[0] > emas[1] and emas[1] > emas[2] else 10 if emas[0] > emas[1] else 0
        if close is not None and all(close > x for x in emas): score += 10
        total += 10
        reasons.append("EMA alignment and price location evaluated")
    cmf = _num(data, "cmf20", "CMF20")
    obv = _num(data, "obv_slope_15d", "OBV_Slope_15d")
    if cmf is not None: total += 15; score += 15 if cmf > 0 else 0; reasons.append(f"CMF20={cmf:.3f}")
    if obv is not None: total += 15; score += 15 if obv > 0 else 0; reasons.append("OBV slope positive" if obv > 0 else "OBV slope not positive")
    vr = _num(data, "volume_ratio", "Volume_Ratio")
    if vr is None:
        vol, ma = _num(data, "volume", "Volume"), _num(data, "vol_ma20", "Vol_MA20")
        vr = vol / ma if vol is not None and ma and ma > 0 else None
    if vr is not None: total += 10; score += 10 if vr >= 1 else 5 if vr >= 0.8 else 0
    if breakout_status == "Confirmed Breakout": score += 15; total += 15
    elif breakout_status == "Breakout Pending Confirmation": score += 8; total += 15
    elif breakout_status == "Potential Breakout": score += 5; total += 15
    elif breakout_status == "Failed Breakout": total += 15
    return round(score / total * 100, 1) if total else 0.0, reasons


def evaluate_decision(data: Mapping[str, Any], config: Mapping[str, Any] | None = None,
                      follow_through: Mapping[str, Any] | None = None) -> dict[str, Any]:
    cfg = config or load_config()
    t = cfg["thresholds"]
    close = _num(data, "current_price", "close", "Close")
    entry_hint = _num(data, "entry_price", "suggested_entry", "Entry")
    atr = _num(data, "atr14_thb", "ATR14")
    ema10, ema20 = _num(data, "ema10", "EMA10"), _num(data, "ema20", "EMA20")
    resistance = _num(data, "resistance", "resistance_20", "Resistance_20")
    breakout = evaluate_breakout(data, follow_through, float(t["breakout_volume_ratio"]))
    accumulation = accumulation_quality(data)
    dq = _data_quality(data)
    trend, trend_reasons = _trend_score(data, breakout["status"])

    # Current executable reference price is used for all RR / net-profit math.
    actual_entry = close
    sl_hint = _num(data, "stop_loss", "Stop_Loss")
    tp_hint = _num(data, "take_profit", "Take_Profit")
    stop = sl_hint if sl_hint is not None and close is not None and 0 < sl_hint < close else (close - max(atr or 0, close * 0.035) if close else None)
    target = tp_hint if tp_hint is not None and close is not None and tp_hint > close else (close + 1.5 * atr if close and atr else None)
    risk = (actual_entry - stop) if actual_entry is not None and stop is not None else None
    reward = (target - actual_entry) if actual_entry is not None and target is not None else None
    rr = reward / risk if risk and risk > 0 and reward is not None and reward > 0 else None
    fee_pct = float(t["round_trip_fee_pct"])
    net_profit = (float(t["portfolio_thb"]) * ((reward / actual_entry) - fee_pct / 100.0)) if reward is not None and actual_entry and actual_entry > 0 else None

    entry_score, entry_reasons = 100.0, []
    if close is None: entry_score = 0; entry_reasons.append("Current price unavailable")
    if close is not None and entry_hint is not None and entry_hint > 0:
        premium = (close / entry_hint - 1) * 100
        if premium > 0:
            entry_score -= _clamp(premium * 8, 0, 60)
        entry_reasons.append(f"Current price vs suggested entry: {premium:+.2f}%")
        if premium > float(t["overextension_vs_entry_pct"]): entry_reasons.append("Price is extended above suggested entry")
    if close is not None and ema10:
        d10 = (close / ema10 - 1) * 100
        if d10 > float(t["max_ema10_distance_pct"]): entry_score -= _clamp((d10 - float(t["max_ema10_distance_pct"])) * 5, 0, 30)
        entry_reasons.append(f"Distance from EMA10: {d10:+.2f}%")
    if close is not None and ema20:
        d20 = (close / ema20 - 1) * 100
        if d20 > float(t["max_ema20_distance_pct"]): entry_score -= _clamp((d20 - float(t["max_ema20_distance_pct"])) * 3, 0, 20)
        entry_reasons.append(f"Distance from EMA20: {d20:+.2f}%")
    atr_pct = (atr / close * 100) if atr is not None and close else None
    if atr_pct is not None:
        if atr_pct > 8: entry_score -= min(20, (atr_pct - 8) * 2)
        entry_reasons.append(f"ATR14 volatility: {atr_pct:.2f}%")
    ema10_distance_pct = ((close / ema10 - 1) * 100) if close is not None and ema10 else None
    ema20_distance_pct = ((close / ema20 - 1) * 100) if close is not None and ema20 else None
    resistance_distance_pct = ((close / resistance - 1) * 100) if close is not None and resistance else None
    if resistance_distance_pct is not None and resistance_distance_pct > 3:
        entry_score -= _clamp((resistance_distance_pct - 3) * 4, 0, 20)
        entry_reasons.append(f"Price is {resistance_distance_pct:.2f}% above resistance reference")
    stop_distance_pct = (risk / actual_entry * 100) if risk is not None and actual_entry else None
    target_potential_pct = (reward / actual_entry * 100) if reward is not None and actual_entry else None
    if stop_distance_pct is not None and stop_distance_pct > 6:
        entry_score -= min(20, (stop_distance_pct - 6) * 3)
        entry_reasons.append(f"Stop-loss distance is wide: {stop_distance_pct:.2f}%")
    if rr is not None:
        entry_score += 10 if rr >= float(t["buy_min_risk_reward"]) else -min(40, (float(t["buy_min_risk_reward"]) - rr) * 25)
        entry_reasons.append(f"Risk/Reward at current price: {rr:.2f}:1")
    else:
        entry_score -= 25; entry_reasons.append("Risk/Reward cannot be calculated from valid current-price levels")
    if breakout["status"] == "Failed Breakout": entry_score -= 25
    elif breakout["status"] == "Breakout Pending Confirmation": entry_score -= 8
    elif breakout["status"] == "Potential Breakout": entry_score -= 12
    entry_score = round(_clamp(entry_score), 1)

    fundamental = _num(data, "fundamental_quality_score")
    if fundamental is None:
        # Fundamental score is explicitly unavailable unless financial inputs exist.
        roe = _num(data, "roe_pct"); debt = _num(data, "debt_to_equity"); growth = _num(data, "revenue_growth_pct")
        if roe is not None and debt is not None and growth is not None:
            fundamental = round((_clamp((roe + 5) / 25 * 50) + _clamp((growth + 10) / 30 * 30) + _clamp(20 - debt / 5 * 20)) , 1)
    sentiment = str(data.get("news_sentiment", "Neutral"))
    news_score = {"Positive_Strong": 90.0, "Positive_Weak": 65.0, "Neutral": 50.0, "Negative": 15.0}.get(sentiment, _num(data, "news_catalyst_score"))
    rr_score = _clamp((rr or 0) / 3 * 100)
    # Stock quality is deliberately conservative when fundamentals are absent.
    q_items = [(fundamental, 0.8), (news_score, 0.2)]
    q_avail = [(v, w) for v, w in q_items if v is not None]
    q_coverage = sum(w for _, w in q_avail)
    stock_quality = (sum(v * w for v, w in q_avail) / q_coverage * q_coverage) if q_coverage else None

    scores = {
        "fundamental_quality_score": round(fundamental, 1) if fundamental is not None else None,
        "news_catalyst_score": round(news_score, 1) if news_score is not None else None,
        "trend_strength_score": trend,
        "accumulation_quality_score": accumulation["score"],
        "entry_quality_score": entry_score,
        "risk_reward_score": round(rr_score, 1) if rr is not None else None,
        "data_quality_score": dq["score"],
        "stock_quality_score": round(stock_quality, 1) if stock_quality is not None else None,
    }

    downtrend = False
    emas_all = [ema10, ema20, _num(data, "ema50", "EMA50"), _num(data, "ema200", "EMA200")]
    cmf = _num(data, "cmf20", "CMF20"); obv = _num(data, "obv_slope_15d", "OBV_Slope_15d")
    if close is not None and all(x is not None for x in emas_all):
        downtrend = all(close < x for x in emas_all) and cmf is not None and cmf < 0 and obv is not None and obv < 0
    reasons: list[str] = []
    warnings = list(breakout["warning"])
    if dq["missing"]: warnings.append("Missing data: " + ", ".join(dq["missing"]))
    if accumulation["coverage_pct"] < 100: warnings.append(f"Accumulation input coverage {accumulation['coverage_pct']:.0f}%")
    if fundamental is None: warnings.append("Fundamental Quality: N/A (financial statement inputs not supplied)")
    if downtrend:
        decision = "AVOID"; reasons.append("Price is below EMA10/20/50/200 while CMF20 and OBV slope are negative")
    elif breakout["status"] == "Failed Breakout":
        decision = "AVOID"; reasons.append("Failed Breakout detected")
    elif dq["score"] < float(t["buy_min_data_quality"]) or close is None:
        decision = "AVOID"; reasons.append("Insufficient market data coverage for a reliable decision")
    elif breakout["status"] in {"Breakout Pending Confirmation", "Potential Breakout"}:
        decision = "WAIT"; reasons.append("Breakout conditions are not fully confirmed; wait for volume / trend / next-session evidence")
    elif entry_hint is not None and close is not None and (close / entry_hint - 1) * 100 > float(t["overextension_vs_entry_pct"]):
        decision = "WAIT"; reasons.append("Trend may be strong, but current price is extended above suggested entry")
    elif trend >= float(t["buy_min_trend_strength"]) and entry_score >= float(t["buy_min_entry_quality"]) and rr is not None and rr >= float(t["buy_min_risk_reward"]) and (stock_quality or 0) >= float(t["buy_min_stock_quality"]):
        decision = "BUY"; reasons.append("Trend, entry quality, stock quality and current-price Risk/Reward pass thresholds")
    elif trend < 40:
        decision = "AVOID"; reasons.append("Trend strength is weak")
    else:
        decision = "WAIT"; reasons.append("Trend/setup is not sufficient for a risk-adjusted BUY at the current price")
    if rr is not None and rr < float(t["buy_min_risk_reward"]): reasons.append(f"Risk/Reward {rr:.2f}:1 is below {float(t['buy_min_risk_reward']):.2f}:1 threshold")
    if entry_score < float(t["buy_min_entry_quality"]): reasons.append(f"Entry Quality {entry_score:.1f} is below BUY threshold")
    reasons.extend(entry_reasons[:4])
    reasons.extend(trend_reasons[:3])

    return {
        **scores,
        "decision": decision,
        "decision_reasons": reasons,
        "false_breakout_warnings": warnings,
        "breakout_confirmation_status": breakout["status"],
        "breakout_resistance": breakout.get("resistance"),
        "accumulation_components": accumulation["components"],
        "accumulation_reasons": accumulation["reasons"],
        "accumulation_data_coverage_pct": accumulation["coverage_pct"],
        "data_quality_coverage_pct": dq["coverage_pct"],
        "missing_data": dq["missing"],
        "current_price": close,
        "suggested_entry_zone": [round(entry_hint, 4), round(entry_hint * 1.01, 4)] if entry_hint else None,
        "validated_entry_price": round(actual_entry, 4) if actual_entry else None,
        "validated_stop_loss": round(stop, 4) if stop else None,
        "validated_take_profit": round(target, 4) if target else None,
        "risk_reward_ratio": round(rr, 2) if rr is not None else None,
        "stop_loss_distance_pct": round(stop_distance_pct, 2) if stop_distance_pct is not None else None,
        "take_profit_potential_pct": round(target_potential_pct, 2) if target_potential_pct is not None else None,
        "ema10_distance_pct": round(ema10_distance_pct, 2) if ema10_distance_pct is not None else None,
        "ema20_distance_pct": round(ema20_distance_pct, 2) if ema20_distance_pct is not None else None,
        "resistance_distance_pct": round(resistance_distance_pct, 2) if resistance_distance_pct is not None else None,
        "expected_net_profit_thb_at_tp": round(net_profit, 2) if net_profit is not None else None,
        "ranking_score": _ranking_score(scores, cfg),
    }


def _ranking_score(scores: Mapping[str, Any], cfg: Mapping[str, Any]) -> float:
    mapping = {
        "fundamental_quality": "fundamental_quality_score", "news_catalyst": "news_catalyst_score",
        "trend_strength": "trend_strength_score", "accumulation_quality": "accumulation_quality_score",
        "entry_quality": "entry_quality_score", "risk_reward": "risk_reward_score", "data_quality": "data_quality_score",
    }
    total = 0.0
    for weight_key, score_key in mapping.items():
        val = scores.get(score_key)
        if val is not None:
            total += float(cfg["weights"][weight_key]) * _clamp(float(val)) / 100.0
    return round(total, 2)
