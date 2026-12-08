"""網站與舊更新入口共用收盤後股價更新。"""
import sqlite3
from datetime import datetime,timedelta,timezone
from pathlib import Path
from market_clock import market_cutoff

TW=timezone(timedelta(hours=8))

def refresh_prices(folder,symbols=None):
    from download_daily_prices import run
    s=run(folder,symbols=symbols)
    messages=[]
    if s['updated']:
        messages.append(f"股價更新 {s['updated']}/{s['total']} 檔；交易日 {s['target_date']}")
    errors=list(s.get('errors',[]))
    if s['state']!='success':errors.append(s.get('error') or f"{len(s['problems'])} 檔未更新；請查看 stock_price_update_status.json")
    return {'count':s['updated'],'success':messages,'errors':errors}


def price_notice(folder):
    """僅顯示本機實際股價資料日期，隨更新自動變更。"""
    folder=Path(folder)
    cutoff=market_cutoff().isoformat()
    try:
        with sqlite3.connect(f'file:{(folder/"stock_prices.db").as_posix()}?mode=ro',uri=True) as c:
            row=c.execute('SELECT MAX(trade_date) FROM stock_daily_cache WHERE trade_date<=?',(cutoff,)).fetchone()
        return f'股價資料日期：{row[0]}' if row and row[0] else '股價資料日期：尚無資料'
    except (OSError,ValueError,sqlite3.Error):
        return '股價資料日期：尚無資料'


def latest_quotes(cache):
    """選股只使用同一個已完成交易日，避免過期/當日股價混入。"""
    cutoff=market_cutoff().isoformat()
    eligible={k:v for k,v in cache.items() if v.get('trade_date') and str(v['trade_date'])<=cutoff}
    latest=max((str(v['trade_date']) for v in eligible.values()),default='')
    fresh={k:v for k,v in eligible.items() if str(v['trade_date'])==latest}
    return fresh,len(cache)-len(fresh),latest
