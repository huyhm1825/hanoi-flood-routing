import numpy as np
from research.replay import select_examples


def test_example_selection_includes_errors_and_ignores_input_row_order():
    times=np.array([900,0,300,600])*10**9
    deployments=np.array(['a']*4)
    truth=np.array([False,True,True,False]);alarm=np.array([False,True,False,True])
    choices=dict(select_examples(times,deployments,truth,alarm))
    assert choices=={'detected':1,'false_alarm':3,'missed':2,'dry':0}
    order=[2,0,3,1]
    other=dict(select_examples(times[order],deployments[order],truth[order],alarm[order]))
    assert {k:times[order][v] for k,v in other.items()}=={k:times[v] for k,v in choices.items()}


def test_example_selection_omits_nonexistent_errors_and_exposes_gaps():
    times=np.array([0,900])*10**9
    choices=dict(select_examples(times,np.array(['a','a']),np.array([False,False]),np.array([False,False])))
    assert choices=={'dry':0,'gap':0}
