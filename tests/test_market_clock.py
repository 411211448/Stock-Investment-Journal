from datetime import datetime,date,timezone
from market_clock import TW,market_cutoff

def test_before_1400_excludes_today():
    assert market_cutoff(datetime(2026,11,17,13,59,59,tzinfo=TW))==date(2026,11,16)

def test_1400_includes_today():
    assert market_cutoff(datetime(2026,11,17,14,tzinfo=TW))==date(2026,11,17)

def test_timezone_conversion():
    assert market_cutoff(datetime(2026,11,17,6,tzinfo=timezone.utc))==date(2026,11,17)

def test_display_uses_actual_database_date(tmp_path):
    import sqlite3
    from unittest.mock import patch
    from price_update_tools import price_notice,latest_quotes
    with sqlite3.connect(tmp_path/'stock_prices.db') as c:
        c.execute('CREATE TABLE stock_daily_cache(trade_date TEXT)')
        c.executemany('INSERT INTO stock_daily_cache VALUES (?)',[('2026-11-16',),('2026-11-17',)])
    with patch('price_update_tools.market_cutoff',return_value=date(2026,11,16)):
        assert price_notice(tmp_path)=='股價資料日期：2026-11-16'
    with patch('price_update_tools.market_cutoff',return_value=date(2026,11,17)):
        assert price_notice(tmp_path)=='股價資料日期：2026-11-17'
        fresh,_,_=latest_quotes({'a':{'trade_date':'2026-11-17'},'b':{'trade_date':'2026-11-16'}})
        assert set(fresh)=={'a'}
