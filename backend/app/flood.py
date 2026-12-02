from datetime import datetime, timedelta, timezone

from pyproj import CRS, Transformer
from shapely.geometry import Point, mapping
from shapely import transform
from sqlalchemy import func, select

from app.ai.predictor import predict_flood_risk
from app.models import Measurement, Station


def classify(depth: float, warning: float, danger: float) -> str:
    if depth >= danger:
        return "danger"
    return "warning" if depth >= warning else "normal"


def circle(station) -> dict:
    local = CRS.from_proj4(
        f"+proj=aeqd +lat_0={station.latitude} +lon_0={station.longitude} +datum=WGS84 +units=m"
    )
    to_geo = Transformer.from_crs(local, "EPSG:4326", always_xy=True)
    return mapping(transform(Point(0, 0).buffer(station.exclusion_radius_m), to_geo.transform, interleaved=False))


def warning_zone(point, source: str, depth_cm: float) -> dict:
    return {"type": "Feature", "geometry": circle(point), "properties": {
        "station_id": point.id, "name": point.name, "source": source,
        "radius_m": point.exclusion_radius_m, "water_depth_cm": depth_cm,
        "warning_threshold_cm": getattr(point, "warning_threshold_cm", 10.0),
        "danger_threshold_cm": getattr(point, "danger_threshold_cm", 20.0),
    }}


def utc(timestamp):
    return timestamp.replace(tzinfo=timezone.utc) if timestamp.tzinfo is None else timestamp.astimezone(timezone.utc)


def measurement_origin(measurement):
    boot = measurement.boot_id if measurement else ""
    if boot.startswith("sim-"):
        return "simulation"
    if boot.startswith("replay-"):
        return "replay"
    if boot.startswith("usb-"):
        return "sensor_usb"
    return "unverified"


def forecast_for_station(session, station, latest):
    """Measured-time lags, within 60 seconds of each target, with >=10 min history.

    Do not bridge different boot sessions (including replay loops). This prevents
    a simulated stream or an old device session from supplying current lags.
    """
    if latest is None or not latest.sensor_ok or latest.measured_at is None or latest.water_depth_cm is None:
        return None, "data_unavailable"
    current_time = utc(latest.measured_at)
    rows = list(session.scalars(select(Measurement).where(
        Measurement.station_id == station.id, Measurement.boot_id == latest.boot_id,
        Measurement.sensor_ok.is_(True), Measurement.water_depth_cm.is_not(None),
        Measurement.measured_at >= current_time - timedelta(minutes=11),
        Measurement.measured_at <= current_time,
    ).order_by(Measurement.measured_at, Measurement.id)))
    if not rows or utc(rows[0].measured_at) > current_time - timedelta(minutes=10):
        return None, "insufficient_history"
    lags, elapsed = [], []
    for minutes in (5, 10):
        target = current_time - timedelta(minutes=minutes)
        row = min(rows, key=lambda item: (abs((utc(item.measured_at) - target).total_seconds()), -item.id))
        if abs((utc(row.measured_at) - target).total_seconds()) > 60:
            return None, "insufficient_history"
        lags.append(row.water_depth_cm)
        elapsed.append((current_time - utc(row.measured_at)).total_seconds() / 60)
    result = predict_flood_risk(latest.water_depth_cm, *lags, station.danger_threshold_cm,
                                elapsed_5m=elapsed[0], elapsed_10m=elapsed[1])
    return result, "ready" if result else "model_unavailable"


def snapshot(session, stale_seconds: int) -> dict:
    now = datetime.now(timezone.utc)
    stations, features, warnings = [], [], []
    for station in session.scalars(select(Station).where(Station.is_active).order_by(Station.id)):
        # Timestamped messages are ordered by event time, not arrival time.
        # Unsynchronized messages use received_at, but cannot establish freshness.
        latest = session.scalar(
            select(Measurement).where(Measurement.station_id == station.id)
            .order_by(func.coalesce(Measurement.measured_at, Measurement.received_at).desc(), Measurement.id.desc())
            .limit(1)
        )
        quality, hazard = "missing", "unknown"
        ai_info = None
        prediction_status = "data_unavailable"
        if latest:
            if not latest.sensor_ok or latest.water_depth_cm is None:
                quality = "invalid"
            elif latest.measured_at is None or not 0 <= (now - utc(latest.measured_at)).total_seconds() <= stale_seconds:
                quality = "stale"
            else:
                quality = "fresh"
                hazard = classify(latest.water_depth_cm, station.warning_threshold_cm, station.danger_threshold_cm)
                
                ai_info, prediction_status = forecast_for_station(session, station, latest)
                if ai_info and hazard != "danger" and ai_info["is_predicted_danger"]:
                    hazard = "predicted_danger"
        # Keep the last confirmed danger zone if the latest data becomes unusable.
        last_valid = session.scalar(
            select(Measurement).where(Measurement.station_id == station.id, Measurement.sensor_ok.is_(True),
                Measurement.water_depth_cm.is_not(None), Measurement.measured_at <= now)
            .order_by(func.coalesce(Measurement.measured_at, Measurement.received_at).desc(), Measurement.id.desc()).limit(1)
        )
        retained = quality != "fresh" and last_valid is not None and last_valid.water_depth_cm >= station.danger_threshold_cm
        if hazard in ("danger", "predicted_danger") or retained:
            is_predicted = (hazard == "predicted_danger")
            features.append({"type": "Feature", "geometry": circle(station), "properties": {
                "station_id": station.id, "radius_m": station.exclusion_radius_m, "retained_due_to_uncertainty": retained, "source": "real",
                "is_predicted": is_predicted,
                "warning_message": ai_info["warning_message"] if is_predicted and ai_info else None,
                "predicted_15m": ai_info["predicted_15m"] if ai_info else None,
            }})
        elif hazard == "warning":
            warnings.append(warning_zone(station, "real", latest.water_depth_cm))
        stations.append({
            "id": station.id, "name": station.name, "source": "real",
            "data_origin": measurement_origin(latest), "prediction_status": prediction_status,
            "latitude": station.latitude, "longitude": station.longitude,
            "water_depth_cm": latest.water_depth_cm if latest else None,
            "measured_at": latest.measured_at if latest else None,
            "received_at": latest.received_at if latest else None,
            "hazard_state": hazard, "data_quality": quality,
            "warning_threshold_cm": station.warning_threshold_cm, "danger_threshold_cm": station.danger_threshold_cm,
            "exclusion_radius_m": station.exclusion_radius_m,
            "ai_prediction": ai_info if latest and quality == "fresh" else None,
        })
    return {"generated_at": now, "stations": stations,
             "flood_zones": {"type": "FeatureCollection", "features": features},
             "warning_zones": {"type": "FeatureCollection", "features": warnings},
            "routing_data_sufficient": bool(stations) and all(s["data_quality"] == "fresh" for s in stations)}
