import ast,json,math
from pathlib import Path
from types import SimpleNamespace
import pytest
from jinja2 import Environment,FileSystemLoader
from growth_data import attach_monthly_growth
ROOT=Path(__file__).resolve().parents[1]

def checker():
    node=next(n for n in ast.parse((ROOT/'app.py').read_text()).body if isinstance(n,ast.FunctionDef) and n.name=='check_stock')
    scope={'STOCK_INDUSTRIES':{'1472':'建材營造'},'TW_STOCKS_DATA':{},'math':math,
           'safe_float':lambda x:None if x is None else float(x)}
    exec(compile(ast.Module(body=[node],type_ignores=[]),'app.py','exec'),scope)
    return scope['check_stock']

def test_latest_month_missing_does_not_use_an_older_positive_value(tmp_path):
    (tmp_path/'company_financials.json').write_text(json.dumps({'stocks':{'1472':{'revenue':[
        {'month':'2026-09','yoy':.2},{'month':'2026-10','yoy':None}]}}}))
    row=attach_monthly_growth({'1472':{'revenue_growth':.5}},tmp_path)['1472']
    assert row['revenue_growth'] is None

@pytest.mark.parametrize('value',[None,0,-.2,float('nan')])
def test_missing_or_nonpositive_growth_never_appears(value):
    strategy=SimpleNamespace(strategy_type='成長型',industry='建材營造',min_price=50,max_price=100)
    assert checker()('1472',strategy,{'1472':{'close':89,'revenue_growth':value}}) is None

def test_verified_monthly_growth_passes_and_shows_real_period():
    strategy=SimpleNamespace(strategy_type='成長型',industry='建材營造',min_price=50,max_price=100)
    item=checker()('1472',strategy,{'1472':{'close':89,'revenue_growth':.125,'growth_month':'2026-10','trade_date':'2026-11-18'}})
    assert item and '2026-10 月營收年增率 +12.50%' in item['reasons']
    assert item['verification']=='verified'

def test_template_has_no_pending_labels_or_developer_instructions():
    env=Environment(loader=FileSystemLoader(ROOT/'Templates'))
    env.globals.update(url_for=lambda *a,**k:'#',get_flashed_messages=lambda:[])
    strategy=SimpleNamespace(name='成長型',strategy_type='成長型',industry='建材營造',min_price=50,max_price=100)
    stock={'name':'三洋實業','symbol':'1472','industry':'建材營造','price':89,'data_date':'2026-11-18','reasons':['2026-10 月營收年增率 +12.50%']}
    html=env.get_template('dashboard.html').render(page='strategy_result',strategy=strategy,results=[stock],scanned_count=1,username='test')
    for forbidden in ['待驗證','--growth','成長型資料狀態']:assert forbidden not in html
    assert '12.50%' in html
