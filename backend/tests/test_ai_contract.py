from datetime import datetime, timedelta, timezone

import numpy as np
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app import flood
from app.ai import predictor
from app.ai.dataset import generate_synthetic_flood_data
from app.ai.features import build_features
from app.ai.train import event_split
from app.models import Base, Measurement, Station


@pytest.fixture
def history():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        station = Station(id="test", name="Test", latitude=21, longitude=105.8,
                          warning_threshold_cm=10, danger_threshold_cm=30, exclusion_radius_m=40)
        session.add(station)
        session.flush()
        now = datetime.now(timezone.utc) - timedelta(seconds=1)
        def add(age_seconds, depth, *, boot="sim-one", valid=True):
            seq = len(session.query(Measurement).all()) + 1
            row = Measurement(id=seq, station_id=station.id, boot_id=boot, seq=seq,
                              measured_at=now - timedelta(seconds=age_seconds), received_at=now,
                              water_depth_cm=depth, sensor_ok=valid)
            session.add(row)
            session.flush()
            return row
        yield session, station, add
    engine.dispose()


def test_second_interval_history_cannot_be_used_as_minutes(history, monkeypatch):
    session, station, add = history
    monkeypatch.setattr(flood, "predict_flood_risk", lambda *a, **k: pytest.fail("Insufficient history reached model"))
    for seconds in range(9, -1, -1):
        latest = add(seconds, 15)
    assert flood.forecast_for_station(session, station, latest) == (None, "insufficient_history")


def test_actual_timestamps_and_zero_are_used(history, monkeypatch):
    session, station, add = history
    captured = {}
    def predict(*args, **kwargs):
        captured.update(args=args, kwargs=kwargs)
        return {"is_predicted_danger": False}
    monkeypatch.setattr(flood, "predict_flood_risk", predict)
    add(610, 0)
    add(310, 7)
    for seconds in range(9, -1, -1):
        latest = add(seconds, 15)
    result, status = flood.forecast_for_station(session, station, latest)
    assert status == "ready"
    assert captured["args"] == (15, 7, 0, 30)
    assert captured["kwargs"] == pytest.approx({"elapsed_5m": 310 / 60, "elapsed_10m": 610 / 60})


def test_three_second_stream_with_out_of_order_and_duplicate_time(history, monkeypatch):
    session, station, add = history
    captured = []
    monkeypatch.setattr(flood, "predict_flood_risk", lambda *args, **kw: captured.append(args) or {"is_predicted_danger": False})
    for age in range(600, -1, -3):
        latest = add(age, (600 - age) / 60)
    add(300, 6)  # Correction arrives after the latest measurement, same event time as old lag.
    result, status = flood.forecast_for_station(session, station, latest)
    assert status == "ready"
    assert captured[0][:3] == (10, 6, 0)


@pytest.mark.parametrize("kind", ["missing_5m", "short_history", "other_session"])
def test_history_quality_gates(history, kind):
    session, station, add = history
    add(599 if kind == "short_history" else 600, 0, boot="sim-old" if kind == "other_session" else "sim-one")
    if kind != "missing_5m":
        add(300, 5)
    latest = add(0, 10)
    assert flood.forecast_for_station(session, station, latest) == (None, "insufficient_history")


def test_unavailable_model_does_not_remove_measured_danger(history, monkeypatch):
    session, station, add = history
    monkeypatch.setattr(flood, "predict_flood_risk", lambda *a, **k: None)
    add(600, 0); add(300, 15); add(0, 35)
    data = flood.snapshot(session, 120)
    assert data["stations"][0]["hazard_state"] == "danger"
    assert data["stations"][0]["prediction_status"] == "model_unavailable"
    assert data["stations"][0]["data_origin"] == "simulation"
    assert len(data["flood_zones"]["features"]) == 1


@pytest.mark.parametrize("invalid", [True, False])
def test_invalid_or_future_reading_keeps_last_confirmed_danger(history, invalid):
    session, station, add = history
    add(5, 35)
    add(0 if invalid else -300, None if invalid else 0, valid=not invalid)
    data = flood.snapshot(session, 120)
    assert data["stations"][0]["data_quality"] != "fresh"
    assert data["stations"][0]["ai_prediction"] is None
    assert data["flood_zones"]["features"][0]["properties"]["retained_due_to_uncertainty"]


class Regressor:
    def __init__(self, value):
        self.value, self.seen = value, []
    def predict(self, features):
        self.seen.append(features.copy())
        return [self.value]


class Classifier:
    def predict_proba(self, features):
        return np.array([[0.01, 0.99]])


def test_station_threshold_changes_decision_not_model_features(monkeypatch):
    m15, m30 = Regressor(25), Regressor(35)
    monkeypatch.setattr(predictor, "load_models", lambda: (m15, m30, Classifier()))
    low = predictor.predict_flood_risk(12, 7, 0, 20)
    high = predictor.predict_flood_risk(12, 7, 0, 40)
    assert low["is_predicted_danger"] and not high["is_predicted_danger"]
    assert low["danger_probability"] is high["danger_probability"] is None
    np.testing.assert_array_equal(m15.seen[0], m15.seen[1])
    assert m15.seen[0][0, 6] == pytest.approx(12 / 30)


def test_only_30_minute_crossing_is_reported_as_30(monkeypatch):
    monkeypatch.setattr(predictor, "load_models", lambda: (Regressor(25), Regressor(35), Classifier()))
    result = predictor.predict_flood_risk(12, 7, 0, 30)
    assert result["danger_horizon_minutes"] == 30
    assert "sau 30 phút" in result["warning_message"]
    assert result["danger_probability"] == 99
    assert result["probability_threshold_cm"] == 30


def test_legacy_classifier_does_not_override_regression_alert(monkeypatch):
    monkeypatch.setattr(predictor, "load_models", lambda: (Regressor(10), Regressor(15), Classifier()))
    assert not predictor.predict_flood_risk(5, 2, 0)["is_predicted_danger"]
    assert predictor.predict_flood_risk(5) is None


def test_missing_model_returns_unavailable(monkeypatch):
    def missing():
        raise FileNotFoundError("model")
    monkeypatch.setattr(predictor, "load_models", missing)
    assert predictor.predict_flood_risk(12, 7, 0) is None


def test_synthetic_split_and_feature_contract_without_global_rng_side_effect():
    state = np.random.get_state()
    X, y15, y30, yd, event_ids = generate_synthetic_flood_data(8, 17, return_events=True)
    np.testing.assert_array_equal(state[1], np.random.get_state()[1])
    train, test = event_split(event_ids)
    assert not set(event_ids[train]) & set(event_ids[test])
    assert train.sum() + test.sum() == len(X)
    np.testing.assert_allclose(X, build_features(X[:, 0], X[:, 1], X[:, 2]), rtol=1e-5, atol=1e-6)
    np.testing.assert_array_equal(yd, (y15 >= 30) | (y30 >= 30))
