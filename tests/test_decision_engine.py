import copy

from decision_engine import (
    accumulation_quality,
    evaluate_breakout,
    evaluate_decision,
    load_config,
)


def strong_base():
    return {
        "symbol": "TEST.BK", "close": 100.0, "open": 99.0, "high": 102.0, "low": 98.0,
        "volume": 2_000_000, "vol_ma20": 1_000_000, "volume_ratio": 2.0,
        "resistance_20": 99.0, "ema10": 98.0, "ema20": 95.0, "ema50": 90.0, "ema200": 80.0,
        "atr14_thb": 2.0, "cmf20": 0.15, "obv_slope_15d": 50_000,
        "net_accumulated_shares_20d": 150_000, "float_shares": 10_000_000,
        "float_absorption_pct": 1.5, "float_source": "Yahoo Finance floatShares",
        "up_down_vol_ratio_15d": 2.5, "entry_price": 99.0, "stop_loss": 96.0,
        "take_profit": 108.0, "fundamental_quality_score": 80,
        "news_sentiment": "Positive_Strong", "setup_type": "Breakout",
    }


def follow_through():
    return {"close": 100.5, "volume": 1_200_000, "vol_ma20": 1_000_000}


def test_a_rbf_like_extended_breakout_is_wait_not_buy():
    data = strong_base()
    data.update({"close": 120.0, "high": 121.0, "resistance_20": 110.0,
                 "ema10": 110.0, "ema20": 105.0, "ema50": 100.0, "entry_price": 100.0,
                 "stop_loss": 95.0, "take_profit": 130.0, "atr14_thb": 3.0})
    result = evaluate_decision(data, follow_through={"close": 121.0, "volume": 1_200_000, "vol_ma20": 1_000_000})
    assert result["breakout_confirmation_status"] == "Confirmed Breakout"
    assert result["decision"] == "WAIT"
    assert result["entry_quality_score"] < 65


def test_b_strong_pullback_is_buy_candidate_when_rr_passes():
    data = strong_base()
    data.update({"close": 100.0, "high": 101.0, "low": 99.0, "resistance_20": 110.0,
                 "ema10": 102.0, "ema20": 99.0, "ema50": 95.0, "ema200": 80.0,
                 "volume": 800_000, "vol_ma20": 1_000_000, "volume_ratio": 0.8,
                 "entry_price": 100.0, "stop_loss": 97.0, "take_profit": 106.0,
                 "atr14_thb": 2.0, "setup_type": "Pullback"})
    result = evaluate_decision(data)
    assert result["decision"] == "BUY"
    assert result["risk_reward_ratio"] >= 1.5


def test_c_failed_breakout_has_warning_and_no_buy():
    data = strong_base()
    data.update({"high": 101.0, "close": 98.0, "resistance_20": 100.0})
    result = evaluate_decision(data)
    assert result["breakout_confirmation_status"] == "Failed Breakout"
    assert result["decision"] in {"WAIT", "AVOID"}
    assert result["false_breakout_warnings"]


def test_d_downtrend_is_avoid_even_if_ai_confidence_is_high():
    data = strong_base()
    data.update({"close": 10.0, "ema10": 11.0, "ema20": 12.0, "ema50": 13.0,
                 "ema200": 14.0, "cmf20": -0.3, "obv_slope_15d": -1_000_000,
                 "entry_price": 10.0, "stop_loss": 9.0, "take_profit": 12.0,
                 "confidence_pct": 99, "news_sentiment": "Positive_Strong"})
    result = evaluate_decision(data)
    assert result["decision"] == "AVOID"


def test_e_missing_float_is_na_and_reduces_coverage():
    data = strong_base()
    data["float_absorption_pct"] = None
    data["float_shares"] = None
    data["float_source"] = "Unavailable"
    accumulation = accumulation_quality(data)
    result = evaluate_decision(data)
    assert accumulation["components"]["float_absorption"] is None
    assert accumulation["coverage_pct"] < 100
    assert result["accumulation_quality_score"] is not None
    assert any("Float" in warning or "float" in warning for warning in result["false_breakout_warnings"])


def test_breakout_requires_follow_through_confirmation():
    data = strong_base()
    pending = evaluate_breakout(data)
    confirmed = evaluate_breakout(data, follow_through())
    assert pending["status"] == "Breakout Pending Confirmation"
    assert confirmed["status"] == "Confirmed Breakout"


def test_next_session_failure_marks_failed_breakout():
    data = strong_base()
    failed = evaluate_breakout(data, {"close": 98.0, "volume": 900_000, "vol_ma20": 1_000_000})
    assert failed["status"] == "Failed Breakout"


def test_risk_reward_uses_current_price_not_ai_entry():
    data = strong_base()
    data.update({"close": 105.0, "entry_price": 99.0, "stop_loss": 96.0, "take_profit": 108.0})
    result = evaluate_decision(data, follow_through=follow_through())
    assert result["validated_entry_price"] == 105.0
    assert result["risk_reward_ratio"] == 0.33


def test_config_weights_are_adjustable_and_must_sum_to_100(tmp_path):
    config = tmp_path / "config.json"
    config.write_text('{"weights":{"fundamental_quality":10,"news_catalyst":5,"trend_strength":30,"accumulation_quality":15,"entry_quality":25,"risk_reward":10,"data_quality":5}}', encoding="utf-8")
    assert load_config(config)["weights"]["trend_strength"] == 30
    config.write_text('{"weights":{"fundamental_quality":10}}', encoding="utf-8")
    try:
        load_config(config)
    except ValueError:
        pass
    else:
        raise AssertionError("Invalid weight total must raise ValueError")


def test_potential_breakout_when_volume_or_confirmation_filters_fail():
    data = strong_base()
    data["volume_ratio"] = 1.1
    result = evaluate_breakout(data)
    assert result["status"] == "Potential Breakout"
    assert any("volume" in x.lower() for x in result["warning"])


def test_breakout_reference_is_only_from_prior_bars_in_screener_source():
    from pathlib import Path
    source = (Path(__file__).resolve().parents[1] / "screener.py").read_text(encoding="utf-8")
    assert 'out.High.shift(1).rolling(20' in source
    assert 'out.iloc[start:i]' in source  # prior rows only; current row is excluded


def test_potential_breakout_decision_is_wait_not_buy():
    data = strong_base()
    data["volume_ratio"] = 1.1
    result = evaluate_decision(data)
    assert result["breakout_confirmation_status"] == "Potential Breakout"
    assert result["decision"] == "WAIT"
