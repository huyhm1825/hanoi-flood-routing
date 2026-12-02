"""Candidate-limited route selection with depth-aware & clearance-sensitive budget ranking."""
import math
from numbers import Real

RANKING_VERSIONS = {
    "budget": "budget_depth_clearance_v2",
    "min_exposure": "depth_clearance_unbounded_v2",
    "fastest": "fastest_admissible_v1",
    "legacy_ep": "exposure_proximity_legacy_v1",
}


def _require_non_negative_finite(value, label: str, *, allow_zero: bool = True) -> float:
    if isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(value):
        raise ValueError(f"Invalid {label}")
    if allow_zero and value < 0:
        raise ValueError(f"Invalid {label}")
    if not allow_zero and value <= 0:
        raise ValueError(f"Invalid {label}")
    return float(value)


def rank_candidates(
    candidates,
    policy='budget',
    budget_s=120.0,
    *,
    clearance_penalty_s=30.0,
    vehicle_sensitivity=1.0,
):
    if policy not in ('fastest', 'min_exposure', 'budget'):
        raise ValueError('Unknown ranking policy')
    budget_s = _require_non_negative_finite(budget_s, 'detour budget')
    clr_pen = _require_non_negative_finite(clearance_penalty_s, 'clearance penalty')
    veh_factor = _require_non_negative_finite(vehicle_sensitivity, 'vehicle sensitivity', allow_zero=False)

    safe = [c for c in candidates if c['hard_safe']]
    for c in safe:
        for k in ('duration_s', 'distance_m', 'warning_exposure_m'):
            _require_non_negative_finite(c[k], f'candidate {k}')
        for opt_k in ('depth_weighted_exposure_m', 'clearance_risk'):
            if opt_k in c and c[opt_k] is not None:
                _require_non_negative_finite(c[opt_k], f'candidate {opt_k}')
        if c.get('clearance_risk') is not None and c['clearance_risk'] > 1:
            raise ValueError('clearance_risk must be in [0, 1]')
        if 'warning_intersects' in c and not isinstance(c['warning_intersects'], bool):
            raise ValueError('warning_intersects must be boolean')

    if not safe:
        return []
    fastest = min(c['duration_s'] for c in safe)
    if policy == 'budget':
        safe = [c for c in safe if c['duration_s'] <= fastest + budget_s]

    enriched = []
    for c in safe:
        extra_s = c['duration_s'] - fastest
        dwe = (
            c['depth_weighted_exposure_m']
            if c.get('depth_weighted_exposure_m') is not None
            else c['warning_exposure_m']
        )
        clr_risk = c.get('clearance_risk')
        clr_cost_s = clr_pen * veh_factor * clr_risk if (clr_risk is not None and clr_pen > 0) else 0.0
        effective_time_s = extra_s + clr_cost_s
        enriched.append({
            **c,
            'extra_duration_s_vs_fastest': extra_s,
            'fastest_admissible_duration_s': fastest,
            'clearance_penalty_s': clr_cost_s,
            'effective_time_cost_s': effective_time_s,
            '_rank_dwe': dwe,
            '_rank_intersects': c.get('warning_intersects', c['warning_exposure_m'] > 0 or dwe > 0),
        })

    if policy == 'fastest':
        ordered = sorted(enriched, key=lambda c: (c['duration_s'], c['distance_m'], c['id']))
    else:
        ordered = sorted(
            enriched,
            key=lambda c: (c['_rank_intersects'], c['_rank_dwe'], c['effective_time_cost_s'], c['duration_s'], c['distance_m'], c['id']),
        )
    for item in ordered:
        item.pop('_rank_dwe', None)
        item.pop('_rank_intersects', None)
    return ordered
