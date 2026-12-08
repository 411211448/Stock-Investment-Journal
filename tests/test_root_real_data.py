import tempfile
import sqlite3
from pathlib import Path
from unittest.mock import patch
from company_finance_dashboard import make_finance_dashboard
from refresh_financial_data import parse_daily_quote, refresh_official_prices

ROOT=Path(__file__).resolve().parents[1]

def test_root_data_numeric_and_monthly_chart():
    with sqlite3.connect(ROOT/'stock_prices.db') as conn:
        conn.row_factory=sqlite3.Row
        q=dict(conn.execute("SELECT * FROM stock_daily_cache WHERE symbol='2546'").fetchone())
    d=make_finance_dashboard(ROOT,'2546',q)
    assert d['metrics'][0]['value']=='7.15 倍'
    assert d['metrics'][1]['value']=='10.46 元'
    assert '前三季累計' in d['metrics'][1]['note']
    assert d['metrics'][3]['value']=='6.42%'
    assert d['metrics'][4]['value']=='1.96 倍'
    assert d['overview']['close']=='93.50 元'
    assert d['overview']['volume']=='137,000 股'
    assert d['summary']['latest_revenue']=='20.57 億元'
    assert d['summary']['yoy']=='+2.86%'
    assert d['chart']['month_count']==24
    assert d['chart']['has_comparison']
    assert d['chart']['current'][9] is not None
    assert d['chart']['current'][10] is None
    assert d['chart']['previous'][10] is not None
    assert len(d['metrics']) == 5  # 不顯示預估本益比

def test_official_quote_parser_and_no_fake_zero():
    assert parse_daily_quote({'Date':'1151113','Code':'2546','ClosingPrice':'93.50','TradeVolume':'137,000'})==(
        '2546', {'trade_date':'2026-11-13','close':93.5,'volume':137000.0})
    assert parse_daily_quote({'Date':'1151113','Code':'2546','ClosingPrice':'93.50','TradeVolume':'0'}) is None

def test_bulk_quote_update_no_rollback():
    with tempfile.TemporaryDirectory() as d:
        file=Path(d)/'stock_prices.db'
        with sqlite3.connect(file) as conn:
            conn.execute('CREATE TABLE stock_daily_cache (symbol TEXT PRIMARY KEY, trade_date TEXT, close REAL, volume REAL, price_updated_at TEXT)')
            conn.execute("INSERT INTO stock_daily_cache(symbol,trade_date,close,volume) VALUES ('2546','2026-11-13',93.5,137000)")
        rows=[{'Date':'1151112','Code':str(1000+i),'ClosingPrice':'50.00','TradeVolume':'2000'} for i in range(120)]
        rows +=[{'Date':'1151112','Code':'2546','ClosingPrice':'92.00','TradeVolume':'20'}]
        with patch('refresh_financial_data._get_list',return_value=rows):
            res=refresh_official_prices(Path(d),session=object())
        assert res['count']==0
        with sqlite3.connect(file) as conn:
            assert conn.execute("SELECT close FROM stock_daily_cache WHERE symbol='2546'").fetchone()[0]==93.5
