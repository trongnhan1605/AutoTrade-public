from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
import json
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional

import pandas as pd

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from DB import get_chart_data
from strategies.predictModel.strategy import PredictModelConfig, predict_sequences


STRATEGY_NAME = "PredictModel_AE_LiteFormer_12H_V1"
REPORT_PREFIX = "predict_model_ae_liteformer_12h_v1"
PROVIDER = "binance"
SYMBOL = "BTCUSDT"
SIGNAL_INTERVAL = "1h"
EXECUTION_INTERVAL = "15m"
ORDER_NOTIONAL_USD = 1000.0
ENTRY_THRESHOLD = 0.002
STOP_LOSS_PCT = 0.012
TAKE_PROFIT_PCT = 0.018


@dataclass(frozen=True)
class StrategyConfig:
    provider: str = PROVIDER
    symbol: str = SYMBOL
    signal_interval: str = SIGNAL_INTERVAL
    execution_interval: str = EXECUTION_INTERVAL
    entry_threshold: float = ENTRY_THRESHOLD
    stop_loss_pct: float = STOP_LOSS_PCT
    take_profit_pct: float = TAKE_PROFIT_PCT
    order_notional_usd: float = ORDER_NOTIONAL_USD
    forecast_split: str = "test"


def _to_dt(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value
    if value is None or pd.isna(value):
        return None
    try:
        return pd.to_datetime(value).to_pydatetime()
    except Exception:
        return None


def _to_float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _candle_time(candle: Dict[str, Any]) -> Any:
    return candle.get("Open_time") or candle.get("timestamp")


def _load_execution_candles(config: StrategyConfig) -> List[Dict[str, Any]]:
    candles = get_chart_data(
        provider=config.provider,
        interval=config.execution_interval,
        symbol=config.symbol,
        include_flags=False,
    )
    return sorted(candles or [], key=lambda c: _to_dt(_candle_time(c)) or datetime.min)


def _execution_window(signal_time: datetime, horizon: int) -> tuple[datetime, datetime]:
    start = signal_time + timedelta(hours=1)
    return start, start + timedelta(hours=horizon)


def _build_setups(forecasts: pd.DataFrame, config: StrategyConfig, horizon: int) -> List[Dict[str, Any]]:
    setups: List[Dict[str, Any]] = []
    for signal_time, group in forecasts.groupby("signal_time", sort=True):
        group = group.sort_values("step")
        first = group[group["step"] == 1]
        last = group[group["step"] == horizon]
        if first.empty or last.empty:
            continue

        signal_dt = _to_dt(signal_time)
        if signal_dt is None:
            continue

        base_close = _to_float(group.iloc[0].get("base_close"))
        predicted_open = _to_float(first.iloc[0].get("Predicted Open"))
        predicted_close = _to_float(last.iloc[0].get("Predicted Close"))
        if base_close <= 0:
            continue

        predicted_move = (predicted_close - base_close) / base_close
        if abs(predicted_move) < config.entry_threshold:
            continue

        direction = "LONG" if predicted_move > 0 else "SHORT"
        entry = predicted_open if predicted_open > 0 else base_close
        if direction == "LONG":
            stop = entry * (1.0 - config.stop_loss_pct)
            take_profit = entry * (1.0 + config.take_profit_pct)
        else:
            stop = entry * (1.0 + config.stop_loss_pct)
            take_profit = entry * (1.0 - config.take_profit_pct)

        activation_time, expiry_time = _execution_window(signal_dt, horizon)
        setups.append(
            {
                "signal_time": signal_dt,
                "activation_time": activation_time,
                "expiry_time": expiry_time,
                "direction": direction,
                "entry_price": round(entry, 4),
                "stop_price": round(stop, 4),
                "take_profit_price": round(take_profit, 4),
                "predicted_move_pct": round(predicted_move * 100.0, 4),
            }
        )
    return setups


def _resolve_trade(
    setup: Dict[str, Any],
    execution_candles: List[Dict[str, Any]],
    config: StrategyConfig,
) -> Optional[Dict[str, Any]]:
    direction = setup["direction"]
    entry = _to_float(setup["entry_price"])
    stop = _to_float(setup["stop_price"])
    take_profit = _to_float(setup["take_profit_price"])
    qty = config.order_notional_usd / entry if entry > 0 else 0.0
    start = setup["activation_time"]
    end = setup["expiry_time"]

    filled = False
    entry_time: Optional[datetime] = None
    last_seen = None

    for candle in execution_candles:
        candle_dt = _to_dt(_candle_time(candle))
        if candle_dt is None or candle_dt < start or candle_dt >= end:
            continue
        last_seen = candle
        high = _to_float(candle.get("High_price"))
        low = _to_float(candle.get("Low_price"))

        if not filled:
            if low <= entry <= high:
                filled = True
                entry_time = candle_dt
            else:
                continue

        if direction == "LONG":
            hit_stop = low <= stop
            hit_tp = high >= take_profit
            if hit_stop and hit_tp:
                exit_price, reason = stop, "BOTH_HIT_STOP_PRIORITY"
            elif hit_stop:
                exit_price, reason = stop, "STOP_LOSS"
            elif hit_tp:
                exit_price, reason = take_profit, "TAKE_PROFIT"
            else:
                continue
            pnl = (exit_price - entry) * qty
        else:
            hit_stop = high >= stop
            hit_tp = low <= take_profit
            if hit_stop and hit_tp:
                exit_price, reason = stop, "BOTH_HIT_STOP_PRIORITY"
            elif hit_stop:
                exit_price, reason = stop, "STOP_LOSS"
            elif hit_tp:
                exit_price, reason = take_profit, "TAKE_PROFIT"
            else:
                continue
            pnl = (entry - exit_price) * qty

        return _trade_row(setup, entry_time, candle_dt, exit_price, reason, qty, pnl)

    if filled and last_seen is not None:
        last_dt = _to_dt(_candle_time(last_seen))
        close = _to_float(last_seen.get("Close_price"))
        pnl = ((close - entry) if direction == "LONG" else (entry - close)) * qty
        return _trade_row(setup, entry_time, last_dt, close, "FORCED_CLOSE_HORIZON_END", qty, pnl)
    return None


def _trade_row(
    setup: Dict[str, Any],
    entry_time: Optional[datetime],
    exit_time: Optional[datetime],
    exit_price: float,
    exit_reason: str,
    quantity: float,
    net_pnl: float,
) -> Dict[str, Any]:
    return {
        "strategy": STRATEGY_NAME,
        "direction": setup["direction"],
        "signal_time": setup["signal_time"].isoformat(),
        "entry_time": entry_time.isoformat() if entry_time else None,
        "exit_time": exit_time.isoformat() if exit_time else None,
        "entry_price": setup["entry_price"],
        "exit_price": round(exit_price, 4),
        "stop_price": setup["stop_price"],
        "take_profit_price": setup["take_profit_price"],
        "exit_reason": exit_reason,
        "quantity": round(quantity, 8),
        "net_pnl": round(net_pnl, 4),
        "predicted_move_pct": setup["predicted_move_pct"],
    }


def _max_drawdown(values: List[float]) -> float:
    peak = values[0] if values else 0.0
    max_dd = 0.0
    for value in values:
        peak = max(peak, value)
        max_dd = max(max_dd, peak - value)
    return max_dd


def _performance(trades: List[Dict[str, Any]]) -> Dict[str, Any]:
    pnls = [_to_float(trade.get("net_pnl")) for trade in trades]
    gross_profit = sum(max(pnl, 0.0) for pnl in pnls)
    gross_loss = abs(sum(min(pnl, 0.0) for pnl in pnls))
    wins = sum(1 for pnl in pnls if pnl > 0)
    losses = sum(1 for pnl in pnls if pnl < 0)
    equity = [0.0]
    for pnl in pnls:
        equity.append(equity[-1] + pnl)
    return {
        "total_trades": len(trades),
        "win_trades": wins,
        "loss_trades": losses,
        "win_rate": round((wins / len(trades)) * 100.0, 4) if trades else 0.0,
        "gross_profit": round(gross_profit, 4),
        "gross_loss": round(gross_loss, 4),
        "net_profit": round(sum(pnls), 4),
        "profit_factor": round(gross_profit / gross_loss, 4) if gross_loss > 0 else 999.0,
        "max_drawdown": round(_max_drawdown(equity), 4),
        "profit_vs_1000_notional_pct": round((sum(pnls) / ORDER_NOTIONAL_USD) * 100.0, 4),
    }


def run_strategy(
    *,
    provider: str = PROVIDER,
    symbol: str = SYMBOL,
    signal_interval: str = SIGNAL_INTERVAL,
    execution_interval: str = EXECUTION_INTERVAL,
    entry_threshold: float = ENTRY_THRESHOLD,
    stop_loss_pct: float = STOP_LOSS_PCT,
    take_profit_pct: float = TAKE_PROFIT_PCT,
    order_notional_usd: float = ORDER_NOTIONAL_USD,
    forecast_split: str = "test",
    data_file: Optional[str] = None,
    keep_forecasts: bool = False,
) -> Dict[str, Any]:
    config = StrategyConfig(
        provider=provider,
        symbol=symbol,
        signal_interval=signal_interval,
        execution_interval=execution_interval,
        entry_threshold=entry_threshold,
        stop_loss_pct=stop_loss_pct,
        take_profit_pct=take_profit_pct,
        order_notional_usd=order_notional_usd,
        forecast_split=forecast_split,
    )
    model_config = PredictModelConfig(provider=provider, symbol=symbol, signal_interval=signal_interval)
    forecasts = predict_sequences(model_config, data_file=data_file, split=forecast_split)
    setups = _build_setups(forecasts, config, model_config.horizon)
    execution_candles = _load_execution_candles(config)
    trades = [
        trade
        for setup in setups
        if (trade := _resolve_trade(setup, execution_candles, config)) is not None
    ]
    summary = _performance(trades)
    return {
        "strategy": STRATEGY_NAME,
        "provider": provider,
        "symbol": symbol,
        "signal_interval": signal_interval,
        "execution_interval": execution_interval,
        "uses_db_flags": False,
        "summary": summary,
        "metrics": summary,
        "trades": trades,
        "forecasts": forecasts.to_dict("records") if keep_forecasts else [],
        "meta": {
            "config": asdict(config),
            "model_config": asdict(model_config),
            "forecast_rows": int(len(forecasts)),
            "setups": int(len(setups)),
            "strict_no_lookahead": True,
            "activation_rule": "Forecast uses closed 1h windows; entries can only fill from signal_time + 1h.",
            "fill_assumption": "15m range-based fill/exit. If SL and TP both hit in one candle, stop has priority.",
        },
    }


def main() -> None:
    result = run_strategy()
    report_dir = Path(__file__).resolve().parent / "reports"
    report_dir.mkdir(parents=True, exist_ok=True)
    report_path = report_dir / f"{REPORT_PREFIX}.json"
    trades_path = report_dir / f"{REPORT_PREFIX}_trades.csv"
    report_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    pd.DataFrame(result["trades"]).to_csv(trades_path, index=False)

    print("strategy=", STRATEGY_NAME)
    print("report=", report_path)
    print("trades=", trades_path)
    print("metrics=", json.dumps(result["metrics"], indent=2))


if __name__ == "__main__":
    main()
