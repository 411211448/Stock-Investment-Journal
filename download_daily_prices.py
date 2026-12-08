"""更新最近已完成交易日股價，台北時間14:00起可納入當日；排程/手動使用相同入口。"""
import argparse
import json
import logging
import math
import os
import sqlite3
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import yfinance as yf
from market_clock import market_cutoff

ROOT = Path(__file__).resolve().parent
DB_FILE = ROOT / 'stock_prices.db'
TW = timezone(timedelta(hours=8))
LOG = logging.getLogger(__name__)


def number(value):
    try:
        n = float(value)
        return n if math.isfinite(n) else None
    except (ValueError, TypeError):
        return None


def init_db(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS stock_daily_cache (
        symbol TEXT PRIMARY KEY, name TEXT, market TEXT, trade_date TEXT,
        close REAL, volume REAL, avg_volume_20 REAL,
        dividend_count_3y INTEGER, revenue_growth REAL,
        price_updated_at TEXT, growth_updated_at TEXT)''')
    conn.commit()


def get_ticker_frame(data, ticker, single):
    if data is None or data.empty:
        return pd.DataFrame()
    if isinstance(data.columns, pd.MultiIndex):
        for level in (0, 1):
            if ticker in data.columns.get_level_values(level):
                return data.xs(ticker, axis=1, level=level).copy()
        return pd.DataFrame()
    return data.copy() if single else pd.DataFrame()


def completed_frame(frame, cutoff):
    if frame.empty or 'Close' not in frame:
        return pd.DataFrame()
    frame = frame.dropna(subset=['Close']).sort_index()
    # 用台北的交易日期，避免 UTC 前一天造成日期偏移。
    idx = pd.to_datetime(frame.index)
    if idx.tz is not None:
        idx = idx.tz_convert('Asia/Taipei')
    frame.index = idx
    frame = frame.loc[[d <= cutoff for d in idx.date]]
    return frame.loc[~frame.index.duplicated(keep='last')]


def download(tickers, start, cutoff):
    return yf.download(tickers=tickers, start=start.isoformat(),
        end=(cutoff + timedelta(days=1)).isoformat(), interval='1d',
        group_by='ticker', auto_adjust=False, actions=True,
        threads=3, progress=False, timeout=20)


def reference_date(cutoff, fetch=download):
    """指數實際交易日作休市參考；無法取得時不假裝更新成功。"""
    frame = completed_frame(get_ticker_frame(
        fetch(['^TWII'], cutoff-timedelta(days=40), cutoff), '^TWII', True), cutoff)
    if frame.empty:
        raise RuntimeError('無法確認最近交易日（加權指數無資料）；請檢查 Yahoo 連線或限流')
    target = frame.index[-1].date()
    if (cutoff-target).days > 14:
        raise RuntimeError(f'參考行情也已過期：{target}，拒絕當作最新資料')
    return target


def save_quote(conn, stock, hist, target, now, dividends=False):
    code = str(stock['股票代號'])
    if hist.empty:
        return 'missing'
    day = hist.index[-1].date().isoformat()
    if day != target.isoformat():
        return 'stale'
    row = hist.iloc[-1]
    close, volume = number(row.get('Close')), number(row.get('Volume'))
    if close is None or close <= 0 or volume is None or volume < 0:
        return 'invalid'
    prior = conn.execute('SELECT trade_date FROM stock_daily_cache WHERE symbol=?', (code,)).fetchone()
    if prior and str(prior[0] or '') > day:
        return 'newer_preserved'
    volumes = pd.to_numeric(hist['Volume'].iloc[-21:-1], errors='coerce').dropna()
    avg = number(volumes.mean()) if len(volumes) == 20 else None
    count = None
    if dividends and 'Dividends' in hist:
        recent = hist.loc[[d >= target-timedelta(days=1095) for d in hist.index.date]]
        count = int((pd.to_numeric(recent['Dividends'], errors='coerce').fillna(0)>0).sum())
    conn.execute('''INSERT INTO stock_daily_cache
        (symbol,name,market,trade_date,close,volume,avg_volume_20,dividend_count_3y,price_updated_at)
        VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(symbol) DO UPDATE SET
        name=excluded.name,market=excluded.market,trade_date=excluded.trade_date,
        close=excluded.close,volume=excluded.volume,avg_volume_20=excluded.avg_volume_20,
        dividend_count_3y=COALESCE(excluded.dividend_count_3y,stock_daily_cache.dividend_count_3y),
        price_updated_at=excluded.price_updated_at''',
        (code,stock['股票名稱'],stock['市場'],day,close,volume,avg,count,now.isoformat()))
    return 'updated'


def write_status(folder, status):
    path = folder/'stock_price_update_status.json'
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(status,ensure_ascii=False,indent=2),encoding='utf-8')
    os.replace(tmp,path)


def _run(folder=ROOT, *, limit=0, symbols=None, dividends=False, growth=False,
        fetch=download, now=None, pause=time.sleep):
    folder = Path(folder).resolve()
    now = now or datetime.now(TW)
    now = now.astimezone(TW)
    cutoff = market_cutoff(now)
    status = dict(started_at=now.isoformat(),cutoff=str(cutoff),database=str(folder/'stock_prices.db'),
        state='running',target_date=None,updated=0,problems=[],total=0)
    write_status(folder,status)
    try:
        stocks = json.loads((folder/'全部台股基本資料.json').read_text(encoding='utf-8-sig'))
        if symbols:
            selected=set(symbols)
            stocks=[s for s in stocks if str(s['股票代號']) in selected]
            unknown=selected-{str(s['股票代號']) for s in stocks}
            if unknown:raise ValueError('清單找不到股票：'+','.join(sorted(unknown)))
        if limit:stocks=stocks[:limit]
        if not stocks:raise ValueError('沒有可更新的股票')
        status['total']=len(stocks)
        target=reference_date(cutoff,fetch)
        status['target_date']=target.isoformat()
        write_status(folder,status)
        LOG.info('目標交易日 %s；資料庫 %s；共 %s 檔',target,status['database'],len(stocks))
        db_path=folder/'stock_prices.db'
        with sqlite3.connect(db_path,timeout=60) as conn:
            init_db(conn)
            backups=folder/'database_backups';backups.mkdir(exist_ok=True)
            backup=backups/f'stock_prices_before_update_{now.strftime("%Y%m%d_%H%M%S_%f")}.db'
            with sqlite3.connect(backup) as dest:conn.backup(dest)
            start=target-timedelta(days=1100 if dividends else 80)
            for offset in range(0,len(stocks),30):
                batch=stocks[offset:offset+30]
                frames={}
                try:
                    data=fetch([s['Yahoo代號'] for s in batch],start,cutoff)
                    frames={s['Yahoo代號']:completed_frame(get_ticker_frame(data,s['Yahoo代號'],len(batch)==1),cutoff) for s in batch}
                except Exception as exc:LOG.warning('批次失敗，逐檔重試：%s',exc)
                for s in batch:
                    ticker=s['Yahoo代號'];hist=frames.get(ticker,pd.DataFrame())
                    if hist.empty or hist.index[-1].date()!=target:
                        try:
                            pause(.3)
                            hist=completed_frame(get_ticker_frame(fetch([ticker],start,cutoff),ticker,True),cutoff)
                        except Exception as exc:LOG.warning('%s 重試失敗：%s',ticker,exc)
                    result=save_quote(conn,s,hist,target,now,dividends)
                    if result=='updated':status['updated']+=1
                    else:status['problems'].append({'symbol':s['股票代號'],'reason':result,
                        'source_date':str(hist.index[-1].date()) if not hist.empty else None})
                conn.commit()
                write_status(folder,status)
                LOG.info('進度 %d/%d；更新 %d；未更新 %d',min(offset+30,len(stocks)),len(stocks),status['updated'],len(status['problems']))
                pause(.5)
            if growth:
                for s in stocks:
                    try:
                        value=number((yf.Ticker(s['Yahoo代號']).info or {}).get('revenueGrowth'))
                        if value is not None:conn.execute('UPDATE stock_daily_cache SET revenue_growth=?,growth_updated_at=? WHERE symbol=?',(value,now.isoformat(),s['股票代號']))
                    except Exception as exc:LOG.warning('%s 營收未更新：%s',s['股票代號'],exc)
                conn.commit()
        status['state']='success' if status['updated']==len(stocks) else 'partial' if status['updated'] else 'failed'
    except Exception as exc:
        LOG.exception('更新未完成')
        status['state']='failed';status['error']=str(exc)
    finally:
        status['finished_at']=datetime.now(TW).isoformat()
        write_status(folder,status)
    LOG.info('結果 %s：%s',status['state'],status)
    return status


def run(folder=ROOT, **kwargs):
    # OS 鎖會隨程序結束自動釋放，避免手動更新與排程同時改寫。
    folder=Path(folder).resolve()
    lock=(folder/'stock_prices_update.lock').open('a+b')
    try:
        if os.name=='nt':
            import msvcrt
            lock.seek(0);lock.write(b'0');lock.flush();lock.seek(0)
            msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(lock.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
    except OSError:
        lock.close()
        return {'state':'failed','target_date':None,'updated':0,'total':0,'problems':[],
                'error':'已有股價更新工作正在執行，請等待完成'}
    try:
        # 財務附加選項或測試注入下載器沿用 Yahoo；日常股價優先官方整批行情。
        if not kwargs.get('dividends') and not kwargs.get('growth') and 'fetch' not in kwargs:
            from official_daily_prices import run_official
            return run_official(folder,**kwargs)
        return _run(folder,**kwargs)
    finally:
        lock.close()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--limit',type=int,default=0)
    parser.add_argument('--symbols',nargs='+',help='只更新指定代號；排程請勿加這個參數')
    parser.add_argument('--dividends',action='store_true',help='同時更新三年配息（較慢）；平日保留既有配息資料')
    parser.add_argument('--growth',action='store_true')
    args=parser.parse_args()
    if args.limit<0:parser.error('--limit 不能是負數')
    logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s',handlers=[
        logging.FileHandler(ROOT/'stock_prices_update.log',encoding='utf-8'),logging.StreamHandler()])
    outcome=run(limit=args.limit,symbols=args.symbols,dividends=args.dividends,growth=args.growth)
    if outcome.get('error'):print('未完成原因：',outcome['error'])
    print('交易日：',outcome['target_date'],'；已更新：',outcome['updated'],'/',outcome['total'])
    print('報告：',ROOT/'stock_price_update_status.json')
    return 0 if outcome['state']=='success' else 2 if outcome['state']=='partial' else 1

if __name__=='__main__':sys.exit(main())
