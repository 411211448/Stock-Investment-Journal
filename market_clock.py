"""台北時間14:00起可納入當日；實際交易日仍由官方回應決定。"""
from datetime import datetime,timedelta,timezone
TW=timezone(timedelta(hours=8))

def market_cutoff(now=None):
    now=now or datetime.now(TW)
    if now.tzinfo is None:
        now=now.replace(tzinfo=TW)
    now=now.astimezone(TW)
    return now.date() if now.hour>=14 else now.date()-timedelta(days=1)
