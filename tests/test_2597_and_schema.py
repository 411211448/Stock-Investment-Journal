import json
from pathlib import Path
import sqlite3
from unittest.mock import patch
from company_finance_dashboard import make_finance_dashboard
from refresh_financial_data import parse_valuation, parse_official_eps, refresh_valuations

ROOT = Path(__file__).resolve().parents[1]

def test_2597_real_official_values_and_revenue():
    with sqlite3.connect(ROOT/'stock_prices.db') as conn:
        conn.row_factory = sqlite3.Row
        quote = dict(conn.execute("SELECT * FROM stock_daily_cache WHERE symbol='2597'").fetchone())
    view = make_finance_dashboard(ROOT, '2597', quote)
    assert [x['value'] for x in view['metrics']] == [
        '14.89 倍','8.32 元','528.22 億元','5.49%','6.14 倍'
    ]
    assert '前三季累計' in view['metrics'][1]['note']
    assert view['chart']['month_count'] == 22
    assert view['chart']['has_comparison'] is True
    assert view['chart']['approximate_month_count'] == 6
    assert view['summary']['latest_revenue'] == '33.85 億元'
    assert view['summary']['yoy'] == '+30.52%'
    assert view['summary']['mom'] == '+16.05%'
    assert view['overview']['volume'] == '尚無可靠數值'

def test_tpex_format_price_earning_and_price_book():
    x = parse_valuation({
        'Date':'1151113','SecuritiesCompanyCode':'1240','CompanyName':'茂生農經',
        'PriceEarningRatio':'11.74','YieldRatio':'0.93','PriceBookRatio':'1.65'
    }, '上櫃')
    assert x[0] == '1240'
    assert (x[1]['per'], x[1]['yield_percent'], x[1]['pbr']) == (11.74, 0.93, 1.65)

def test_2597_official_eps_2026_q3():
    x = parse_official_eps({'出表日期':'1151116','年度':'115','季別':'3',
        '公司代號':'2597','基本每股盈餘(元)':'8.32'})
    assert x[1]['reported_eps'] == 8.32
    assert x[1]['reported_eps_period'] == '2026-Q3'

def test_failed_all_sources_preserve_original_snapshot(tmp_path):
    original={'stocks':{'2597':{'date':'2026-11-13','per':14.89,'pbr':6.14,'yield_percent':5.49}}}
    (tmp_path/'company_valuations.json').write_text(json.dumps(original),encoding='utf8')
    from requests.exceptions import ConnectionError
    with patch('refresh_financial_data._get_list',side_effect=ConnectionError('network unavailable')):
        result=refresh_valuations(tmp_path,session=object())
    assert result['count']==0
    assert len(result['errors'])==2
    assert json.loads((tmp_path/'company_valuations.json').read_text())==original
