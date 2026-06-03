from __future__ import annotations

from strategies.predictModel.modeling import require_ml


def build_lstm(window: int, n_features: int, horizon: int):
    _, _, layers, models, optimizers = require_ml()
    inp = layers.Input(shape=(window, n_features))
    x = layers.LSTM(64, return_sequences=True)(inp)
    x = layers.Dropout(0.15)(x)
    x = layers.LSTM(32)(x)
    x = layers.Dropout(0.15)(x)
    x = layers.Dense(64, activation="relu")(x)
    out = layers.Dense(horizon, name="forecast_close")(x)
    model = models.Model(inp, out, name="LSTM_Close")
    model.compile(optimizer=optimizers.Adam(1e-3), loss="mse", metrics=["mae"])
    return model


def build_bilstm(window: int, n_features: int, horizon: int):
    _, _, layers, models, optimizers = require_ml()
    inp = layers.Input(shape=(window, n_features))
    x = layers.Bidirectional(layers.LSTM(64, return_sequences=True))(inp)
    x = layers.Dropout(0.15)(x)
    x = layers.Bidirectional(layers.LSTM(32))(x)
    x = layers.Dropout(0.15)(x)
    x = layers.Dense(64, activation="relu")(x)
    out = layers.Dense(horizon, name="forecast_close")(x)
    model = models.Model(inp, out, name="BiLSTM_Close")
    model.compile(optimizer=optimizers.Adam(1e-3), loss="mse", metrics=["mae"])
    return model


def build_cnn_bilstm(window: int, n_features: int, horizon: int):
    _, _, layers, models, optimizers = require_ml()
    inp = layers.Input(shape=(window, n_features))
    x = layers.Conv1D(filters=64, kernel_size=3, padding="causal", activation="relu")(inp)
    x = layers.Conv1D(filters=64, kernel_size=3, padding="causal", activation="relu")(x)
    x = layers.MaxPooling1D(pool_size=2)(x)
    x = layers.Dropout(0.15)(x)
    x = layers.Bidirectional(layers.LSTM(64, return_sequences=True))(x)
    x = layers.Dropout(0.15)(x)
    x = layers.Bidirectional(layers.LSTM(32))(x)
    x = layers.Dense(64, activation="relu")(x)
    out = layers.Dense(horizon, name="forecast_close")(x)
    model = models.Model(inp, out, name="CNN_BiLSTM_Close")
    model.compile(optimizer=optimizers.Adam(1e-3), loss="mse", metrics=["mae"])
    return model
