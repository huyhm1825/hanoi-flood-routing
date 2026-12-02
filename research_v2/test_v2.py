import os
import numpy as np
import pytest
import joblib
from research.prepare import features_from_history
from research_v2.train import sample_weights,forecast
from research_v2.common import OUT,V1,read,digest

class Constant:
    def __init__(self,value):self.value=value
    def predict(self,X):return np.full(len(X),self.value,dtype=np.float32)

def test_delta_added_once_and_zero_kept():
    X=features_from_history([[20]*6,[0]*6])
    np.testing.assert_array_equal(forecast(Constant(-2),{'target':'delta'},X),[18,0])
    np.testing.assert_array_equal(forecast(Constant(0),{'target':'depth'},X),[0,0])

def test_weight_balance_uses_training_labels():
    weight,ratio=sample_weights(np.array([0,0,0,10]),'balanced')
    assert ratio==3 and weight[:3].sum()==weight[3]
    with pytest.raises(ValueError):sample_weights(np.zeros(4),'balanced')
    with pytest.raises(ValueError):sample_weights(np.array([0,10]),-1)

@pytest.mark.parametrize('X',[np.zeros((1,7)),np.full((1,17),np.nan),np.full((1,17),np.inf)])
def test_bad_feature_contract_is_rejected(X):
    with pytest.raises(ValueError):forecast(Constant(0),{'target':'depth'},X)

@pytest.mark.skipif(os.getenv('RUN_FULL_RESEARCH_ARTIFACT_TESTS') != '1',
                   reason='Set RUN_FULL_RESEARCH_ARTIFACT_TESTS=1 with the full FloodNet v1/v2 training artifacts; not included in the portable distribution')
def test_saved_model_matches_validation_and_error_cases():
    selection=read(OUT/'models/selection_lock.json');identifier=selection['best_validation_model']
    folder=OUT/'models'/identifier;report=read(folder/'validation.json')
    assert digest(folder/'model.joblib')==report['model_sha256']
    assert selection['seen_test_exploratory'] and not selection['test_used_for_selection']
    model=joblib.load(folder/'model.joblib')
    with np.load(V1/'windows.npz',allow_pickle=False) as data, np.load(folder/'validation_predictions.npz') as saved:
        indices=saved['row_index']; y=data['y'][indices]
        positions=np.r_[np.flatnonzero(y>=10)[::37],np.flatnonzero(y<10)[::13500]]
        X=data['X'];actual=forecast(model,report['candidate'],X[indices[positions]])
        np.testing.assert_allclose(actual,saved['prediction'][positions],atol=1e-5,rtol=0)
        case=forecast(model,report['candidate'],X[[1639184]])[0]
        assert 97<case<99 # Artifact parity for the audited case, not a claim of physical accuracy.
