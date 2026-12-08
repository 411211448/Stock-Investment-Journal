# -*- coding: utf-8 -*-
"""精簡財務總覽及原始月營收資料的離線回歸測試，無需 Flask 或外部網路。"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from jinja2 import Environment, FileSystemLoader
from company_finance_dashboard import make_finance_dashboard
from company_profile_data import make_company_profile
from refresh_financial_data import refresh_historical_revenues, refresh_yahoo_metrics

ROOT = Path(__file__).resolve().parents[1]

class FakeTicker:
    info = {'trailingPE': 15.3, 'forwardPE': 12.1, 'trailingEps': 7.22, 'marketCap': 2_500_000_000, 'priceToBook': 1.7}


class FinanceInsightTests(unittest.TestCase):
    def test_current_financials_2330(self):
        r = make_finance_dashboard(ROOT, '2330', {'close': 1000, 'trade_date': '2026-11-13'})
        self.assertEqual(len(r['metrics']), 5)
        self.assertEqual(r['summary']['latest_month'], '2026-09')
        self.assertEqual(r['chart']['year'], 2026)
        self.assertEqual(len(r['chart']['labels']), 12)
        self.assertEqual(len(r['chart']['current']), 12)
        self.assertGreater(r['chart']['current'][8], 0)
        self.assertGreater(r['chart']['previous'][8], 0)
        self.assertIsNone(r['chart']['current'][9])  # 2026-10 尚未提供
        self.assertTrue(r['chart']['has_comparison'])
        self.assertIn('官方公告 EPS', r['metrics'][1]['note'])

    def test_missing_data_is_not_fabricated(self):
        r = make_finance_dashboard(ROOT, '1101', quote=None)
        self.assertFalse(r['chart']['has_data'])
        self.assertEqual(r['summary']['latest_revenue'], '尚無資料')
        self.assertEqual(r['metrics'][1]['value'], '0.63 元')  # 本機已收錄的官方公告 EPS
        self.assertEqual(r['metrics'][2]['value'], '尚無資料')

    def test_yahoo_cache_keeps_accurate_types_and_real_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            r = refresh_yahoo_metrics('1101', '1101.TW', tmp, ticker_factory=lambda symbol: FakeTicker())
            self.assertEqual(r['count'], 5)
            saved = json.loads((tmp/'company_market_metrics.json').read_text(encoding='utf-8'))
            self.assertEqual(saved['stocks']['1101']['forwardPE'], 12.1)
            insights = make_finance_dashboard(tmp, '1101', None)
            self.assertEqual(insights['metrics'][0]['value'], '15.30 倍')
            self.assertEqual(insights['metrics'][1]['value'], '7.22 元')
            fail = refresh_yahoo_metrics('1101','1101.TW',tmp,ticker_factory=lambda _: 1/0)
            self.assertFalse(fail['success'])
            kept = json.loads((tmp/'company_market_metrics.json').read_text(encoding='utf-8'))
            self.assertEqual(kept['stocks']['1101']['forwardPE'], 12.1)

    def test_official_zero_dividend_yield_displayed(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp=Path(tmp)
            (tmp/'company_valuations.json').write_text(json.dumps({'stocks':{'1101':{'per':15.1,'pbr':1.2,'yield_percent':0,'date':'2026-11-13'}}}),encoding='utf-8')
            data=make_finance_dashboard(tmp,'1101')
            self.assertEqual(data['metrics'][0]['value'],'15.10 倍')
            self.assertEqual(data['metrics'][3]['value'],'0.00%')

    def test_actual_history_refresh_keeps_existing_eps(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp/'company_financials.json').write_text(json.dumps({'stocks':{'1101':{'latest_quarter':{'eps':3.4}}}}),encoding='utf-8')
            monthly_rows=[]
            for year in (2025,2026):
                for month in range(1,13):
                    monthly_rows.append({'revenue_year':year,'revenue_month':month,'revenue':(month+year-2025)*100000000})
            with patch('update_company_financials.fetch',return_value=monthly_rows):
                outcome=refresh_historical_revenues('1101',tmp,session=object())
            self.assertEqual(outcome['count'],24)
            saved=json.loads((tmp/'company_financials.json').read_text(encoding='utf-8'))['stocks']['1101']
            self.assertEqual(saved['latest_quarter']['eps'],3.4)
            self.assertEqual(len(saved['revenue']),24)
            x=make_finance_dashboard(tmp,'1101')
            self.assertTrue(x['chart']['has_comparison'])
            self.assertIsNotNone(x['chart']['yoy'][0])

    def test_all_templates_compile_and_company_detail_renders(self):
        env = Environment(loader=FileSystemLoader(ROOT/'Templates'),autoescape=True)
        for file in (ROOT/'Templates').glob('*.html'):
            env.get_template(file.name)
        symbol='2330'
        stocks=json.loads((ROOT/'全部台股基本資料.json').read_text(encoding='utf8'))
        company_row=next(x for x in stocks if x['股票代號']==symbol)
        industry_names={'24':'半導體業'}
        quote={'close':1000,'trade_date':'2026-11-13','volume':20000,'avg_volume_20':15000,'dividend_count_3y':4}
        extra=make_company_profile(ROOT,symbol,company_row,quote,industry_names)
        source=env.get_template('company_detail.html').render(
            company={'code':symbol,'name':company_row['股票名稱'],'full_name':company_row['公司全名'],
                     'market':company_row['市場'],'industry':'半導體業','yahoo_symbol':'2330.TW'},
            quote=quote,company_extra=extra,
            stock_insights=make_finance_dashboard(ROOT,symbol,quote),
            finance_csrf_token='test_token',logs=[],username='sample',
            url_for=lambda endpoint,**kwargs: '/'+endpoint,
            get_flashed_messages=lambda: []
        )
        for expected in ('個股數據總覽','五項核心指標','台積電','股價 K 線與均線','公司基本資料','kline-canvas'):
            self.assertIn(expected,source)
        self.assertNotIn('sfi-revenue-chart',source)
        self.assertNotIn('預估本益比 (Forward P/E)',source)

if __name__=='__main__':
    unittest.main()
