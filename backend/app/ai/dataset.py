"""Controlled synthetic events, not observed Hanoi hydrology."""
import numpy as np

from app.ai.features import FEATURE_NAMES, build_features


def generate_synthetic_flood_data(n_events: int = 400, random_state: int = 42, *, return_events: bool = False):
    rng = np.random.RandomState(random_state)
    event_ids = []
    X_list = []
    y_15m_list = []
    y_30m_list = []
    y_danger_list = []

    for event_id in range(n_events):
        duration = rng.randint(60, 180)
        base_level = rng.uniform(0.0, 3.0)
        rain_peak_min = rng.randint(20, duration - 30)
        max_surge = rng.uniform(15.0, 55.0)

        depths = []
        for t in range(duration):
            if t <= rain_peak_min:
                progress = t / rain_peak_min
                depth = base_level + max_surge * (progress ** 2.2)
            else:
                drain_progress = (t - rain_peak_min) / (duration - rain_peak_min)
                depth = base_level + max_surge * np.exp(-2.5 * drain_progress)
            
            noise = rng.normal(0, 0.35)
            depth = max(0.0, depth + noise)
            depths.append(depth)

        for t in range(10, duration - 30):
            current = depths[t]
            lag_5 = depths[t - 5]
            lag_10 = depths[t - 10]
            
            target_15m = depths[t + 15]
            target_30m = depths[t + 30]
            danger = 1.0 if (target_15m >= 30.0 or target_30m >= 30.0) else 0.0
            
            X_list.append(build_features(current, lag_5, lag_10))
            event_ids.append(event_id)
            y_15m_list.append(target_15m)
            y_30m_list.append(target_30m)
            y_danger_list.append(danger)

    result = (
        np.array(X_list, dtype=np.float32),
        np.array(y_15m_list, dtype=np.float32),
        np.array(y_30m_list, dtype=np.float32),
        np.array(y_danger_list, dtype=np.float32),
    )
    return (*result, np.array(event_ids)) if return_events else result



if __name__ == "__main__":
    X, y15, y30, yd = generate_synthetic_flood_data(n_events=50)
    print(f"Generated {X.shape[0]} samples with {X.shape[1]} features.")
    print(f"Mean current depth: {X[:, 0].mean():.2f} cm")
    print(f"Mean 15m depth: {y15.mean():.2f} cm")
    print(f"Danger ratio: {yd.mean() * 100:.1f}%")
