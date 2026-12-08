import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from stock_kline import (normalize_candles, parse_twse, parse_tpex, group_candles,
                         obtain_kline, read_cache)

class KlineRepairTests(unittest.TestCase):
    @staticmethod
    def quotes(n=100):
        start=date(2026,1,1)
        return [{'time':(start+timedelta(days=i)).isoformat(),
                 'open':100+i,'high':103+i,'low':98+i,'close':101+i}
                for i in range(n)]

    def test_official_twse_parser(self):
        data=parse_twse({'stat':'OK','data':[['115/11/13','42,000','', '151.5','156','149.5','154.5']]})
        self.assertEqual(data[0]['time'],'2026-11-13')
        self.assertEqual(data[0]['close'],154.5)

    def test_otc_parser(self):
        rows=parse_tpex({'tables':[{'data':[['115/11/13','12,000','','64','67','63','66']]}]})
        self.assertEqual(rows[0]['close'],66.0)

    def test_normalization_rejects_fakes(self):
        rows=normalize_candles([{'time':'2026-11-13','open':'100','high':'95','low':'90','close':'100'},
                                {'time':'2026-11-13','open':'100','high':'105','low':'90','close':'102'}])
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['close'],102)

    def test_weekly_and_monthly_aggregation(self):
        rows=[{'time':'2026-11-02','open':10,'high':11,'low':9,'close':10},
              {'time':'2026-11-03','open':10,'high':12,'low':9,'close':12},
              {'time':'2026-11-09','open':12,'high':13,'low':11,'close':12}]
        w=group_candles(rows,'1wk')
        self.assertEqual(len(w),2)
        self.assertEqual((w[0]['open'],w[0]['close'],w[0]['high']),(10,12,12))
        m=group_candles(rows,'1mo')
        self.assertEqual(len(m),1)
        self.assertEqual((m[0]['open'],m[0]['close']),(10,12))

    def test_cache_success_and_offline_fallback(self):
        with tempfile.TemporaryDirectory() as folder:
            candles=self.quotes()
            a, source, _, err=obtain_kline(folder,'2344','上市','2344.TW','1d',
                                            yahoo_fetch=lambda symbol: candles)
            self.assertFalse(err)
            self.assertEqual(len(a),len(candles))
            cached, saved=read_cache(folder,'2344')
            self.assertEqual(len(cached),len(candles))
            self.assertTrue(saved)
            b,src,_,err=obtain_kline(folder,'2344','上市','2344.TW','1wk',
                                      yahoo_fetch=lambda s: (_ for _ in ()).throw(RuntimeError('offline')))
            self.assertTrue(b)
            self.assertIn('快取',src)

    def test_official_fallback(self):
        with tempfile.TemporaryDirectory() as folder:
            a,source,_,error=obtain_kline(folder,'2344','上市','2344.TW','1mo',
                  yahoo_fetch=lambda s: (_ for _ in ()).throw(ValueError('Yahoo offline')),
                  official_fetch=lambda code, market: self.quotes())
            self.assertFalse(error)
            self.assertEqual(source,'官方歷史股價')
            self.assertGreater(len(a),2)

    def test_no_fabricated_data_when_everything_fails(self):
        with tempfile.TemporaryDirectory() as folder:
            a,source,_,error=obtain_kline(folder,'2344','上市','2344.TW','1d',
                  yahoo_fetch=lambda s: [], official_fetch=lambda code,market: [])
            self.assertEqual(a,[])
            self.assertTrue(error)

if __name__=='__main__': unittest.main()
