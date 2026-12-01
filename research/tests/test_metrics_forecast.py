import numpy as np
import pytest

from research.forecast import candidates, experiment_config, make_model, predict
from research.metrics import classification_metrics, regression_metrics, select_threshold


def test_balanced_error_does_not_hide_floods_in_dry_majority():
    result = regression_metrics([0, 0, 0, 20], [1, 1, 1, 10])
    assert result['mae_cm'] == 3.25
    assert result['bmae_cm'] == 5.5
    assert regression_metrics([0], [0])['bmae_cm'] is None


def test_false_alarm_ratio_is_not_false_positive_rate():
    result = classification_metrics([1, 1, 0, 0, 0, 0], [1, 0, 1, 0, 0, 0])
    assert (result['tp'], result['fp'], result['fn'], result['tn']) == (1, 1, 1, 3)
    assert result['false_alarm_ratio'] == .5
    assert result['false_positive_rate'] == .25
    assert result['csi'] == pytest.approx(1/3)
    assert classification_metrics([0], [0])['precision'] is None


def test_threshold_can_be_chosen_for_hybrid_without_using_test():
    selected, _ = select_threshold([1, 0, 1, 0], [.8, .5, .1, .1], [.2, .6, .9], [0, 0, 1, 0])
    assert selected['threshold'] == .6
    assert selected['csi'] == 1
    with pytest.raises(ValueError):
        select_threshold([0], [.4], [.5])


def test_invalid_metrics_fail_instead_of_silently_dropping_rows():
    with pytest.raises(ValueError):
        regression_metrics([1, np.nan], [1, 2])
    with pytest.raises(ValueError):
        classification_metrics([1], [1], [2])


def test_baselines_horizon_and_nonnegative_contract():
    X = np.zeros((2, 17), dtype=np.float32)
    X[:, 0] = [3, 1]
    X[:, 7] = [.5, -1]
    np.testing.assert_array_equal(predict({'family': 'persistence'}, None, X), [3, 1])
    np.testing.assert_array_equal(predict({'family': 'linear10'}, None, X), [8, 0])


def test_five_families_and_real_estimators_smoke():
    config = experiment_config()
    records = candidates(config)
    assert len(set(r['family'] for r in records)) == 5
    X = np.random.default_rng(7).uniform(0, 30, size=(40, 17)).astype(np.float32)
    y = X[:, 0] * .8
    for record in records:
        record = {**record, 'params': {**record['params']}}
        if record['params']:
            record['params']['n_estimators'] = 3
        model = make_model(record)
        if model is not None:
            model.fit(X[:30], y[:30])
        values = predict(record, model, X[30:])
        assert len(values) == 10 and np.isfinite(values).all() and (values >= 0).all()


def test_run_resumes_without_refitting_and_locks_selection_before_test(tmp_path, monkeypatch):
    import json
    import research.forecast as pipeline
    config = experiment_config()
    config['rf_common']['n_estimators'] = 3
    config['xgb_common']['n_estimators'] = 3
    monkeypatch.setattr(pipeline, 'OUTPUT', tmp_path)
    monkeypatch.setattr(pipeline, 'RUN', tmp_path / 'forecast')
    X = np.random.default_rng(8).uniform(0, 30, (80, 17)).astype(np.float32)
    data = {'X': X, 'y': X[:, 0], 'split': np.repeat(np.arange(4), 20)}
    context = {'fixture': 'test only, never scientific output'}
    with pytest.raises(FileNotFoundError):
        pipeline.evaluate(data, context)
    pipeline.tune(data, context, config)
    lock = (pipeline.RUN / 'selection_lock.json').read_bytes()
    monkeypatch.setattr(pipeline, 'make_model', lambda _: pytest.fail('Cached run must not train twice'))
    pipeline.tune(data, context, config)
    assert (pipeline.RUN / 'selection_lock.json').read_bytes() == lock
    pipeline.evaluate(data, context)
    frame = pipeline.pd.read_csv(tmp_path / 'forecast_comparison.csv')
    assert len(frame) == 15 and set(frame['cohort']) == {'validation', 'test', 'legacy_test'}
    # Exercise classifier selection, hybrid/event outputs and cached resume too.
    import research.alerts as alerts
    monkeypatch.setattr(alerts, 'OUTPUT', tmp_path)
    monkeypatch.setattr(alerts, 'RUN', pipeline.RUN)
    monkeypatch.setattr(alerts, 'ALERT_RUN', tmp_path / 'alerts')
    monkeypatch.setattr(alerts, 'context_lock', lambda: dict(context))
    monkeypatch.setattr(alerts, 'experiment_config', lambda: config)
    monkeypatch.setattr(alerts, 'load_data', lambda: data)
    config['classification']['n_estimators'] = 3
    data['decision_ns'] = np.arange(80, dtype=np.int64) * 5 * 60 * 10**9
    data['deployment_index'] = np.zeros(80, dtype=np.int16)
    data['deployments'] = np.array(['fixture_station'])
    alerts.main()
    threshold_lock = (alerts.ALERT_RUN / 'threshold_lock.json').read_bytes()
    alerts.main()
    assert (alerts.ALERT_RUN / 'threshold_lock.json').read_bytes() == threshold_lock
    assert len(pipeline.pd.read_csv(tmp_path / 'alert_comparison.csv')) == 9
    import research.ablation as ablation
    monkeypatch.setattr(ablation, 'OUTPUT', tmp_path)
    monkeypatch.setattr(ablation, 'RUN', pipeline.RUN)
    monkeypatch.setattr(ablation, 'ABLATION_RUN', tmp_path / 'ablation')
    monkeypatch.setattr(ablation, 'context_lock', lambda: dict(context))
    monkeypatch.setattr(ablation, 'experiment_config', lambda: config)
    monkeypatch.setattr(ablation, 'load_data', lambda: data)
    config['ablation']['bootstrap_repetitions'] = 20
    ablation.main()
    ablation.main()
    assert len(pipeline.pd.read_csv(tmp_path / 'ablation.csv')) == 15
    assert len(pipeline.pd.read_csv(tmp_path / 'bootstrap_intervals.csv')) == 18
    with pytest.raises(ValueError, match='context differs'):
        pipeline.evaluate(data, {'changed': True})
    selected = json.loads(lock)['best_validation_model']
    report = pipeline.RUN / selected / 'validation.json'
    report.write_text('{}', encoding='utf-8')
    with pytest.raises(ValueError, match='changed after lock'):
        pipeline.evaluate(data, context)
