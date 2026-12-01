from pathlib import Path
import json
from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import insert
from app.config import Settings
from app.models import Station,DemoPoint
from multi_station_feed import STATION_PROFILES
cfg=Settings()
assert cfg.db_port==5443, "Refusing to seed a non-portable database"
engine=create_engine(cfg.database_url)
with engine.begin() as conn:
    for key,s in STATION_PROFILES.items():
        conn.execute(insert(Station).values(id=key,name=s['name'],latitude=s['lat'],longitude=s['lon'],warning_threshold_cm=15,danger_threshold_cm=30,exclusion_radius_m=40,is_active=True).on_conflict_do_nothing(index_elements=['id']))
    for row in json.loads((Path(__file__).resolve().parents[2]/'demo/points.json').read_text(encoding='utf-8')):
        conn.execute(insert(DemoPoint).values(**row).on_conflict_do_nothing(index_elements=['id']))
engine.dispose()
print('Demo seed complete; existing rows preserved')
