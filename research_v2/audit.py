"""Post-hoc error diagnosis; does not remove rows or edit v1 artifacts."""
import json
import joblib
import numpy as np
import pandas as pd
import xgboost as xgb
from research.forecast import context_lock, load_data, predict
from research.prepare import features_from_history
from research_v2.common import OUT, V1, read, save_json, utc_now, verify_protected


def stats(y):
    return {'n': len(y), 'wet': int((y >= 10).sum()),
            'wet_fraction': float((y >= 10).mean()) if len(y) else None,
            'mean_cm': float(y.mean()) if len(y) else None,
            'median_cm': float(np.median(y)) if len(y) else None}


def main():
    context = context_lock()
    data = load_data()
    X, y = data['X'], data['y']
    train = data['split'] == 0
    OUT.mkdir(parents=True, exist_ok=True)
    parity = 0.
    for start in range(0, len(y), 100000):
        values = X[start:start+100000]
        parity = max(parity, float(np.max(np.abs(features_from_history(values[:, :6]) - values))))
    assert parity == 0, 'Stored feature computation does not match inference'
    rows, stations = [], []
    bounds = [0, 1, 10, 30, 60, 100, 150, float('inf')]
    for code, name in enumerate(['train','validation','test_seen','legacy_seen']):
        split = data['split'] == code
        for low, high in zip(bounds, bounds[1:]):
            for stable in [True, False]:
                mask = split & (X[:, 0] >= low) & (X[:, 0] < high) & ((X[:, 16] <= 2) == stable)
                rows.append({'cohort': name, 'raw_from_cm': low, 'raw_to_cm': high,
                             'range_le2_cm': stable, **stats(y[mask])})
        for dep in np.unique(data['deployment_index'][split]):
            mask = split & (data['deployment_index'] == dep)
            stations.append({'cohort': name, 'deployment': str(data['deployments'][dep]), **stats(y[mask]),
                             'high_raw_future_dry': int((mask & (X[:, 0] >= 10) & (y < 10)).sum())})
    pd.DataFrame(rows).to_csv(OUT/'regimes.csv', index=False)
    pd.DataFrame(stations).to_csv(OUT/'deployments.csv', index=False)
    case_indices = [1639184, 2050947]
    cases = []
    for index in case_indices:
        dep = data['deployment_index'][index]
        ns = data['decision_ns'][index]
        near = (data['deployment_index'] == dep) & (np.abs(data['decision_ns'] - ns) <= 3*3600*10**9)
        frame = pd.DataFrame({'row_index': np.flatnonzero(near), 'at': pd.to_datetime(data['decision_ns'][near],utc=True),
                              'raw_current_cm': X[near, 0], 'future_reference_cm': y[near]})
        frame.to_csv(OUT/f'case_{index}_windows.csv', index=False)
        same = train & (data['deployment_index'] == dep)
        close = train & (np.abs(X[:, 0] - X[index, 0]) <= 10) & (X[:, 16] <= 2)
        cases.append({'row_index':index,'deployment': str(data['deployments'][dep]),
                      'decision_at': pd.Timestamp(ns,tz='UTC').isoformat(), 'features': X[index].tolist(),
                      'target_cm': float(y[index]), 'same_station_train':stats(y[same]),
                      'similar_level_stable_train':stats(y[close]),
                      'same_station_similar_train':stats(y[close & same]), 'predictions':{}})
    parity_predictions = {}
    tree_splits = {}
    selection = read(V1/'forecast/selection_lock.json')
    for identifier in selection['selected_by_family'].values():
        folder = V1/'forecast'/identifier
        meta = read(folder/'validation.json')
        model = joblib.load(folder/'model.joblib') if meta['model_sha256'] else None
        values = predict(meta['candidate'], model, X[case_indices])
        saved = dict(np.load(folder/'test_predictions.npz', allow_pickle=False))
        positions = np.searchsorted(saved['row_index'], case_indices)
        assert np.array_equal(saved['row_index'][positions],case_indices)
        difference = float(np.max(np.abs(values-saved['prediction'][positions])))
        assert difference <= 1e-5
        parity_predictions[identifier] = difference
        for case, value in zip(cases,values): case['predictions'][identifier] = float(value)
        if identifier.startswith('xgb'):
            table = model.get_booster().trees_to_dataframe()
            splits = table[table['Feature'] != 'Leaf']
            tree_splits[identifier] = {feature:{'count': len(part), 'unique_thresholds': int(part['Split'].nunique()),
                                             'min':float(part['Split'].min()), 'max':float(part['Split'].max())}
                                      for feature,part in splits.groupby('Feature')}
        del model
    # Show the global histogram cuts used by the unweighted training recipe.
    quant = xgb.QuantileDMatrix(X[train], label=y[train], max_bin=256, nthread=4)
    pointers, cuts = quant.get_quantile_cut()
    quantiles = {str(i): [float(v) if np.isfinite(v) else str(v)
                          for v in cuts[int(pointers[i]):int(pointers[i+1])]] for i in range(X.shape[1])}
    save_json(OUT/'histogram_cuts_256.json', quantiles)
    print(json.dumps({'feature_max_abs_difference':parity,'case_prediction_parity':parity_predictions,
                      'cases':cases, 'depth_now_cut_count':len(quantiles['0']),
                      'depth_now_largest_cuts':quantiles['0'][-12:]}), flush=True)
    # Read two local source months to audit exact raw/processed target observations.
    from research.common import DATA
    source_cases = [('aug-2023', 'future_aqua_wildcat', '2023-08-24', '2023-08-27',1639184),
                    ('jul-2023', 'jolly_tender_squid', '2023-07-19', '2023-07-21',2050947)]
    raw_checks=[]
    for month, dep, start, end, index in source_cases:
        source = next(DATA.glob(f'*{month}.csv'))
        pieces=[]
        for chunk in pd.read_csv(source, usecols=['deployment_id','time','depth_raw_mm','depth_proc_mm'], chunksize=200000):
            selected = chunk[chunk['deployment_id'] == dep].copy()
            times = pd.to_datetime(selected['time'], format='ISO8601', utc=True)
            selected = selected[(times >= pd.Timestamp(start,tz='UTC')) & (times < pd.Timestamp(end,tz='UTC'))]
            if len(selected): pieces.append(selected)
        raw=pd.concat(pieces, ignore_index=True)
        raw.to_csv(OUT/f'case_{index}_source.csv', index=False)
        from research.prepare import aggregate_observations
        bins,_=aggregate_observations(raw)
        ns=data['decision_ns'][index];at=pd.Timestamp(ns,tz='UTC')
        history=[]
        for lag in range(6):
            found=bins[bins['bin_end']==at-pd.Timedelta(minutes=5*lag)]
            assert len(found)==1
            history.append(float(found.iloc[0]['depth_cm']))
        future=bins[bins['bin_end']==at+pd.Timedelta(minutes=10)]
        target=float(future.iloc[0]['reference_cm'])
        assert np.array_equal(np.asarray(history,dtype=np.float32), X[index,:6])
        assert np.float32(target)==y[index]
        raw_checks.append({'row_index':index,'source_file':source.name,'rows_exported':len(raw),
                           'raw_history_matches':True,'future_processed_target_matches':True,
                           'target_last_observation_at':str(future.iloc[0]['last_observation_at'])})
    save_json(OUT/'root_cause_audit.json', {'at_utc':utc_now(),'context':context,'posthoc_test_diagnosis':True,
              'feature_max_abs_difference':parity,'prediction_parity':parity_predictions,
              'cases':cases,'tree_split_summary':tree_splits,'source_reconstruction':raw_checks,
              'protected_files_verified':verify_protected(),
              'scope':'Hanoi IoT application; NYC external data; processed reference is not field truth.'})
    print(json.dumps({'audit_complete':True,'raw_reconstructions':raw_checks}),flush=True)


if __name__ == '__main__': main()
