"""Descriptive diagnostics after locked test; never tune models from this audit."""
import json
import numpy as np
import pandas as pd
from research.common import OUTPUT,digest,save_json,utc_now
from research.forecast import load_data


def describe(values):
    return {'n':len(values),'mean':float(np.mean(values)),'quantiles':dict(zip(['min','p50','p90','p95','p99','max'],
           np.quantile(values,[0,.5,.9,.95,.99,1]).astype(float).tolist()))} if len(values) else {'n':0}


def main():
    data=load_data();rows=[];summaries={}
    for code,cohort in enumerate(['train','validation','test','legacy_test']):
        indices=np.flatnonzero(data['split']==code);X=data['X'][indices];y=data['y'][indices];wet=y>=10
        summaries[cohort]={'reference':describe(y),'raw_current':describe(X[:,0]),'reference_wet':describe(y[wet]),
                           'raw_current_on_wet':describe(X[wet,0]),'wet_fraction':float(wet.mean()),
                           'raw_above10_reference_below10':int(((X[:,0]>=10)&~wet).sum())}
    selected=json.loads((OUTPUT/'forecast/selection_lock.json').read_text(encoding='utf-8'))
    for candidate in selected['selected_by_family'].values():
        cached=dict(np.load(OUTPUT/'forecast'/candidate/'test_predictions.npz',allow_pickle=False))
        indices=cached['row_index'];y=data['y'][indices];p=cached['prediction'];err=np.abs(y-p)
        top=np.argsort(-err,kind='stable')[:20]
        for pos in top:
            index=indices[pos]
            rows.append({'candidate':candidate,'row_index':int(index),'deployment':str(data['deployments'][data['deployment_index'][index]]),
                         'decision_at':pd.Timestamp(data['decision_ns'][index],tz='UTC').isoformat(),
                         'current_raw_cm':float(data['X'][index,0]),'reference_cm':float(y[pos]),
                         'prediction_cm':float(p[pos]),'absolute_error_cm':float(err[pos])})
    pd.DataFrame(rows).to_csv(OUTPUT/'largest_test_errors.csv',index=False)
    save_json(OUTPUT/'error_audit.json',{'at_utc':utc_now(),'cohorts':summaries,'dataset_sha256':digest(OUTPUT/'windows.npz'),
              'use':'post-hoc diagnostic only; no model/split changes',
              'interpretation':['Models optimize sample-weighted loss on highly imbalanced labels; balanced MAE is a different selection criterion.',
                                'Raw-input and filtered-reference discrepancies can contribute to large errors; individual causes require raw-sensor/event inspection.',
                                'Do not remove high-error test rows retrospectively or claim MAE alone demonstrates reliable flood warning.']})
    print(json.dumps(summaries,ensure_ascii=False),flush=True)


if __name__=='__main__':main()
