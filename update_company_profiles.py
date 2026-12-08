# -*- coding: utf-8 -*-
"""批次下載台股上市、上櫃公司公開基本資料；可搭配 Windows 工作排程每週更新。

執行：.\\.venv\\Scripts\\python.exe update_company_profiles.py
更新 company_profiles.json；下載失敗不會覆蓋原始資料。
"""
import argparse
import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

import requests

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'company_profiles.json'
URLS = {
    '上市': 'https://openapi.twse.com.tw/v1/opendata/t187ap03_L',
    '上櫃': 'https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap03_O',
}


def value(row, *names):
    for name in names:
        v = row.get(name)
        if v is not None and str(v).strip() not in ('', '-', '－', 'N/A', 'null'):
            return str(v).strip()
    return ''


def parse_int(s):
    try:
        x = str(s).strip().replace(',', '').replace('，', '').replace(' ', '')
        if not re.fullmatch(r'\d+(?:\.0+)?', x):
            return None
        result = int(float(x))
        return result if result > 0 else None
    except (ValueError, TypeError, OverflowError):
        return None


def safe_url(s):
    s = (s or '').strip()
    if not s:
        return ''
    if not s.lower().startswith(('https://', 'http://')):
        s = 'https://' + s
    u = urlparse(s)
    if u.scheme not in ('http', 'https') or not u.netloc or any(c.isspace() for c in u.netloc):
        return ''
    return s


def normalize(row, market, updated_at):
    code = value(row, '公司代號', 'SecuritiesCompanyCode')
    if not re.fullmatch(r'\d{4}', code):
        return None
    name = value(row, '公司簡稱', 'CompanyAbbreviation', '公司名稱', 'CompanyName')
    if not name:
        return None
    return {
        'code': code,
        'name': name,
        'full_name': value(row, '公司名稱', 'CompanyName') or name,
        'business': value(row, '主要營業項目', '營業項目', '主要業務', 'BusinessItems'),
        'market': market,
        'industry_code': value(row, '產業別', 'SecuritiesIndustryCode'),
        'website': safe_url(value(row, '網址', '公司網址', 'Website')),
        'english_name': value(row, '英文簡稱', 'EnglishAbbreviation'),
        'chairman': value(row, '董事長', 'Chairman'),
        'manager': value(row, '總經理', 'GeneralManager'),
        'address': value(row, '住址', '公司地址', 'Address'),
        'phone': value(row, '總機電話', '電話', 'Telephone'),
        'email': value(row, '電子郵件信箱', 'Email'),
        'tax_id': value(row, '營利事業統一編號', 'BusinessRegistrationNumber'),
        'founded_on': value(row, '成立日期', 'EstablishmentDate'),
        'listed_on': value(row, '上市日期', '上櫃日期', 'ListingDate'),
        'paid_in_capital': parse_int(value(row, '實收資本額', 'PaidInCapital')),
        'issued_shares': parse_int(value(row, '已發行普通股數或TDR原股發行股數', '已發行普通股數', 'IssuedCommonShares')),
        'report_date': value(row, '出表日期'),
        'source': '臺灣證券交易所' if market == '上市' else '證券櫃檯買賣中心',
        'updated_at': updated_at,
    }


def download_one(session, market, url, timestamp):
    resp = session.get(url, headers={'Accept': 'application/json', 'User-Agent': 'Mozilla/5.0 (compatible; StockJournal/1.0)'}, timeout=45)
    resp.raise_for_status()
    records = resp.json()
    if not isinstance(records, list):
        raise ValueError(f'{market} API 回傳格式不是陣列')
    company_map = {}
    for row in records:
        if not isinstance(row, dict):
            continue
        company = normalize(row, market, timestamp)
        if company:
            company_map[company['code']] = company
    # 防止官方服務暫時異常時把現有公司資料覆蓋成不完整版本
    if len(company_map) < 200:
        raise ValueError(f'{market} 僅收到 {len(company_map)} 檔，停止覆蓋')
    return company_map


def main():
    p = argparse.ArgumentParser(description='一次更新官方上市、上櫃公司基本資料')
    p.add_argument('--output', default=str(OUT), help='輸出 JSON 路徑')
    args = p.parse_args()
    timestamp = datetime.now(timezone(timedelta(hours=8))).isoformat(timespec='seconds')
    path = Path(args.output)
    all_companies = {}
    if path.exists():
        try:
            old = json.loads(path.read_text(encoding='utf-8'))
            if isinstance(old.get('companies'), dict):
                all_companies.update(old['companies'])
        except (OSError, ValueError, TypeError):
            raise SystemExit('舊公司資料檔無法解析，為避免覆蓋，停止下載。請先檢查舊檔。')
    completed = 0
    with requests.Session() as session:
        for market, url in URLS.items():
            print(f'正在取得{market}公司基本資料…')
            try:
                data = download_one(session, market, url, timestamp)
            except (requests.RequestException, ValueError, json.JSONDecodeError) as exc:
                print(f'{market}下載失敗：{exc}；其他市場及舊快取資料保留。')
                continue
            print(f'{market}：{len(data)} 檔')
            all_companies.update(data)
            completed += 1
    if completed == 0:
        raise SystemExit('上市、上櫃都未成功，沒有寫入任何檔案。')
    path = Path(args.output)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    with tmp.open('w', encoding='utf-8') as f:
        json.dump({'updated_at': timestamp, 'companies': all_companies}, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)
    print(f'完成！共 {len(all_companies)} 檔；資料儲存：{path}')
    print('提醒：收盤價與市值估算仍依你原本的 stock_prices.db，並非即時行情。')


if __name__ == '__main__':
    main()
