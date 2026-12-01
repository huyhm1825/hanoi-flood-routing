"""Shared feature contract. Legacy ratio_to_danger always means depth / 30 cm."""
import numpy as np

REFERENCE_DEPTH_CM = 30.0
HORIZONS = (15, 30)
FEATURE_NAMES = [
    "depth_current", "depth_lag_5m", "depth_lag_10m", "rate_5m",
    "rate_10m", "accel", "ratio_to_danger",
]


def build_features(current, lag_5, lag_10, *, elapsed_5m=5.0, elapsed_10m=10.0):
    current, lag_5, lag_10, elapsed_5m, elapsed_10m = np.broadcast_arrays(
        current, lag_5, lag_10, elapsed_5m, elapsed_10m,
    )
    if not all(np.isfinite(v).all() for v in (current, lag_5, lag_10, elapsed_5m, elapsed_10m)):
        raise ValueError("Features must be finite")
    if any((v < 0).any() for v in (current, lag_5, lag_10)):
        raise ValueError("Depths must be nonnegative")
    if (elapsed_5m <= 0).any() or (elapsed_10m <= elapsed_5m).any():
        raise ValueError("History timestamps must be ordered")
    rate_5 = (current - lag_5) / elapsed_5m
    rate_10 = (current - lag_10) / elapsed_10m
    return np.stack((current, lag_5, lag_10, rate_5, rate_10,
                     rate_5 - rate_10, current / REFERENCE_DEPTH_CM), axis=-1).astype(np.float32)
