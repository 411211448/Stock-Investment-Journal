import json,sqlite3
from datetime import datetime,timedelta
from unittest.mock import patch
import pytest
from market_clock import TW
from update_prices_job import inspect_result
import price_auto_update

START=datetime(2026,11,18,18,tzinfo=TW)

def setup_result(folder,*,started=None,day='2026-11-18',state='success'):
    with sqlite3.connect(folder/'stock_prices.db') as c:
        c.execute('CREATE TABLE stock_daily_cache(trade_date TEXT)')
        c.execute('INSERT INTO stock_daily_cache VALUES (?)',(day,))
    (folder/'stock_price_update_status.json').write_text(json.dumps({
        'started_at':(started or START+timedelta(seconds=1)).isoformat(),
        'finished_at':(started or START+timedelta(seconds=5)).isoformat(),
        'database':str(folder/'stock_prices.db'),'state':state,'target_date':day,
        'updated':2,'total':2,'errors':[]}),encoding='utf-8')

def test_success_requires_new_report_and_actual_database(tmp_path):
    setup_result(tmp_path)
    result,code=inspect_result(tmp_path,START,0)
    assert code==0;assert result['actual_data_date']=='2026-11-18'

def test_old_report_not_counted_as_success_even_with_exit_zero(tmp_path):
    setup_result(tmp_path,started=START-timedelta(days=1),day='2026-11-17')
    with pytest.raises(ValueError,match='舊報告'):inspect_result(tmp_path,START,0)

def test_yesterday_source_is_waiting_not_success(tmp_path):
    setup_result(tmp_path,day='2026-11-17')
    result,code=inspect_result(tmp_path,START,0)
    assert code==2;assert result['state']=='waiting_for_market'

def test_wrong_database_rejected(tmp_path):
    setup_result(tmp_path)
    p=tmp_path/'stock_price_update_status.json';s=json.loads(p.read_text());s['database']=str(tmp_path/'old'/'stock_prices.db');p.write_text(json.dumps(s))
    with pytest.raises(ValueError,match='不是目前專案'):inspect_result(tmp_path,START,0)

def test_site_launch_is_nonblocking_and_throttled(tmp_path):
    price_auto_update._last.clear()
    with patch('price_auto_update.subprocess.Popen') as launch:
        assert price_auto_update.maybe_update(tmp_path,START)
        assert not price_auto_update.maybe_update(tmp_path,START+timedelta(minutes=1))
        assert launch.call_count==1
        assert launch.call_args.kwargs['cwd']==tmp_path

def test_site_can_retry_at_1400_even_after_morning_launch(tmp_path):
    price_auto_update._last.clear()
    with patch('price_auto_update.subprocess.Popen') as launch:
        assert price_auto_update.maybe_update(tmp_path,datetime(2026,11,18,13,59,tzinfo=TW))
        assert price_auto_update.maybe_update(tmp_path,datetime(2026,11,18,14,tzinfo=TW))
        assert launch.call_count==2
