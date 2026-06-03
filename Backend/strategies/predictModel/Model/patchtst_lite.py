from __future__ import annotations

from strategies.predictModel.modeling import require_ml


def build_patchtst_lite(window: int, n_features: int, horizon: int, patch_len: int = 12, d_model: int = 64):
    tf, _, layers, models, optimizers = require_ml()
    if window % patch_len != 0:
        raise ValueError("window must be divisible by patch_len")
    n_patches = window // patch_len
    inp = layers.Input(shape=(window, n_features))
    x = layers.Reshape((n_patches, patch_len * n_features))(inp)
    x = layers.Dense(d_model)(x)
    pos = tf.range(start=0, limit=n_patches, delta=1)
    pos_emb = layers.Embedding(input_dim=512, output_dim=d_model)(pos)
    x = x + pos_emb[None, :, :]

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
    model = models.Model(inp, out, name="PatchTST_Lite_Close")
    model.compile(optimizer=optimizers.Adam(1e-3), loss="mse", metrics=["mae"])
    return model
