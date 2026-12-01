"""USB telemetry bridge. Keep original logs immutable; write one CSV per session."""
import argparse
import csv
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import logging
import math
from pathlib import Path
import re
import time
import threading
import httpx
from lcd_transport import command as lcd_command
from uuid import uuid4

LOGGER = logging.getLogger('ESP32_Bridge')
ROOT = Path(__file__).resolve().parents[3]
NUMBER = r'([-+]?(?:\d+(?:\.\d*)?|\.\d+))'


@dataclass(frozen=True)
class Reading:
    water_depth_cm: float | None
    sensor_ok: bool
    distance_cm: float | None = None
    firmware_boot_id: str | None = None
    device_id: str | None = None


def checked_reading(depth, ok, distance=None, firmware_boot=None, device_id=None):
    if type(ok) is not bool:
        raise ValueError('sensor_ok must be explicit true/false')
    if ok and (depth is None or isinstance(depth,bool) or not math.isfinite(depth) or depth < 0 or depth > 10000):
        raise ValueError('Valid sensor reading requires finite nonnegative depth')
    if distance is not None and (not math.isfinite(distance) or distance < 0):
        raise ValueError('Invalid sensor distance')
    return Reading(float(depth) if ok else None, ok, distance, firmware_boot, device_id)


def parse_line(line):
    """Support observed LOCAL logs and explicit canonical/[do] validity; never infer missing depth."""
    line = line.strip()
    if line.startswith('{'):
        value = json.loads(line)
        if not isinstance(value,dict) or 'sensor_ok' not in value:
            return None
        return checked_reading(value.get('water_depth_cm'),value['sensor_ok'],
                               firmware_boot=value.get('boot_id'),device_id=value.get('device_id'))
    if not (line.startswith('LOCAL:') or line.startswith('[do]')):
        return None
    explicit = re.search(r'\b(?:sensor_ok|valid)\s*=\s*(true|false|1|0)\b',line,re.I)
    error = bool(re.search(r'NO_ECHO|SENSOR_ERROR|INVALID',line,re.I))
    if line.startswith('[do]') and explicit is None:
        # The old sample firmware prints h=0 for invalid readings too.
        # Without a validity bit, 0 cannot safely be treated as measured dry ground.
        raise ValueError('[do] firmware log needs sensor_ok=0/1; ambiguous legacy zero rejected')
    ok = (explicit.group(1).lower() in ('true','1')) if explicit else not error
    if error:
        ok = False
    water = re.search(r'\b(?:water|h)\s*=\s*'+NUMBER+r'\s*cm\b',line,re.I)
    distance = re.search(r'\b(?:distance|raw_cm)\s*=\s*'+NUMBER,line,re.I)
    boot = re.search(r'\bboot\s*=\s*([A-Za-z0-9_-]+)',line)
    return checked_reading(float(water.group(1)) if water else None,ok,
                           float(distance.group(1)) if distance else None,
                           boot.group(1) if boot else None)


def telemetry(reading, device_id, boot_id, sequence, received_at):
    if reading.device_id is not None and reading.device_id != device_id:
        raise ValueError('Firmware device_id differs from configured bridge station')
    return {'device_id':device_id,'boot_id':boot_id,'seq':sequence,
            'measured_at':received_at.isoformat(),'water_depth_cm':reading.water_depth_cm,
            'sensor_ok':reading.sensor_ok}


