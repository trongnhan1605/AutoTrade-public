# PredictModel AE LiteFormer

Research-only model package for replacing the old `cryptopredictbot` training flow with an AE + LiteFormer multi-step forecast.

## Flow

1. Load 1h OHLCV candles from AutoTrade DB or from an Excel/CSV file.
2. Build log-relative features from the last `72` closed candles.
3. Train a convolutional autoencoder on feature windows.
4. Freeze the encoder and train a LiteFormer-style encoder model.
5. Forecast OHLC for the next `12` candles.
6. Use the completed model from a normal strategy file in `strategies/` for backtesting.

## Commands

Run from `Backend`:

```powershell
python -m strategies.predictModel.strategy train --provider binance --symbol BTCUSDT
python -m strategies.predictModel.strategy test --provider binance --symbol BTCUSDT
```

TensorFlow, scikit-learn, joblib, pandas, numpy, and openpyxl are required for train/test/predict.

Backtest entrypoint after training:

```powershell
python strategies/predict_model_ae_liteformer_12h_v1.py
```

## Notes

- This package does not publish anything to `strategies/live`.
- `predictModel` owns model training, model test metrics, artifacts, and forecast helper functions only.
- Backtest logic lives in `strategies/predict_model_ae_liteformer_12h_v1.py` so it follows the same layout as other strategies.
