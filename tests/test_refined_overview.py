# -*- coding: utf-8 -*-
import tempfile, unittest, json, sys
from pathlib import Path
from jinja2 import Environment, FileSystemLoader
from company_finance_dashboard import make_finance_dashboard
from refresh_financial_data import parse_valuation, parse_official_eps, refresh_official_eps
from unittest.mock import patch
ROOT = Path(__file__).resolve().parents[1]
class RefinedOverviewTests(unittest.TestCase):
    def test_verified_unimicron_2303_summary(self):
        x=make_finance_dashboard(ROOT, '2303', {'close':125.5,'volume':0,'trade_date':'2026-10-23','dividend_count_3y':3})
        self.assertEqual(x['metrics'][0]['value'], '14.99 倍')
        self.assertEqual(x['metrics'][1]['value'], '6.00 元')
        self.assertEqual(x['metrics'][3]['value'], '2.57%')
        self.assertEqual(x['metrics'][4]['value'], '2.70 倍')
        self.assertEqual(x['overview']['volume'], '尚無可靠數值')
        self.assertTrue(x['overview']['quote_stale'])
    def test_real_tpex_field_names_parse(self):
        row={'Date':'1151113','SecuritiesCompanyCode':'6488','PriceEarningRatio':'35.47','YieldRatio':'1.22','PriceBookRatio':'2.28'}
        code,x=parse_valuation(row,'上櫃')
        self.assertEqual(code,'6488')
        self.assertEqual((x['per'],x['yield_percent'],x['pbr']),(35.47,1.22,2.28))
        self.assertEqual(x['date'],'2026-11-13')
    def test_official_eps_parse(self):
        code,x=parse_official_eps({'公司代號':'2303','年度':'115','季別':'3','出表日期':'1151116','基本每股盈餘(元)':'6.00'})
        self.assertEqual(code,'2303');self.assertEqual(x['reported_eps'],6.00)
        self.assertEqual(x['reported_eps_period'],'2026-Q3')
    def test_bulk_eps_preserves_existing_revenue(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)
            (folder/'company_financials.json').write_text(json.dumps({'stocks':{'2303':{'revenue':[{'month':'2026-09','revenue':1e10}]}}}),encoding='utf-8')
            rows=[{'公司代號':str(1000+i),'年度':'115','季別':'3','出表日期':'1151116','基本每股盈餘(元)':'2.1'} for i in range(200)]
            rows.append({'公司代號':'2303','年度':'115','季別':'3','出表日期':'1151116','基本每股盈餘(元)':'6.0'})
            with patch('refresh_financial_data._get_list', return_value=rows):
                result=refresh_official_eps(folder,session=object())
            self.assertEqual(result['count'],201)
            saved=json.loads((folder/'company_financials.json').read_text(encoding='utf-8'))['stocks']['2303']
            self.assertEqual(len(saved['revenue']),1)
            self.assertEqual(saved['reported_eps'],6.0)
    def test_no_duplicate_quote_and_profile_summary(self):
        s=(ROOT/'Templates/company_detail.html').read_text(encoding='utf-8')
        self.assertEqual(s.count("{% include '_stock_finance_insights.html' %}"),1)
        self.assertNotIn('<div class="cards">',s)
        s=(ROOT/'Templates/_company_profile_panel.html').read_text(encoding='utf-8')
        self.assertNotIn('{{ fields(company_extra.financial_fields) }}',s)
        self.assertIn('href="#stock-insights"',s)
    def test_jinja_compiles(self):
        env=Environment(loader=FileSystemLoader(ROOT/'Templates'))
        for path in (ROOT/'Templates').glob('*.html'):
            env.get_template(path.name)
if __name__=='__main__':unittest.main()
