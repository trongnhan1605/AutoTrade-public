from __future__ import annotations

from strategies.predictModel.modeling import require_ml


def build_nlinear(window: int, n_features: int, horizon: int):
    _, _, layers, models, optimizers = require_ml()
    inp = layers.Input(shape=(window, n_features))
    x = layers.Flatten()(inp)
    out = layers.Dense(horizon, name="forecast_close")(x)
    model = models.Model(inp, out, name="NLinear_Close")
    model.compile(optimizer=optimizers.Adam(1e-3), loss="mse", metrics=["mae"])
    return model


def build_dlinear(window: int, n_features: int, horizon: int):
    _, _, layers, models, optimizers = require_ml()
    inp = layers.Input(shape=(window, n_features))
    trend = layers.AveragePooling1D(pool_size=7, strides=1, padding="same")(inp)
    seasonal = layers.Subtract()([inp, trend])
    trend_out = layers.Dense(horizon)(layers.Flatten()(trend))
    seasonal_out = layers.Dense(horizon)(layers.Flatten()(seasonal))
    out = layers.Add(name="forecast_close")([trend_out, seasonal_out])
    model = models.Model(inp, out, name="DLinear_Close")
    model.compile(optimizer=optimizers.Adam(1e-3), loss="mse", metrics=["mae"])
    return model
