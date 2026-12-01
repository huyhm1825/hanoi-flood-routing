import numpy as np
import pandas as pd
from research.bundle import ResearchBundle
from research.prepare import features_from_history


def fake_bundle():
    class Classifier:
        def predict_proba(self,X):return np.array([[.3,.7]])
    bundle=ResearchBundle.__new__(ResearchBundle)
    bundle.manifest={'regression_candidate':{'family':'linear10','id':'linear10'},'classifier_threshold':.6,'hybrid_threshold':.8}
    bundle.regressor=None;bundle.classifier=Classifier()
    return bundle


def test_feature_round_trip_from_saved_float32_history_is_exact():
    history=np.random.default_rng(4).uniform(0,500,(200,6))
    X=features_from_history(history)
    np.testing.assert_array_equal(features_from_history(X[:,:6]),X)


def test_bundle_validates_actual_time_gaps_and_preserves_zero():
    bundle=fake_bundle();at=pd.Timestamp('2023-01-10T12:00:00Z')
    times=pd.DatetimeIndex([at-pd.Timedelta(minutes=5*i) for i in range(6)])
    result=bundle.predict_history([0]*6,times,at)
    assert result['status']=='ready' and result['prediction_cm']==0
    assert result['classifier_alert'] is True and result['hybrid_alert'] is False
    changed=list(times);changed[2]-=pd.Timedelta(minutes=1)
    assert bundle.predict_history([0]*6,changed,at)['status']=='insufficient_history'
    assert bundle.predict_history([np.nan]*6,times,at)['status']=='invalid_history'


def test_observation_inference_cannot_use_future_raw_or_processed_labels():
    bundle=fake_bundle();at=pd.Timestamp('2023-01-10T12:00:00Z')
    frame=pd.DataFrame({'deployment_id':'A','time':pd.date_range(at-pd.Timedelta(minutes=29),periods=30,freq='min'),
                        'depth_raw_mm':0,'depth_proc_mm':99999})
    result=bundle.predict_observations(frame,at)
    future=pd.DataFrame({'deployment_id':['A'],'time':[at+pd.Timedelta(seconds=1)],'depth_raw_mm':[99999],'depth_proc_mm':[0]})
    combined=pd.concat([frame,future],ignore_index=True)
    assert bundle.predict_observations(combined,at)==result
    assert result['status']=='ready' and result['prediction_cm']==0
