import json
import sqlite3
from datetime import datetime,date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
import pandas as pd
from download_daily_prices import run,TW,completed_frame,get_ticker_frame

class PriceTests(TestCase):
    def setup_folder(self,folder):
        (folder/'全部台股基本資料.json').write_text(json.dumps([
            {'股票代號':'2330','股票名稱':'台積電','市場':'上市','Yahoo代號':'2330.TW'},
            {'股票代號':'5278','股票名稱':'尚凡','市場':'上櫃','Yahoo代號':'5278.TWO'}]),encoding='utf8')
    def frame(self,day,price=100):
        return pd.DataFrame({'Close':[price],'Volume':[1000],'Dividends':[0]},index=pd.to_datetime([day]))
    def fetch(self,day):
        def fn(tickers,start,cutoff):
            if tickers==['^TWII']:return self.frame(day)
            return pd.concat({t:self.frame(day) for t in tickers},axis=1)
        return fn
    def test_morning_excludes_today(self):
        with TemporaryDirectory() as temp:
            folder=Path(temp);self.setup_folder(folder);calls=[]
            def fetch(tickers,start,cutoff):
                calls.append(cutoff)
                return self.fetch('2026-11-16')(tickers,start,cutoff)
            result=run(folder,fetch=fetch,now=datetime(2026,11,17,13,59,tzinfo=TW),pause=lambda x:None)
            self.assertEqual(result['state'],'success');self.assertEqual(result['updated'],2)
            self.assertEqual(set(calls),{date(2026,11,16)})
            with sqlite3.connect(folder/'stock_prices.db') as c:self.assertEqual(c.execute('SELECT max(trade_date) FROM stock_daily_cache').fetchone()[0],'2026-11-16')
    def test_monday_uses_friday_from_market(self):
        with TemporaryDirectory() as temp:
            folder=Path(temp);self.setup_folder(folder)
            result=run(folder,fetch=self.fetch('2026-11-13'),now=datetime(2026,11,16,7,tzinfo=TW),pause=lambda x:None)
            self.assertEqual(result['target_date'],'2026-11-13');self.assertEqual(result['state'],'success')
    def test_holiday_uses_observed_session(self):
        with TemporaryDirectory() as temp:
            folder=Path(temp);self.setup_folder(folder)
            r=run(folder,fetch=self.fetch('2026-11-13'),now=datetime(2026,11,17,7,tzinfo=TW),pause=lambda x:None)
            self.assertEqual(r['target_date'],'2026-11-13')
    def test_old_stock_not_counted_success_and_existing_dividends_preserved(self):
        with TemporaryDirectory() as temp:
            folder=Path(temp);self.setup_folder(folder)
            run(folder,fetch=self.fetch('2026-11-13'),now=datetime(2026,11,16,7,tzinfo=TW),pause=lambda x:None)
            with sqlite3.connect(folder/'stock_prices.db') as c:c.execute('UPDATE stock_daily_cache SET dividend_count_3y=3')
            def fetch(tickers,start,cutoff):
                if tickers==['^TWII']:return self.frame('2026-11-16')
                return pd.concat({t:self.frame('2026-11-16' if t=='2330.TW' else '2026-10-23') for t in tickers},axis=1)
            r=run(folder,fetch=fetch,now=datetime(2026,11,17,7,tzinfo=TW),pause=lambda x:None)
            self.assertEqual(r['state'],'partial');self.assertEqual(r['updated'],1)
            with sqlite3.connect(folder/'stock_prices.db') as c:
                self.assertEqual(c.execute("SELECT trade_date,dividend_count_3y FROM stock_daily_cache WHERE symbol='5278'").fetchone(),('2026-11-13',3))
                self.assertEqual(c.execute("SELECT dividend_count_3y FROM stock_daily_cache WHERE symbol='2330'").fetchone()[0],3)
    def test_network_failure_records_error_no_erase(self):
        with TemporaryDirectory() as temp:
            folder=Path(temp);self.setup_folder(folder)
            run(folder,fetch=self.fetch('2026-11-13'),now=datetime(2026,11,16,7,tzinfo=TW),pause=lambda x:None)
            before=(folder/'stock_prices.db').read_bytes()
            def fail(*a):raise ConnectionError('offline')
            r=run(folder,fetch=fail,now=datetime(2026,11,17,7,tzinfo=TW),pause=lambda x:None)
            self.assertEqual(r['state'],'failed');self.assertEqual(before,(folder/'stock_prices.db').read_bytes())
            self.assertIn('offline',json.loads((folder/'stock_price_update_status.json').read_text())['error'])
    def test_no_date_rollback(self):
        with TemporaryDirectory() as temp:
            folder=Path(temp);self.setup_folder(folder)
            run(folder,fetch=self.fetch('2026-11-16'),now=datetime(2026,11,17,7,tzinfo=TW),pause=lambda x:None)
            r=run(folder,fetch=self.fetch('2026-11-13'),now=datetime(2026,11,16,7,tzinfo=TW),pause=lambda x:None)
            self.assertEqual(r['updated'],0)
            with sqlite3.connect(folder/'stock_prices.db') as c:self.assertEqual(c.execute('SELECT min(trade_date) FROM stock_daily_cache').fetchone()[0],'2026-11-16')
    def test_today_and_bad_dates_are_excluded(self):
        frame=pd.concat([self.frame('2026-11-16'),self.frame('2026-11-17')])
        self.assertEqual(len(completed_frame(frame,date(2026,11,16))),1)
