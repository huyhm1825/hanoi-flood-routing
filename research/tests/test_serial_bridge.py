import csv
from datetime import datetime,timezone
from pathlib import Path
import sys
from types import SimpleNamespace
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'backend/scripts'))
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'backend'))
from esp32_serial_bridge import create_session_log,find_port,parse_line,telemetry
from app.schemas import Telemetry


def test_zero_and_optional_distance_and_invalid_sensor_contract():
    reading=parse_line('LOCAL: water=0.0 cm state=SAFE')
    assert reading.sensor_ok and reading.water_depth_cm == 0 and reading.distance_cm is None
    error=parse_line('LOCAL: water=12.0 cm reason=NO_ECHO SENSOR_ERROR')
    assert error.sensor_ok is False and error.water_depth_cm is None
    for index,item in enumerate((reading,error)):
        message=telemetry(item,'station-01','usb-test',index,datetime.now(timezone.utc))
        assert Telemetry.model_validate(message).sensor_ok == item.sensor_ok


def test_reject_ambiguous_old_firmware_zero_and_invalid_numbers():
    with pytest.raises(ValueError,match='ambiguous'):
        parse_line('[do] seq=2 h=0.0 cm SAFE dem=0')
    assert parse_line('[do] seq=2 h=0.0 cm sensor_ok=1 boot=abc').water_depth_cm == 0
    assert parse_line('[do] seq=2 h=0.0 cm sensor_ok=0 boot=abc').water_depth_cm is None
    for text in ['LOCAL: water=nan cm','LOCAL: water=-2 cm','LOCAL: water=inf cm']:
        with pytest.raises(ValueError):parse_line(text)
    assert parse_line('NETWORK: connected') is None


def test_canonical_json_and_mismatched_device():
    reading=parse_line('{"device_id":"other","boot_id":"x","water_depth_cm":5,"sensor_ok":true}')
    with pytest.raises(ValueError,match='device_id'):
        telemetry(reading,'station-01','usb-1',0,datetime.now(timezone.utc))


def test_new_session_logs_do_not_overwrite_historical_file(tmp_path):
    original=tmp_path/'real_hardware_logs.csv';original.write_bytes(b'preserve439')
    first,handle,writer=create_session_log(tmp_path/'sessions');handle.close()
    second,handle,writer=create_session_log(tmp_path/'sessions');handle.close()
    assert first != second and original.read_bytes() == b'preserve439'
    assert next(csv.reader(first.open())) == ['timestamp','device_id','boot_id','seq','water_depth_cm','sensor_ok','distance_cm']


def test_port_autodetection_never_guesses_an_unrelated_device():
    assert find_port([SimpleNamespace(device='COM3',description='CP2102 USB')]) == 'COM3'
    with pytest.raises(ValueError):find_port([SimpleNamespace(device='COM1',description='Bluetooth')])
    with pytest.raises(ValueError):find_port([SimpleNamespace(device='COM3',description='CP2102'),SimpleNamespace(device='COM4',description='CH340')])
