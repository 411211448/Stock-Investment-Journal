"""將本機公司公告的最新已存月營收年增率用於成長型篩選。"""
import json
import math
import re
from pathlib import Path

def attach_monthly_growth(cache,folder):
    try:
        data=json.loads((Path(folder)/'company_financials.json').read_text(encoding='utf-8-sig'))
        companies=data.get('stocks',{})
    except (OSError,ValueError,AttributeError):
        companies={}
    for code,row in cache.items():
        # 月營收年增率與Yahoo revenueGrowth定義不同，不能混用。
        row['revenue_growth']=None
        row['growth_month']=None
        rows=(companies.get(str(code)) or {}).get('revenue') or []
        rows=[r for r in rows if isinstance(r,dict) and re.fullmatch(r'\d{4}-\d{2}',str(r.get('month','')))]
        if not rows:continue
        latest=max(rows,key=lambda r:r['month'])
        try:
            value=float(latest['yoy'])
            if isinstance(latest['yoy'],bool) or not math.isfinite(value):continue
        except (KeyError,TypeError,ValueError):continue
        row['revenue_growth']=value
        row['growth_month']=latest['month']
    return cache
