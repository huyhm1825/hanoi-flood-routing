"""Candidate-limited route selection; upstream geometry validation remains mandatory."""
import math


def rank_candidates(candidates, policy='budget', budget_s=120.0):
    if policy not in ('fastest', 'min_exposure', 'budget'):
        raise ValueError('Unknown ranking policy')
    if isinstance(budget_s, bool) or not math.isfinite(budget_s) or budget_s < 0:
        raise ValueError('Invalid detour budget')
    safe = [c for c in candidates if c['hard_safe']]
    for c in safe:
        if any(isinstance(c[k], bool) or not math.isfinite(c[k]) or c[k] < 0
               for k in ('duration_s', 'distance_m', 'warning_exposure_m')):
            raise ValueError('Invalid candidate measurement')
    if not safe:
        return []
    fastest = min(c['duration_s'] for c in safe)
    if policy == 'budget':
        safe = [c for c in safe if c['duration_s'] <= fastest + budget_s]
    keys = ('duration_s', 'distance_m', 'id') if policy == 'fastest' else (
        'warning_exposure_m', 'duration_s', 'distance_m', 'id')
    return [{**c, 'extra_duration_s_vs_fastest': c['duration_s'] - fastest,
             'fastest_admissible_duration_s': fastest}
            for c in sorted(safe, key=lambda c: tuple(c[k] for k in keys))]
