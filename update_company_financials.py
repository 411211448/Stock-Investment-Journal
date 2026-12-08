# -*- coding: utf-8 -*-
r"""下載實際月營收/季財報到獨立 JSON，不動股價、選股和交易資料庫。

PowerShell:
  .\.venv\Scripts\python.exe update_company_financials.py --code 1101
  .\.venv\Scripts\python.exe update_company_financials.py --codes 1101,2330,2317
  .\.venv\Scripts\python.exe update_company_financials.py --all --delay 2
  $env:FINMIND_TOKEN='你的token' （選用；API 有流量限制）
"""
import argparse
from datetime import date, timedelta, datetime, timezone
import json
import math
import os
from pathlib import Path
import time
import requests

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'company_financials.json'
API = 'https://api.finmindtrade.com/api/v4/data'


def fetch(session, dataset, code, start, token):
    params = {'dataset':dataset,'data_id':code,'start_date':start}
    headers = {'Authorization':f'Bearer {token}'} if token else {}
    resp = session.get(API, params=params, headers=headers, timeout=35)
    resp.raise_for_status()
    payload = resp.json()
    if not isinstance(payload,dict) or payload.get('status') != 200 or not isinstance(payload.get('data'),list):
        raise RuntimeError(f'API 非正常回應：{str(payload.get("msg") if isinstance(payload,dict) else payload)[:160]}')
    return payload['data']


def valid_number(val):
    try:
        n=float(val)
        return n if math.isfinite(n) else None
    except (ValueError,TypeError): return None


def parse_revenue(rows):
    values={}
    for r in rows:
        try:
            y=int(r.get('revenue_year'));m=int(r.get('revenue_month'))
            v=valid_number(r.get('revenue'))
            if y<2000 or not 1<=m<=12 or v is None or v<0:continue
            values[(y,m)]=v
        except (TypeError,ValueError):continue
    answer=[]
    for (y,m),revenue in sorted(values.items()):
        last=values.get((y-1,m))
        yoy=(revenue/last-1) if last is not None and last>0 else None
        answer.append({'month':f'{y:04d}-{m:02d}','revenue':revenue,'yoy':yoy})
    return answer[-24:]


def parse_financial(rows):
    per_period={}
    for item in rows:
        period=str(item.get('date',''))
        typ=str(item.get('type',''))
        val=valid_number(item.get('value'))
        if len(period)!=10 or val is None or not typ:continue
        per_period.setdefault(period,{})[typ]=val
    if not per_period:return {}
    date_=sorted(per_period)[-1]
    obj=per_period[date_]
    def first(*keys):
        for k in keys:
            if k in obj:return obj[k]
        return None
    rev=first('Revenue','OperatingRevenue','OperatingRevenueNet')
    gp=first('GrossProfit')
    op=first('OperatingIncome','OperatingIncomeLoss','IncomeFromOperations')
    return {'period':date_,'eps':first('EPS'), 'revenue':rev,
            'gross_margin':gp/rev*100 if rev is not None and rev>0 and gp is not None else None,
            'operating_margin':op/rev*100 if rev is not None and rev>0 and op is not None else None}


def save_database(companies):
    tmp=OUT.with_suffix('.tmp')
    data={'updated_at':datetime.now(timezone.utc).isoformat(timespec='seconds'), 'stocks':companies}
    tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf8')
    os.replace(tmp,OUT)


def main():
    p=argparse.ArgumentParser(description='更新上市上櫃個股月營收與季財報')
    group=p.add_mutually_exclusive_group(required=True)
    group.add_argument('--code',help='單一股票代號，例如 1101')
    group.add_argument('--codes',help='逗號分隔，例如 1101,2330')
    group.add_argument('--all',action='store_true',help='更新全部股票，需要較多 API 額度')
    p.add_argument('--delay',type=float,default=2.0,help='每次請求間隔秒數，預設 2 秒')
    args=p.parse_args()
    if args.delay < 0:p.error('delay 不可小於零')
    if args.all:
        all_path=ROOT/'全部台股基本資料.json'
        if not all_path.exists():p.error('找不到 全部台股基本資料.json')
        codes=[str(r['股票代號']) for r in json.loads(all_path.read_text(encoding='utf8')) if r.get('股票代號')]
    else:
        codes=[args.code] if args.code else args.codes.split(',')
    codes=list(dict.fromkeys(str(code).strip() for code in codes))
    if any(len(code)!=4 or not code.isdigit() for code in codes):p.error('請使用四位數台股代號')
    existing={'stocks':{}}
    if OUT.exists():
        try:existing=json.loads(OUT.read_text(encoding='utf8'))
        except (ValueError,OSError):p.error('既有 company_financials.json 無法解析，請先備份檢查')
    companies=existing.get('stocks') if isinstance(existing.get('stocks'),dict) else {}
    start=(date.today()-timedelta(days=900)).isoformat()
    token=os.getenv('FINMIND_TOKEN','').strip()
    success=0
    with requests.Session() as session:
        for index,code in enumerate(codes,1):
            stock=dict(companies.get(code) or {})
            print(f'[{index}/{len(codes)}] 更新 {code}…')
            updated=False
            for dataset,parse,key in [
                ('TaiwanStockMonthRevenue',parse_revenue,'revenue'),
                ('TaiwanStockFinancialStatements',parse_financial,'latest_quarter'),
            ]:
                try:
                    records=fetch(session,dataset,code,start,token)
                    parsed=parse(records)
                    if parsed:
                        stock[key]=parsed
                        updated=True
                        print('  ',dataset,'成功：',len(parsed) if isinstance(parsed,list) else parsed.get('period',''))
                    else: print('  ',dataset,'無資料，保留既有快取')
                except (requests.RequestException,ValueError,RuntimeError) as exc:
                    print('  ',dataset,'下載失敗：',str(exc)[:150],'; 保留既有快取')
                if args.delay:time.sleep(args.delay)
            if updated:
                stock['source']='FinMind TaiwanStockMonthRevenue / TaiwanStockFinancialStatements'
                stock['updated_at']=datetime.now(timezone(timedelta(hours=8))).isoformat(timespec='seconds')
                companies[code]=stock
                save_database(companies)
                success+=1
        print(f'完成，成功更新 {success}/{len(codes)} 檔。請重新整理個股詳情頁。')

if __name__=='__main__':main()
