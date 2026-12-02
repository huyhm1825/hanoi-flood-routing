"""Ranking-only references on common features; see protocol for adaptations.

Min-Max formula follows IOT-Nh-m-3 a42aff0. Geometry processing is deliberately
shared, so this reference does not claim parity with that entire application.
"""

def baseline(candidates, budget_s=120):
    safe=[c for c in candidates if c['hard_safe']]
    if not safe:return []
    fastest=min(c['duration_s'] for c in safe)
    return sorted((c for c in safe if c['duration_s']<=fastest+budget_s),
                  key=lambda c:(c['warning_exposure_m'],c['duration_s'],c['distance_m'],c['id']))


def minmax(candidates, weights=(0.6,0.25,0.15)):
    safe=[c for c in candidates if c['hard_safe']]
    if not safe:return []
    fastest=min(c['duration_s'] for c in safe)
    lo=min(c['depth_weighted_exposure_m'] for c in safe)
    hi=max(c['depth_weighted_exposure_m'] for c in safe)
    scored=[]
    for c in safe:
        exposure=(c['depth_weighted_exposure_m']-lo)/(hi-lo) if hi>lo else float(hi>0)
        score=weights[0]*exposure+weights[1]*c['clearance_risk']+weights[2]*(c['duration_s']-fastest)/max(fastest,1)
        scored.append({**c,'composite_score':score})
    return sorted(scored,key=lambda c:(c['composite_score'],c['depth_weighted_exposure_m'],c['duration_s'],c['distance_m'],c['id']))
