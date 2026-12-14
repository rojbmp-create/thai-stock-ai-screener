from pathlib import Path
import ast

ROOT = Path(__file__).resolve().parents[1]


def test_legacy_backtester_entrypoints_and_stage1_api_remain():
    backtest_source = (ROOT / "backtester.py").read_text(encoding="utf-8")
    screener_source = (ROOT / "screener.py").read_text(encoding="utf-8")
    backtest_tree = ast.parse(backtest_source)
    names = {node.name for node in backtest_tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
    assert "_simulate_symbol" in names
    assert "run_backtest" in names
    assert "evaluate_stage1_at_index" in screener_source
    assert "compute_indicators" in screener_source


def test_legacy_accumulated_field_is_kept_as_alias_for_compatibility():
    source = (ROOT / "screener.py").read_text(encoding="utf-8")
    assert 'out["Net_Accumulated_Shares_20d"] = out["Net_Money_Flow_Volume_20d"]' in source
