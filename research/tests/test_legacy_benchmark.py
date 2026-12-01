import importlib.util
from pathlib import Path

import numpy as np
import pytest


def test_illustrative_case_uses_only_regressors_and_correct_minutes(monkeypatch):
    path = Path(__file__).resolve().parents[2] / 'research_revision/scripts/03_benchmark_routing.py'
    if not path.is_file():
        pytest.skip('Optional historical benchmark script is not included in this distribution')
    spec = importlib.util.spec_from_file_location('legacy_benchmark', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    from app.ai import dataset
    X = np.zeros((5, 7), dtype=np.float32)
    X[:, 0] = [0, 5, 20, 30, 35]
    monkeypatch.setattr(dataset, 'generate_synthetic_flood_data', lambda **kwargs: (X, None, None, None, np.ones(5)))

    class DepthModel:
        def predict(self, X):
            return np.array([5, 31, 36, 40, 40])

    class MustNotBeUsed:
        def predict(self, X):
            raise AssertionError('Classifier cannot be used as a depth regressor')

    event = module.select_illustrative_event((DepthModel(), DepthModel(), MustNotBeUsed()))
    assert event['reported_alert_minute'] == 11
    assert event['measured_threshold_minute_in_simulation'] == 13
    assert event['early_alert_lead_minutes'] == 2
    assert event['not_formal_evaluation'] is True
    assert 'held_out' not in event['source']
