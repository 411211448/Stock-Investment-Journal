# -*- coding: utf-8 -*-
"""一次批次抓取上市、上櫃股票本益比、殖利率、股價淨值比。原檔有錯不覆蓋。"""
import json
import os
from pathlib import Path
from datetime import datetime, timezone, timedelta
import requests
from company_financial_data import safe_number

ROOT=Path(__file__).resolve().parent
OUT=ROOT/'company_valuations.json'
URLS={
    '上市':'https://openapi.twse.com.tw/v1/exchangeReport/BWIBBU_ALL',
    '上櫃':'https://www.tpex.org.tw/openapi/v1/tpex_mainboard_peratio_analysis',
}


def field(item, *names):
    for name in names:
        v=item.get(name)
        if v is not None and str(v).strip(): return str(v).strip()
    return ''


def parse_one(row, market):
    code=field(row,'Code','SecuritiesCompanyCode','股票代號','代號','證券代號','證券代碼')
    if len(code)!=4 or not code.isdigit(): return None
    date=field(row,'Date','資料日期','日期')
    per=safe_number(field(row,'PEratio','本益比','PriceEarningRatio','本益比(倍)'))
    yld=safe_number(field(row,'DividendYield','殖利率','殖利率(%)','殖利率(％)','殖利率%','殖利率(%)'))
    pbr=safe_number(field(row,'PBratio','股價淨值比','PriceBookRatio'))
    if date.isdigit() and len(date)==7:
        date=f'{int(date[:3])+1911}-{date[3:5]}-{date[5:7]}'
    return code,{'date':date,'per':per if per and per>0 else None,
                 'yield_percent':yld if yld and yld>0 else None,
                 'pbr':pbr if pbr and pbr>0 else None,
                 'source':'TWSE' if market=='上市' else 'TPEx'}


def main():
    data={}; updated=datetime.now(timezone(timedelta(hours=8))).isoformat(timespec='seconds')
    if OUT.exists():
        try:
            old=json.loads(OUT.read_text(encoding='utf8'))
            if isinstance(old.get('stocks'),dict):data.update(old['stocks'])
        except (OSError,ValueError,TypeError):
            raise SystemExit('現有 company_valuations.json 讀取失敗，請先備份，沒有覆蓋')
    completed=0
    with requests.Session() as session:
        for market,url in URLS.items():
            print('取得',market,'估值資料…')
            try:
                r=session.get(url,timeout=45,headers={'User-Agent':'StockJournal/1.0','Accept':'application/json'})
                r.raise_for_status()
                records=r.json()
                if not isinstance(records,list): raise RuntimeError(f'{market} API 格式不是陣列')
                parsed={}
                for row in records:
                    if not isinstance(row,dict): continue
                    item=parse_one(row,market)
                    if item:parsed[item[0]]=item[1]
                if len(parsed)<100:raise RuntimeError(f'{market} 只有 {len(parsed)} 檔，請檢查來源欄位')
                data.update(parsed)
                completed+=1
                print('已解析',len(parsed),'檔')
            except (requests.RequestException, ValueError, RuntimeError) as exc:
                print(f'{market}更新失敗：{exc}；其他市場和舊快取不受影響')
    if completed==0:
        raise SystemExit('兩個 API 均未成功，沒有覆蓋舊檔')
    tmp=OUT.with_suffix('.tmp')
    tmp.write_text(json.dumps({'updated_at':updated,'stocks':data},ensure_ascii=False,indent=2),encoding='utf8')
    os.replace(tmp,OUT)
    print('已更新',len(data),'檔估值資訊：',OUT)


if __name__=='__main__':main()
