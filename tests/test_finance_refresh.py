# -*- coding: utf-8 -*-
"""以模擬的官方 API 回應測試快取；測試過程不會呼叫網路。"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from refresh_financial_data import (
    parse_valuation, parse_revenue,
    refresh_valuations, refresh_official_revenues, refresh_finmind_one,
)


class FakeResponse:
    def __init__(self, rows):
        self.rows = rows
    def raise_for_status(self):
        pass
    def json(self):
        return self.rows


class FakeSession:
    def __init__(self, market, month, fail_tpex=False):
        self.market = market
        self.month = month
        self.fail_tpex = fail_tpex
    def get(self, url, **kwargs):
        if self.fail_tpex and 'tpex.org.tw' in url:
            from requests import RequestException
            raise RequestException('mock connection blocked')
        if 'BWIBBU' in url or 'peratio' in url:
            return FakeResponse(self.market)
        if 't187ap05' in url:
            return FakeResponse(self.month)
        raise AssertionError('unknown mock URL: ' + url)


class FinanceTests(unittest.TestCase):
    def test_parsers(self):
        row = {'Date':'1151113','Code':'1101','PEratio':'78.14',
               'DividendYield':'2.93','PBratio':'0.88'}
        code, val = parse_valuation(row, '上市')
        self.assertEqual(code, '1101')
        self.assertEqual(val['date'], '2026-11-13')
        self.assertEqual(val['per'], 78.14)
        self.assertEqual(val['yield_percent'], 2.93)
        self.assertEqual(val['pbr'], 0.88)
        code, rev = parse_revenue({'公司代號':'1101','資料年月':'11510',
            '營業收入-當月營收':'1,200,000',
            '營業收入-去年同月增減(%)':'-5.25'}, '上市')
        self.assertEqual(code, '1101')
        self.assertEqual(rev['revenue'], 1_200_000_000)
        self.assertEqual(rev['yoy'], -0.0525)
        self.assertIsNone(parse_revenue({'公司代號':'1101','資料年月':'11510',
            '營業收入-當月營收':'--'}, '上市'))

    def test_update_and_preserve(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            old = {'updated_at':'old', 'stocks':{'2330':{'revenue':[{'month':'2026-09','revenue':1234,'yoy':0.1}],
                'latest_quarter':{'eps':12.34,'period':'2026-06-30'}}}}
            (folder/'company_financials.json').write_text(json.dumps(old),encoding='utf-8')
            (folder/'company_valuations.json').write_text(json.dumps({'stocks':{'1101':{'per':9.99}}}),encoding='utf-8')
            market = [{'Date':'1151113','Code':str(i),'PEratio':'10','DividendYield':'2.3','PBratio':'1.5'} for i in range(1101,1221)]
            months = [{'公司代號':str(i), '資料年月':'11510','營業收入-當月營收':'3000',
                '營業收入-去年同月增減(%)':'12.5'} for i in range(1101,1221)]
            sess = FakeSession(market, months, fail_tpex=True)
            val = refresh_valuations(folder, session=sess)
            self.assertEqual(val['count'],120)
            self.assertEqual(len(val['errors']),1)
            valuation_data = json.loads((folder/'company_valuations.json').read_text())
            self.assertEqual(valuation_data['stocks']['1101']['per'],10)
            rev = refresh_official_revenues(folder, session=sess)
            self.assertEqual(rev['count'],120)
            self.assertEqual(len(rev['errors']),1)
            financial_data = json.loads((folder/'company_financials.json').read_text())
            self.assertEqual(financial_data['stocks']['2330']['latest_quarter']['eps'],12.34)
            self.assertEqual(financial_data['stocks']['2330']['revenue'][0]['month'],'2026-09')
            self.assertEqual(financial_data['stocks']['1101']['revenue'][0]['revenue'],3000000)
            self.assertEqual(financial_data['stocks']['1101']['revenue'][0]['yoy'],.125)

    def test_eps_fetch_without_erasing_existing_revenue(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            content = {'stocks':{'1101':{'revenue':[{'month':'2026-10','revenue':10,'yoy':0.02}]}}}
            (folder/'company_financials.json').write_text(json.dumps(content),encoding='utf-8')
            response=[{'date':'2026-09-30', 'type':'EPS','value':3.4},
                      {'date':'2026-09-30', 'type':'Revenue','value':100000000}]
            with patch('update_company_financials.fetch', return_value=response):
                result = refresh_finmind_one('1101', folder=folder, session=FakeSession([],[]))
            self.assertEqual(result['count'],1)
            stored=json.loads((folder/'company_financials.json').read_text())['stocks']['1101']
            self.assertEqual(stored['latest_quarter']['eps'],3.4)
            self.assertEqual(stored['revenue'][0]['revenue'],10)


if __name__ == '__main__':
    unittest.main()
