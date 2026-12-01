"""Bounded ASCII LCD protocol. Payloads expire; no sensor/actuator commands."""
from datetime import datetime,timezone


def command(payload, sequence, now=None):
    now=now or datetime.now(timezone.utc)
    if type(sequence) is not int or not 0<=sequence<=0xffffffff:raise ValueError('Invalid sequence')
    if payload.get('schema_version')!=1:raise ValueError('Unknown schema')
    created=datetime.fromisoformat(payload['generated_at'].replace('Z','+00:00'))
    expiry=datetime.fromisoformat(payload['expires_at'].replace('Z','+00:00'))
    if created.tzinfo is None or expiry.tzinfo is None:raise ValueError('Timezone required')
    if not -5<=(now-created).total_seconds()<=30:raise ValueError('Stale or future message')
    ttl=int((expiry-now).total_seconds()*1000)
    if not 1<=ttl<=15000:raise ValueError('Expired or excessive TTL')
    rows=payload.get('lcd_lines')
    if not isinstance(rows,list) or len(rows)!=2 or any(not isinstance(row,str) or not 1<=len(row)<=16 or
        any(ord(char)<32 or ord(char)>126 for char in row) for row in rows):raise ValueError('Expected two printable ASCII rows')
    return f'LCD1\t{sequence}\t{ttl}\t{rows[0]}\t{rows[1]}\n'.encode('ascii')
