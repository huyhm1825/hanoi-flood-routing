"""Versioned research artifacts, independent from legacy web-serving joblib files."""
import json
from pathlib import Path
import shutil

import joblib
import numpy as np
import pandas as pd

from research.common import OUTPUT, digest, read_protocol, save_json, utc_now
from research.forecast import RUN, context_lock, predict
from research.prepare import aggregate_observations, features_from_history
from research.artifact_contract import completed_alert_context

BUNDLE = OUTPUT/'model_bundle_v1'


def export_bundle():
    context=context_lock()
    completed_alert_context(context)
    selected=json.loads((RUN/'selection_lock.json').read_text(encoding='utf-8'))
    if selected['context']!=context or not json.loads((RUN/'completion.json').read_text(encoding='utf-8'))['complete']:
        raise ValueError('Forecast run must finish with the current context')
    identifier=selected['best_validation_model']
    report=json.loads((RUN/identifier/'validation.json').read_text(encoding='utf-8'))
    threshold=json.loads((OUTPUT/'alerts/threshold_lock.json').read_text(encoding='utf-8'))
    if threshold['selected_regressor']!=identifier or threshold['context']['dataset_sha256']!=context['dataset_sha256']:
        raise ValueError('Classifier/forecaster bundle context mismatch')
    BUNDLE.mkdir(parents=True,exist_ok=True)
    files={}
    for source,name,expected in [(RUN/identifier/'model.joblib','regressor.joblib',report['model_sha256']),
                                 (OUTPUT/'alerts/classifier.joblib','classifier.joblib',threshold['classifier_sha256'])]:
        if expected is None:continue
        if digest(source)!=expected:raise ValueError('Model checksum mismatch')
        destination=BUNDLE/name
        if destination.exists() and digest(destination)!=expected:
            raise ValueError('Existing bundle differs; use another version')
        shutil.copy2(source,destination);files[name]=expected
    protocol=read_protocol()
    manifest={'schema_version':1,'bundle_id':'floodnet_research_v1','created_at_utc':utc_now(),
              'source':'FloodNet NYC 2020–2023','source_doi':protocol['source_doi'],'context':context,
              'regression_candidate':report['candidate'],'files':files,'feature_names':protocol['features'],
              'depth_unit':'cm','bin_minutes':5,'history_bins':6,'target_interval_minutes':[5,10],
              'target_definition':'Final processed observation in (t+5,t+10], not interval maximum',
              'threshold_cm':10,'classifier_threshold':threshold['classifier_threshold'],
              'hybrid_threshold':threshold['hybrid_threshold'],
              'calibration_status':'not_independently_calibrated',
              'deployment_status':'historical_replay_and_research_only; legacy +15/+30 models unchanged'}
    path=BUNDLE/'manifest.json'
    if path.exists():
        previous=json.loads(path.read_text(encoding='utf-8'))
        manifest['created_at_utc']=previous['created_at_utc']
        if manifest!=previous:raise ValueError('Existing bundle manifest differs')
    save_json(path,manifest)
    return manifest


class ResearchBundle:
    def __init__(self,directory=BUNDLE):
        directory=Path(directory)
        self.manifest=json.loads((directory/'manifest.json').read_text(encoding='utf-8'))
        m=self.manifest
        if (m['schema_version']!=1 or m['depth_unit']!='cm' or m['bin_minutes']!=5 or m['history_bins']!=6
                or m['target_interval_minutes']!=[5,10] or m['threshold_cm']!=10
                or m['feature_names']!=read_protocol()['features']):
            raise ValueError('Unsupported research feature/target contract')
        if any(name not in ('regressor.joblib','classifier.joblib') for name in m['files']):
            raise ValueError('Unsupported bundle artifact')
        for name,expected in m['files'].items():
            if digest(directory/name)!=expected:raise ValueError('Bundle artifact checksum mismatch')
        if 'classifier.joblib' not in m['files']:
            raise ValueError('Missing research classifier')
        self.regressor=joblib.load(directory/'regressor.joblib') if 'regressor.joblib' in m['files'] else None
        if self.regressor is None and m['regression_candidate']['family'] not in ('persistence','linear10'):
            raise ValueError('Missing research regressor')
        self.classifier=joblib.load(directory/'classifier.joblib')

    def predict_history(self,values,times,decision_at):
        """One deployment, six ordered bin ends t,t-5,...t-25. Never infer gaps."""
        at=pd.Timestamp(decision_at)
        if at.tzinfo is None or at.value%(5*60*10**9):
            raise ValueError('Decision must be a timezone-aware five-minute bin end')
        expected=pd.DatetimeIndex([at-pd.Timedelta(minutes=5*i) for i in range(6)])
        given=pd.DatetimeIndex(times)
        values=np.asarray(values,dtype=float)
        if values.shape!=(6,) or given.tz is None or not given.equals(expected):
            return {'status':'insufficient_history','prediction_cm':None}
        if not np.isfinite(values).all() or (values<0).any():
            return {'status':'invalid_history','prediction_cm':None}
        X=features_from_history(values.reshape(1,6))
        regression=float(predict(self.manifest['regression_candidate'],self.regressor,X)[0])
        probability=float(self.classifier.predict_proba(X)[0,1])
        if not np.isfinite(probability) or not 0<=probability<=1:
            raise ValueError('Invalid classifier probability')
        return {'status':'ready','prediction_cm':regression,'probability_10cm':probability,
                'regression_alert':regression>=10,'classifier_alert':probability>=self.manifest['classifier_threshold'],
                'hybrid_alert':regression>=10 or probability>=self.manifest['hybrid_threshold'],
                'target_interval_minutes':[5,10],'model_id':self.manifest['regression_candidate']['id']}

    def predict_observations(self,frame,decision_at):
        at=pd.Timestamp(decision_at)
        if at.tzinfo is None:raise ValueError('Decision timezone required')
        observed=pd.to_datetime(frame['time'],format='ISO8601',errors='coerce',utc=True)
        history=frame.loc[(observed<=at)&(observed>at-pd.Timedelta(minutes=30))].copy()
        if history.empty:return {'status':'insufficient_history','prediction_cm':None}
        if history.deployment_id.nunique()!=1:raise ValueError('Do not mix deployments')
        # Processed future labels are not needed to form the input bins.
        history['depth_proc_mm']=np.nan
        bins,_=aggregate_observations(history)
        times=pd.DatetimeIndex([at-pd.Timedelta(minutes=5*i) for i in range(6)])
        values=pd.Series(bins.depth_cm.to_numpy(),index=pd.DatetimeIndex(bins.bin_end)).reindex(times).to_numpy()
        return self.predict_history(values,times,at)


if __name__=='__main__':
    print(json.dumps(export_bundle(),ensure_ascii=False,indent=2))
