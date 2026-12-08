"""上市櫃指定日期整批行情；只接受來源明示的日期，不以今日時間冒充交易日。"""
import json
import logging
import math
import re
import sqlite3
import time
from datetime import datetime,timedelta
from pathlib import Path
import requests
from market_clock import market_cutoff

LOG=logging.getLogger(__name__)
URLS={'上市':'https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX',
      '上櫃':'https://www.tpex.org.tw/www/zh-tw/afterTrading/dailyQuotes'}


def number(v):
    try:
        n=float(str(v).replace(',','').strip())
        return n if math.isfinite(n) else None
    except (TypeError,ValueError):return None


def parse(payload,day,market):
    if not isinstance(payload,dict):raise ValueError('官方回應格式不是物件')
    if str(payload.get('date',''))!=day.strftime('%Y%m%d'):
        if '沒有' in str(payload.get('stat')) or not payload.get('tables'):return {}
        raise ValueError(f'{market}來源回應日期不符：{payload.get("date")} / {day}')
    keys=('證券代號','收盤價','成交股數') if market=='上市' else ('代號','收盤','成交股數')
    quotes={}
    for table in payload.get('tables',[]):
        fields=table.get('fields',[])
        if not all(k in fields for k in keys):continue
        for values in table.get('data',[]):
            row=dict(zip(fields,values));code=str(row.get(keys[0],'')).strip()
            if not re.fullmatch(r'\d{4}',code):continue
            close,volume=number(row.get(keys[1])),number(row.get(keys[2]))
            if close is not None and close>0 and volume is not None and volume>=0:
                quotes[code]={'close':close,'volume':volume}
    return quotes


def fetch_day(session,day,market):
    params={'date':day.strftime('%Y%m%d') if market=='上市' else day.strftime('%Y/%m/%d'),'response':'json'}
    params.update({'type':'ALLBUT0999'} if market=='上市' else {'id':''})
    for attempt in range(2):
        try:
            started=time.monotonic()
            with session.get(URLS[market],params=params,timeout=(8,12),stream=True) as r:
                r.raise_for_status()
                chunks=[]
                size=0
                for chunk in r.iter_content(chunk_size=1024):
                    if time.monotonic()-started>25:
                        raise requests.Timeout('官方行情回應超過25秒，稍後由排程重試')
                    size+=len(chunk)
                    if size>20_000_000:raise ValueError('官方行情回應過大')
                    chunks.append(chunk)
                return parse(json.loads(b''.join(chunks).decode('utf-8-sig')),day,market)
        except (requests.RequestException,ValueError):
            if attempt:raise
            time.sleep(2)