def create_session_log(directory):
    directory.mkdir(parents=True,exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    path = directory / f'usb_{stamp}_{uuid4().hex[:8]}.csv'
    handle = path.open('x',newline='',encoding='utf-8')
    writer = csv.DictWriter(handle,fieldnames=['timestamp','device_id','boot_id','seq','water_depth_cm','sensor_ok','distance_cm'])
    writer.writeheader();handle.flush()
    return path,handle,writer


def find_port(ports):
    matches = [p.device for p in ports if any(tag in p.description.lower() for tag in ('cp210','ch340','usb serial'))]
    if len(matches) != 1:
        raise ValueError('Specify --port COMx: no unique USB serial device found')
    return matches[0]


def mqtt_password():
    path = ROOT/'IOT-Nh-m-3/infra/.env'
    if path.exists():
        for line in path.read_text(encoding='utf-8-sig').splitlines():
            if line.startswith('MQTT_DEVICE_PASSWORD='):
                return line.split('=',1)[1].strip()
    return ''


def lcd_worker(connection, args, stop):
    sequence=int(time.monotonic()*1000)&0xffffffff
    request={'source':args.warning_source,'station_id':args.warning_station_id or args.device_id,
             'latitude':args.sign_lat,'longitude':args.sign_lng,'scenario':args.scenario}
    with httpx.Client(base_url=args.api,timeout=2.0,follow_redirects=False) as http:
        while not stop.is_set():
            sequence=(sequence+1)&0xffffffff
            try:
                response=http.post('/api/roadside/preview',json=request);response.raise_for_status()
                message=lcd_command(response.json(),sequence)
            except (httpx.HTTPError,ValueError,KeyError,TypeError):
                message=f'LCD1\t{sequence}\t5000\tDU LIEU CU/LOI\tKIEM TRA WEB\n'.encode('ascii')
            try:connection.write(message)
            except Exception:
                LOGGER.warning('LCD USB write failed; reconnect device before restarting');return
            stop.wait(3)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port')
    parser.add_argument('--probe',action='store_true',help='Resolve serial port and exit without opening it or creating logs')
    parser.add_argument('--baud',type=int,default=115200)
    parser.add_argument('--device-id',default='station-01')
    parser.add_argument('--mqtt-host',default='127.0.0.1')
    parser.add_argument('--mqtt-port',type=int,default=1884)
    parser.add_argument('--log-dir',type=Path,default=ROOT/'research_revision/data/hardware_sessions')
    parser.add_argument('--api',default='http://127.0.0.1:8001')
    parser.add_argument('--warning-source',choices=['real','demo'],default='real')
    parser.add_argument('--warning-station-id')
    parser.add_argument('--sign-lat',type=float,default=20.9856)
    parser.add_argument('--sign-lng',type=float,default=105.7704)
    parser.add_argument('--scenario',choices=['normal','warning','danger','predicted_danger','stale'])
    args=parser.parse_args()
    if not (-90<=args.sign_lat<=90 and -180<=args.sign_lng<=180):parser.error('Invalid sign position')
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}',args.device_id) or not 1 <= args.mqtt_port <= 65535:
        parser.error('Invalid device ID or MQTT port')
    import serial
    import serial.tools.list_ports
    import paho.mqtt.client as mqtt
    logging.basicConfig(level=logging.INFO,format='%(asctime)s [%(levelname)s] %(message)s')
    port=args.port or find_port(serial.tools.list_ports.comports())
    if args.probe:
        print(port)
        return
    # Open port before creating a file: no chip means no empty hardware-session claim.
    connection=serial.Serial(port,args.baud,timeout=1,write_timeout=1)
    path,handle,writer=create_session_log(args.log_dir)
    LOGGER.info('USB %s at %s baud; new session log %s',port,args.baud,path)
    LOGGER.info('Timestamps are PC serial receive times, not verified device measurement times')
    client=mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,client_id='usb-'+uuid4().hex[:12])
    password=mqtt_password()
    if password:
        client.username_pw_set('station',password)
    client.reconnect_delay_set(min_delay=1,max_delay=30)
    client.connect_async(args.mqtt_host,args.mqtt_port,keepalive=30)
    client.loop_start()
    boot='usb-'+uuid4().hex;sequence=0;last_firmware_boot=None
    rejected=0
    lcd_stop=threading.Event()
    lcd_thread=threading.Thread(target=lcd_worker,args=(connection,args,lcd_stop),daemon=True)
    lcd_thread.start()
    try:
        while True:
            try:
                line=connection.readline().decode('utf-8',errors='replace').strip()
            except serial.SerialException:
                LOGGER.error('USB disconnected; session saved. Reconnect and restart the bridge.')
                break
            if line.startswith('{"lcd_received_seq"'):
                LOGGER.info('LCD acknowledgment: %s',line);continue
            if not line:
                continue
            if line.startswith('rst:') or line == 'Khoi dong xong':
                boot='usb-'+uuid4().hex;sequence=0;last_firmware_boot=None
                continue
            try:
                reading=parse_line(line)
                if reading is None:
                    continue
                if reading.firmware_boot_id and reading.firmware_boot_id != last_firmware_boot:
                    boot='usb-'+uuid4().hex;sequence=0;last_firmware_boot=reading.firmware_boot_id
                now=datetime.now(timezone.utc)
                message=telemetry(reading,args.device_id,boot,sequence,now)
            except (ValueError,TypeError,OverflowError) as error:
                rejected+=1
                if rejected <= 3 or rejected % 30 == 0:
                    LOGGER.warning('Rejected serial reading (%s): %s',rejected,error)
                continue
            sequence+=1
            writer.writerow({'timestamp':now.isoformat(),**{k:message[k] for k in ('device_id','boot_id','seq','water_depth_cm','sensor_ok')},
                             'distance_cm':reading.distance_cm})
            handle.flush()
            if client.is_connected():
                result=client.publish(f'flood/{args.device_id}/telemetry',json.dumps(message,allow_nan=False),qos=1)
                if result.rc != mqtt.MQTT_ERR_SUCCESS:
                    LOGGER.warning('MQTT enqueue failed; reading retained in session CSV')
            depth='invalid' if reading.water_depth_cm is None else f'{reading.water_depth_cm:.2f} cm'
            LOGGER.info('seq=%s depth=%s MQTT=%s',message['seq'],depth,'connected' if client.is_connected() else 'offline; CSV only')
    except KeyboardInterrupt:
        LOGGER.info('Stopped; session CSV saved')
    finally:
        lcd_stop.set();lcd_thread.join(timeout=3)
        connection.close();handle.close();client.disconnect();client.loop_stop()


if __name__=='__main__':
    main()
