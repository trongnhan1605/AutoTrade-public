from __future__ import annotations

from strategies.predictModel.modeling import require_ml


def build_itransformer_lite(window: int, n_features: int, horizon: int, d_model: int = 64):
    _, _, layers, models, optimizers = require_ml()
    inp = layers.Input(shape=(window, n_features))
    x = layers.Permute((2, 1))(inp)
    x = layers.Dense(d_model)(x)

    for _ in range(2):
        h = layers.LayerNormalization(epsilon=1e-6)(x)
        attn = layers.MultiHeadAttention(num_heads=4, key_dim=16, dropout=0.1)(h, h)
        x = layers.Add()([x, layers.Dropout(0.1)(attn)])
        h2 = layers.LayerNormalization(epsilon=1e-6)(x)
        ff = layers.Dense(d_model * 2, activation="relu")(h2)
        ff = layers.Dropout(0.1)(ff)
        ff = layers.Dense(d_model)(ff)
        x = layers.Add()([x, layers.Dropout(0.1)(ff)])

    out = layers.Dense(horizon, name="forecast_close")(layers.Flatten()(x))
    model = models.Model(inp, out, name="iTransformer_Lite_Close")
    model.compile(optimizer=optimizers.Adam(1e-3), loss="mse", metrics=["mae"])
    return model
