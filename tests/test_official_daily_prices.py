from datetime import date,datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import json,sqlite3
import pytest
from official_daily_prices import parse
from download_daily_prices import run,TW


def test_official_units_and_date_validation():
    p={'date':'20261116','tables':[{'fields':['代號','收盤','成交股數'],'data':[['5278','63.50','12,000']]}]}
    assert parse(p,date(2026,11,16),'上櫃')['5278']=={'close':63.5,'volume':12000.0}
    with pytest.raises(ValueError):parse(p,date(2026,11,13),'上櫃')
    assert parse({'stat':'很抱歉，沒有符合條件的資料!'},date(2026,11,16),'上市')=={}


def test_official_bulk_backfill_average_and_preserve_finance():
    with TemporaryDirectory() as temp:
        folder=Path(temp)
        (folder/'全部台股基本資料.json').write_text(json.dumps([
            {'股票代號':'2330','股票名稱':'台積電','市場':'上市'},
            {'股票代號':'5278','股票名稱':'尚凡','市場':'上櫃'}]),encoding='utf8')
        def fake(session,day,market):
            # 模擬週一休市，回退至上週五。
            if day==date(2026,11,16):return {}
            q={str(n):{'close':50.,'volume':1000.} for n in range(1000,1120)}
            q['2330' if market=='上市' else '5278']={'close':100.,'volume':2000.}
            return q
        with patch('official_daily_prices.fetch_day',side_effect=fake),patch('official_daily_prices.time.sleep'):
            s=run(folder,now=datetime(2026,11,17,13,tzinfo=TW))
        assert s['state']=='success';assert s['target_date']=='2026-11-13'
        assert s['history_sessions']==21
        with sqlite3.connect(folder/'stock_prices.db') as c:
            assert c.execute('SELECT volume,avg_volume_20 FROM stock_daily_cache WHERE symbol="5278"').fetchone()==(2000.,2000.)
            c.execute('UPDATE stock_daily_cache SET dividend_count_3y=3,revenue_growth=.1')
        with patch('official_daily_prices.fetch_day',side_effect=fake),patch('official_daily_prices.time.sleep'):
            s=run(folder,now=datetime(2026,11,17,13,tzinfo=TW))
        with sqlite3.connect(folder/'stock_prices.db') as c:
            assert c.execute('SELECT dividend_count_3y,revenue_growth FROM stock_daily_cache WHERE symbol="2330"').fetchone()==(3,.1)
        assert s['updated']==2


def test_strategy_omits_stale_and_future_quotes():
    from price_update_tools import latest_quotes
    cache={'a':{'trade_date':'2020-01-03'},'b':{'trade_date':'2020-01-02'},'c':{'trade_date':'2099-01-01'}}
    fresh,count,day=latest_quotes(cache)
    assert set(fresh)=={'a'};assert count==2;assert day=='2020-01-03'