def run_official(folder,*,limit=0,symbols=None,now=None,**unused):
    from download_daily_prices import TW,init_db,write_status
    now=(now or datetime.now(TW)).astimezone(TW)
    folder=Path(folder);cutoff=market_cutoff(now)
    status=dict(started_at=now.isoformat(),cutoff=str(cutoff),database=str(folder/'stock_prices.db'),
        source='TWSE / TPEx dated daily reports',state='running',target_date=None,updated=0,total=0,problems=[],errors=[])
    write_status(folder,status)
    try:
        stocks=json.loads((folder/'全部台股基本資料.json').read_text(encoding='utf-8-sig'))
        if symbols:
            stocks=[s for s in stocks if str(s['股票代號']) in set(symbols)]
            missing=set(symbols)-{str(s['股票代號']) for s in stocks}
            if missing:raise ValueError('清單找不到股票：'+','.join(sorted(missing)))
        if limit:stocks=stocks[:limit]
        if not stocks:raise ValueError('沒有要更新的股票')
        status['total']=len(stocks)
        with requests.Session() as session,sqlite3.connect(folder/'stock_prices.db',timeout=60) as conn:
            session.headers.update({'User-Agent':'Mozilla/5.0','Accept':'application/json'})
            init_db(conn)
            backups=folder/'database_backups';backups.mkdir(exist_ok=True)
            with sqlite3.connect(backups/f'stock_prices_before_update_{now.strftime("%Y%m%d_%H%M%S_%f")}.db') as dest:conn.backup(dest)
            conn.execute('CREATE TABLE IF NOT EXISTS stock_price_history(symbol TEXT,trade_date TEXT,close REAL,volume REAL,PRIMARY KEY(symbol,trade_date))')
            conn.execute('CREATE TABLE IF NOT EXISTS official_price_days(trade_date TEXT PRIMARY KEY,twse INTEGER,tpex INTEGER)')
            # 一次回補最近21個實際交易日，之後每天只需補缺少的交易日。
            day=cutoff;days=[];quotes_by_market={};history_error=[]
            while len(days)<21 and (cutoff-day).days<60:
                if day.weekday()>=5:day-=timedelta(days=1);continue
                cached=conn.execute('SELECT twse,tpex FROM official_price_days WHERE trade_date=?',(str(day),)).fetchone()
                # 最新日仍重新抓取，以容許來源更正資料。
                if cached and all(cached) and days:
                    days.append(day);day-=timedelta(days=1);continue
                try:
                    twse=fetch_day(session,day,'上市')
                except Exception as exc:
                    if not days:raise RuntimeError(f'無法確認最近交易日：{exc}') from exc
                    history_error.append(f'{day} 歷史上市行情失敗：{exc}');break
                if not twse:
                    day-=timedelta(days=1);continue
                if len(twse)<100:raise ValueError(f'{day} 上市行情過少，拒絕更新')
                if not days:
                    status['target_date']=str(day);write_status(folder,status)
                    LOG.info('官方目標交易日 %s；資料庫 %s',day,status['database'])
                tpex={}
                try:
                    tpex=fetch_day(session,day,'上櫃')
                    if len(tpex)<100:raise ValueError('上櫃行情不足100檔')
                except Exception as exc:
                    history_error.append(f'{day} 上櫃行情失敗：{exc}');tpex={}
                if not days:quotes_by_market={'上市':twse,'上櫃':tpex}
                for market,quotes in [('上市',twse),('上櫃',tpex)]:
                    conn.executemany('INSERT OR REPLACE INTO stock_price_history VALUES (?,?,?,?)',
                        [(code,str(day),q['close'],q['volume']) for code,q in quotes.items()])
                conn.execute('INSERT OR REPLACE INTO official_price_days VALUES (?,?,?)',(str(day),1,int(bool(tpex))))
                conn.commit();days.append(day)
                LOG.info('歷史行情 %d/21：%s，上市 %d 檔、上櫃 %d 檔',len(days),day,len(twse),len(tpex))
                day-=timedelta(days=1);time.sleep(.4)
            if not days:raise ValueError('最近60天找不到有效交易日')
            target=days[0]
            for stock in stocks:
                code=str(stock['股票代號']);quote=quotes_by_market.get(stock['市場'],{}).get(code)
                if not quote:
                    status['problems'].append({'symbol':code,'reason':'官方目標日無有效收盤價，可能停牌、下市或來源缺值'});continue
                old=conn.execute('SELECT trade_date FROM stock_daily_cache WHERE symbol=?',(code,)).fetchone()
                if old and str(old[0] or '')>str(target):
                    status['problems'].append({'symbol':code,'reason':'本機交易日較新，保留原資料'});continue
                prior=conn.execute('SELECT volume FROM stock_price_history WHERE symbol=? AND trade_date<? ORDER BY trade_date DESC LIMIT 20',(code,str(target))).fetchall()
                avg=sum(x[0] for x in prior)/20 if len(prior)==20 else None
                # 不帶入過期均量；歷史不足時留空，不假造熱門型訊號。
                conn.execute('''INSERT INTO stock_daily_cache(symbol,name,market,trade_date,close,volume,avg_volume_20,price_updated_at)
                    VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(symbol) DO UPDATE SET name=excluded.name,market=excluded.market,
                    trade_date=excluded.trade_date,close=excluded.close,volume=excluded.volume,
                    avg_volume_20=excluded.avg_volume_20,price_updated_at=excluded.price_updated_at''',
                    (code,stock['股票名稱'],stock['市場'],str(target),quote['close'],quote['volume'],avg,now.isoformat()))
                status['updated']+=1
            conn.commit()
            status['history_sessions']=len(days)
            status['errors']=history_error
            status['missing_average_count']=sum(1 for stock in stocks if conn.execute('SELECT avg_volume_20 FROM stock_daily_cache WHERE symbol=?',(str(stock['股票代號']),)).fetchone() in (None,(None,)))
        status['state']='success' if status['updated']==status['total'] and not status['errors'] else 'partial' if status['updated'] else 'failed'
    except Exception as exc:
        LOG.exception('官方行情更新失敗');status['state']='failed';status['error']=str(exc)
    finally:
        status['finished_at']=datetime.now(TW).isoformat();write_status(folder,status)
    LOG.info('官方行情結果 %s：%d/%d；未更新 %d',status['state'],status['updated'],status['total'],len(status['problems']))
    return status
