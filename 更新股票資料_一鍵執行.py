# -*- coding: utf-8 -*-
"""需要網路，更新真實官方估值、收盤、EPS，以及指定股票的歷史月營收。
使用：py 更新股票資料_一鍵執行.py 2546
"""
import re
import sys
from pathlib import Path
from refresh_financial_data import (refresh_official_prices, refresh_valuations,
    refresh_official_eps, refresh_official_revenues, refresh_historical_revenues,
    refresh_yahoo_metrics)
import json

if __name__ == '__main__':
    code = (sys.argv[1] if len(sys.argv) > 1 else '2546').strip()
    if not re.fullmatch(r'\d{4}', code):
        raise SystemExit('請輸入四碼股票代號，例如：py 更新股票資料_一鍵執行.py 2546')
    folder = Path(__file__).resolve().parent
    listing = json.loads((folder/'全部台股基本資料.json').read_text(encoding='utf-8'))
    item = next((r for r in listing if str(r.get('股票代號')) == code), None)
    if not item:
        raise SystemExit('股票代號不在上市／上櫃清單中')
    for title, fn in [
        ('盤後成交價與成交量（上市）', lambda: refresh_official_prices(folder)),
        ('官方本益比、股價淨值比、殖利率', lambda: refresh_valuations(folder)),
        ('上市 EPS 公告', lambda: refresh_official_eps(folder)),
        ('全市場最新月營收', lambda: refresh_official_revenues(folder)),
        ('個股歷史月營收', lambda: refresh_historical_revenues(code, folder)),
        ('Yahoo 其他可用指標', lambda: refresh_yahoo_metrics(code, item.get('Yahoo代號'), folder)),
    ]:
        print('\n[',title,']')
        try:
            result = fn()
            for msg in result['success']: print('成功：',msg)
            for msg in result['errors']: print('提醒：',msg)
        except Exception as exc:
            print('失敗（保留舊資料）：',str(exc)[:200])
    print('\n完成，重新開啟個股詳情頁即可查看更新結果。')
