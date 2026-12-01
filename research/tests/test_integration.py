import numpy as np
from research.integration import choose_deployments,score_decisions


def test_deployments_chosen_by_training_coverage_not_test_labels():
    data={'deployment_index':np.array([0,0,1,2,0,1,2,3]),'split':np.array([0,0,0,0,2,2,2,3]),
          'deployments':np.array(['z','b','a','legacy']),'y':np.arange(8)}
    assert [row['id'] for row in choose_deployments(data)]==['z','a','b']
    data['y']=data['y'][::-1]
    assert [row['id'] for row in choose_deployments(data)]==['z','a','b']


def test_outcomes_account_for_miss_false_detour_and_gaps():
    base={'id':'base','red_intersects':True,'red_exposure_m':80,'duration_s':100}
    safe={'id':'safe','red_intersects':False,'red_exposure_m':0,'duration_s':130}
    times=np.array([0,300,600,1500])*10**9
    row,details=score_decisions(times,[True,True,False,False],[False,True,True,False],base,safe)
    assert row['avoided_affected']==1 and row['missed_affected']==1 and row['needless_detour_dry']==1
    assert row['route_switches']==1 and row['consecutive_transitions']==2
    assert row['mean_extra_eta_s_on_returned']==15
    assert details['reference_hazard_exposure_m'].tolist()==[80,0,0,0]


def test_refusal_is_not_counted_as_successful_avoidance():
    base={'id':'base','red_intersects':True,'red_exposure_m':80,'duration_s':100}
    row,_=score_decisions(np.array([0,300])*10**9,[True,False],[True,True],base,None)
    assert row['avoided_affected']==0 and row['refused_affected']==1 and row['refusals']==2
    assert row['needless_detour_dry']==0 and row['mean_extra_eta_s_on_returned'] is None
