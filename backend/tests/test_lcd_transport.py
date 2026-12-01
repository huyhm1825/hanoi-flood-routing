from datetime import datetime,timedelta,timezone
import sys
from pathlib import Path
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from lcd_transport import command
NOW=datetime(2026,11,28,tzinfo=timezone.utc)
def payload():return {'schema_version':1,'generated_at':NOW.isoformat(),'expires_at':(NOW+timedelta(seconds=15)).isoformat(),
                      'lcd_lines':['NGAP PHIA TRUOC','MO WEB TIM DUONG']}
def test_valid_message_is_bounded_and_has_expiry():
    assert command(payload(),1,NOW)==b'LCD1\t1\t15000\tNGAP PHIA TRUOC\tMO WEB TIM DUONG\n'
@pytest.mark.parametrize('change',[{'lcd_lines':['X\nLCD1','OK']},{'lcd_lines':['x'*17,'OK']},
    {'lcd_lines':['NGẬP','OK']},{'lcd_lines':['','OK']},{'schema_version':2},
    {'expires_at':NOW.isoformat()},{'generated_at':(NOW+timedelta(seconds=10)).isoformat()},
    {'expires_at':(NOW+timedelta(seconds=60)).isoformat()}])
def test_invalid_commands_rejected(change):
    with pytest.raises(ValueError):command({**payload(),**change},1,NOW)
