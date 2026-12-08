# -*- coding: utf-8 -*-
"""在 Windows PowerShell 執行：py 診斷並更新.py 2597
列印 HTTP 連線檢查及個股更新結果，包含錯誤；不會更動交易資料庫。
"""
import sys, re, json
from datetime import datetime
from pathlib import Path
import requests
from refresh_financial_data import (
    refresh_valuations, refresh_official_eps, refresh_official_revenues,
    refresh_historical_revenues, refresh_official_prices, refresh_yahoo_metrics,
    VALUATION_FEEDS, REVENUE_FEEDS
)
ROOT=Path(__file__).resolve().parent

def main():
    code=(sys.argv[1] if len(sys.argv)>1 else '2597').strip()
    if not re.fullmatch(r'\d{4}',code): raise SystemExit('股票代號必須是4位數')
    listing=json.loads((ROOT/'全部台股基本資料.json').read_text(encoding='utf8'))
    item=next((r for r in listing if str(r.get('股票代號'))==code),None)
    if not item: raise SystemExit(f'股票代號 {code} 不在本地股票清單')
    print(f'查詢 {code} {item.get("股票名稱")} ，所有數值採官方／公開快取，缺值不亂填')
    actions=[
        ('TWSE 上市盤後收盤與成交量',lambda:refresh_official_prices(ROOT)),
        ('上市/上櫃 PE / PBR / 殖利率',lambda:refresh_valuations(ROOT)),
        ('上市官方 EPS',lambda:refresh_official_eps(ROOT)),
        ('上市/上櫃最新月營收',lambda:refresh_official_revenues(ROOT)),
        ('這檔股票近 24 個月營收 FinMind',lambda:refresh_historical_revenues(code,ROOT)),
        ('Yahoo 額外財務欄位',lambda:refresh_yahoo_metrics(code,item.get('Yahoo代號'),ROOT)),
    ]
    log=[]
    for title,fn in actions:
        print('\n【'+title+'】')
        try:
            res=fn()
            for k in ('success','errors'):
                for msg in res.get(k,[]):
                    print(('成功' if k=='success' else '失敗')+'：'+msg)
                    log.append(('成功' if k=='success' else '失敗')+' '+title+'：'+msg)
            if not res.get('success') and not res.get('errors'):
                msg='無更新資訊';print(msg);log.append(title+'：'+msg)
        except Exception as exc:
            msg=f'{type(exc).__name__}: {exc}'
            print('執行錯誤：'+msg);log.append(title+'：'+msg)
    path=ROOT/'更新診斷結果.txt'
    path.write_text(f'執行時間：{datetime.now().isoformat(timespec="seconds")}，股票：{code}\n'+'\n'.join(log)+'\n',encoding='utf8')
    print('\n診斷報告：',path)
    print('提醒：預估本益比 Forward PE 沒有分析師預測時不會有值；歷史營收 FinMind 可能限流。')
if __name__=='__main__':main()
