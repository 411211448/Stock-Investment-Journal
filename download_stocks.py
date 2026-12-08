"""下載目前上市、上櫃公司基本資料；不含 ETF、興櫃、下市股票或歷史股價。"""
import csv
import json
import re
from datetime import datetime
from pathlib import Path

import requests

URLS = {
    '上市': 'https://openapi.twse.com.tw/v1/opendata/t187ap03_L',
    '上櫃': 'https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap03_O',
}
OUT = Path(__file__).resolve().parent


def get_field(row, *names):
    for name in names:
        val = row.get(name)
        if val is not None and str(val).strip() not in ('', '-', '－'):
            return str(val).strip()
    return ''


def download(market, url):
    response = requests.get(url, headers={'User-Agent': 'Mozilla/5.0', 'Accept': 'application/json'}, timeout=45)
    response.raise_for_status()
    records = response.json()
    if not isinstance(records, list) or not records:
        raise ValueError(f'{market} API 回傳資料格式不正確或為空')
    output = []
    for row in records:
        if not isinstance(row, dict):
            continue
        code = get_field(row, '公司代號', 'SecuritiesCompanyCode')
        if not re.fullmatch(r'\d{4}', code):
            continue
        name = get_field(row, '公司簡稱', 'CompanyAbbreviation', '公司名稱', 'CompanyName')
        industry = get_field(row, '產業別', 'SecuritiesIndustryCode')
        if not name:
            continue
        output.append({
            '股票代號': code,
            '股票名稱': name,
            '公司全名': get_field(row, '公司名稱', 'CompanyName') or name,
            '市場': market,
            '產業代碼': industry,
            'Yahoo代號': f'{code}.TW' if market == '上市' else f'{code}.TWO',
        })
    if not output:
        raise ValueError(f'{market} API 有回傳資料，但找不到有效股票代號，請檢查欄位名稱')
    return output


def main():
    all_stocks = []
    for market, url in URLS.items():
        print(f'正在下載{market}公司資料...')
        try:
            stocks = download(market, url)
        except (requests.RequestException, ValueError) as exc:
            print(f'下載失敗：{exc}')
            print('為避免產生不完整的「全部股票」檔案，已停止，不會覆蓋舊檔。')
            return
        print(f'{market}：{len(stocks)} 檔')
        all_stocks.extend(stocks)

    unique = {}
    for stock in all_stocks:
        unique[stock['股票代號']] = stock
    stocks = sorted(unique.values(), key=lambda x: x['股票代號'])
    fields = ['股票代號', '股票名稱', '公司全名', '市場', '產業代碼', 'Yahoo代號']
    with (OUT / '全部台股基本資料.csv').open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(stocks)
    with (OUT / '全部台股基本資料.json').open('w', encoding='utf-8') as f:
        json.dump(stocks, f, ensure_ascii=False, indent=2)
    with (OUT / 'stocks.json').open('w', encoding='utf-8') as f:
        json.dump({s['股票代號']: s['股票名稱'] for s in stocks}, f, ensure_ascii=False, indent=2)
    print(f'完成：共 {len(stocks)} 檔。檔案存放於：{OUT}')
    print('資料取得時間：', datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
    print('注意：產業代碼尚未轉成產業中文名稱；此檔不包含即時股價、成交量、財報。')


if __name__ == '__main__':
    main()
