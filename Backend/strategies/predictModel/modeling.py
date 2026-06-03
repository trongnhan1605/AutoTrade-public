from __future__ import annotations

from typing import Any, Tuple

import numpy as np


def require_ml() -> Tuple[Any, Any, Any, Any]:
    try:
        import tensorflow as tf
        from tensorflow.keras import callbacks, layers, models, optimizers
    except ImportError as exc:
        raise RuntimeError(
            "PredictModel needs TensorFlow for train/test/predict. Install tensorflow before running this package."
        ) from exc
    return tf, callbacks, layers, models, optimizers


def build_conv_autoencoder_multivar(window: int, n_features: int, latent_dim: int = 32, dropout: float = 0.1):
    _, _, layers, models, optimizers = require_ml()
    inp = layers.Input(shape=(window, n_features))

    x = layers.Conv1D(64, 3, padding="same", activation="relu")(inp)
    x = layers.MaxPooling1D(2)(x)
    x = layers.Conv1D(128, 3, padding="same", activation="relu")(x)
    x = layers.MaxPooling1D(2)(x)
    x = layers.Dropout(dropout)(x)
    z = layers.Conv1D(latent_dim, 1, padding="same", activation=None, name="latent_seq")(x)

    x = layers.Conv1D(128, 3, padding="same", activation="relu")(z)
    x = layers.UpSampling1D(2)(x)
    x = layers.Conv1D(64, 3, padding="same", activation="relu")(x)
    x = layers.UpSampling1D(2)(x)
    out = layers.Conv1D(n_features, 3, padding="same", activation=None)(x)

    ae = models.Model(inp, out, name="ConvAE_Multivar")
    encoder = models.Model(inp, z, name="AE_Encoder_Multivar")
    ae.compile(optimizer=optimizers.Adam(1e-3), loss="mse")
    return ae, encoder


def make_causal_mask(seq_len: int) -> np.ndarray:
    return np.tril(np.ones((seq_len, seq_len), dtype=np.int32))[None, :, :]


def build_ae_liteformer_forecaster(
    *,
    ae_encoder: Any,
    window: int,
    n_features: int,
    horizon: int,
    latent_dim: int = 32,
    d_model: int = 128,
    n_heads: int = 8,
    n_layers: int = 4,
    d_ff: int = 512,
    dropout: float = 0.1,
):
    tf, _, layers, models, optimizers = require_ml()

    inp = layers.Input(shape=(window, n_features), name="X_window")
    z = ae_encoder(inp)
    x = layers.Dense(d_model)(z)

    seq_len = int(x.shape[1])
    pos = tf.range(start=0, limit=seq_len, delta=1)
    pos_emb = layers.Embedding(input_dim=2048, output_dim=d_model)(pos)
    x = x + pos_emb[None, :, :]
    x = layers.Dropout(dropout)(x)

    attn_mask = make_causal_mask(seq_len)
    for idx in range(n_layers):
        h = layers.LayerNormalization(epsilon=1e-6, name=f"tr_norm1_{idx}")(x)
        attn_out = layers.MultiHeadAttention(
            num_heads=n_heads,
            key_dim=max(8, d_model // n_heads),
            dropout=dropout,
            name=f"tr_mha_{idx}",
        )(h, h, attention_mask=attn_mask)
        attn_out = layers.Dropout(dropout, name=f"tr_attn_drop_{idx}")(attn_out)
        x = layers.Add(name=f"tr_attn_residual_{idx}")([x, attn_out])

        h2 = layers.LayerNormalization(epsilon=1e-6, name=f"tr_norm2_{idx}")(x)
        ffn_out = layers.Dense(d_ff, activation="relu", name=f"tr_ffn_dense1_{idx}")(h2)
        ffn_out = layers.Dropout(dropout, name=f"tr_ffn_drop_{idx}")(ffn_out)
        ffn_out = layers.Dense(d_model, name=f"tr_ffn_dense2_{idx}")(ffn_out)
        ffn_out = layers.Dropout(dropout, name=f"tr_ffn_out_drop_{idx}")(ffn_out)
        x = layers.Add(name=f"tr_ffn_residual_{idx}")([x, ffn_out])

    out = layers.Dense(horizon * 4, name="forecast")(x[:, -1, :])
    model = models.Model(inp, out, name="AE_LiteFormer_OHLC")
    model.compile(
        optimizer=optimizers.Adam(1e-3),
        loss=tf.keras.losses.Huber(delta=1.0),
        metrics=[tf.keras.metrics.MeanAbsoluteError(name="mae")],
    )
    return model
