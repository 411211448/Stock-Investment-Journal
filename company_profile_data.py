# -*- coding: utf-8 -*-
"""股票投資日誌：公司基本資料增強模組。

只讀取本機 JSON 與既有選股股價快取，不在使用者開啟個股頁時發送 API 請求。
缺少的資料保持「尚無資料」，不推測產業概念股、發言人或主要業務。
"""
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote as urlquote
from datetime import datetime
import json
import math
import re


@lru_cache(maxsize=12)
def _load_json_cached(filename, timestamp):
    try:
        with open(filename, 'r', encoding='utf-8') as handle:
            return json.load(handle)
    except (OSError, ValueError, UnicodeError):
        return {}


def _load_json(folder, filename):
    path = Path(folder) / filename
    if not path.is_file():
        return {}
    try:
        return _load_json_cached(str(path), path.stat().st_mtime_ns)
    except OSError:
        return {}


def _number(value):
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except (TypeError, ValueError):
        return None


def _show(value, placeholder='尚無資料'):
    return str(value).strip() if value is not None and str(value).strip() else placeholder


def _date(value):
    value = str(value or '').strip()
    if re.fullmatch(r'\d{8}', value):
        try:
            return datetime.strptime(value, '%Y%m%d').strftime('%Y/%m/%d')
        except ValueError:
            return '尚無資料'
    if re.fullmatch(r'\d{7}', value):
        try:
            year = int(value[:3]) + 1911
            return datetime.strptime(f'{year}{value[3:]}', '%Y%m%d').strftime('%Y/%m/%d')
        except ValueError:
            return '尚無資料'
    return value[:10].replace('-', '/') if value else '尚無資料'


def _decimal(value, suffix='', decimals=2, multiply=1):
    v = _number(value)
    if v is None:
        return '尚無資料'
    return f'{v * multiply:,.{decimals}f}{suffix}'


def _fund(value, unit='億元'):
    v = _number(value)
    if v is None or v <= 0:
        return '尚無資料'
    return f'{v / 1e8:,.2f} {unit}'


def _safe_website(value):
    value = str(value or '').strip()
    if re.fullmatch(r'https?://[^\s<>]+', value, re.IGNORECASE):
        return value
    return None


def _safe_mail(value):
    value = str(value or '').strip()
    if re.fullmatch(r'[^\s@<>]+@[^\s@<>]+\.[A-Za-z]{2,}', value):
        return 'mailto:' + value
    return None


def _safe_tel(value):
    value = str(value or '').strip()
    digits = re.sub(r'[^\d+]', '', value)
    return ('tel:' + digits) if len(re.sub(r'\D', '', digits)) >= 7 else None


def _field(label, value, href=None, hint=None):
    return {'label': label, 'value': _show(value), 'href': href, 'hint': hint}


def make_company_profile(folder, code, stock, quote, industry_names):
    """提供 Jinja `company_extra`；stock 為 app.py STOCK_BY_CODE 的股票資訊。"""
    code = str(code)
    profiles = _load_json(folder, 'company_profiles.json')
    p = profiles.get('companies', {}).get(code, {})
    if not isinstance(p, dict):
        p = {}
    financials = _load_json(folder, 'company_financials.json')
    f = financials.get('stocks', {}).get(code, {})
    if not isinstance(f, dict):
        f = {}
    valuations = _load_json(folder, 'company_valuations.json')
    v = valuations.get('stocks', {}).get(code, {})
    if not isinstance(v, dict):
        v = {}
    q = quote or {}

    industry_code = str(p.get('industry_code') or stock.get('產業代碼') or '').zfill(2)
    industry_name = industry_names.get(industry_code, stock.get('產業名稱') or '其他分類')
    name = p.get('name') or stock.get('股票名稱') or code
    website = _safe_website(p.get('website'))
    phone = _safe_tel(p.get('phone'))
    email = _safe_mail(p.get('email'))
    address = str(p.get('address') or '').strip()
    map_url = 'https://www.google.com/maps/search/?api=1&query=' + urlquote(address) if address else None
    shares = _number(p.get('issued_shares'))
    price = _number(q.get('close'))
    date = _show(q.get('trade_date'))
    market_cap = _fund(shares * price) if shares and shares > 0 and price and price > 0 else '尚無資料'
    business = _show(p.get('business'))

    company_fields = [
        _field('公司全名', p.get('full_name') or stock.get('公司全名')),
        _field('公司網址', website or '尚無資料', website),
        _field('英文簡稱', p.get('english_name')),
        _field('實收資本額', _fund(p.get('paid_in_capital'))),
        _field('市值（估算）', market_cap,
               hint=f'以 {date} 本機收盤價 × 公開已發行股數計算，並非即時市值。' if market_cap != '尚無資料' else None),
        _field('已發行普通股數', _fund(shares, '億股')),
        _field('成立日期', _date(p.get('founded_on'))),
        _field('上市／上櫃日期', _date(p.get('listed_on'))),
        _field('主要業務', business,
               hint='原始公司基本資料未提供這個欄位內容；不以產業名稱代替。' if business == '尚無資料' else None),
    ]
    contact_fields = [
        _field('總機電話', p.get('phone'), phone),
        _field('公司地址', address, map_url),
        _field('電子郵件', p.get('email'), email),
        _field('董事長', p.get('chairman')),
        _field('總經理', p.get('manager')),
        _field('統一編號', p.get('tax_id')),
    ]
    industry_fields = [
        _field('股票代號', code),
        _field('股票簡稱', name),
        _field('股票市場', p.get('market') or stock.get('市場')),
        _field('產業分類', industry_name),
        _field('產業代碼', industry_code if industry_code != '00' else None),
    ]

    latest_fin = f.get('latest_quarter', {}) if isinstance(f.get('latest_quarter'), dict) else {}
    revenue = f.get('revenue', []) if isinstance(f.get('revenue'), list) else []
    months = [m for m in revenue if isinstance(m, dict) and m.get('month')]
    last_rev = max(months, key=lambda m: str(m.get('month'))) if months else {}
    volume = _number(q.get('volume'))
    avg_volume = _number(q.get('avg_volume_20'))
    yield_value = _number(v.get('yield_percent'))
    financial_fields = [
        _field('最近快取收盤價', _decimal(price, ' 元'), hint='本機資料，不是盤中即時報價。'),
        _field('收盤日期', _date(q.get('trade_date'))),
        _field('當日成交量', f'{int(volume):,} 股' if volume is not None else '尚無資料'),
        _field('前20日平均成交量', f'{int(avg_volume):,} 股' if avg_volume is not None else '尚無資料'),
        _field('近3年現金股利發放筆數', str(q.get('dividend_count_3y')) if q.get('dividend_count_3y') is not None else None,
               hint='來自歷史股利事件筆數，不等同於配息年數。'),
        _field('本益比（PE）', _decimal(v.get('per'), ' 倍'), hint=('官方估值日期：' + _date(v.get('date')) + '，來源：' + str(v.get('source', '公開資料'))) if v.get('date') else '可按下方更新官方市場指標。'),
        _field('股價淨值比（PBR）', _decimal(v.get('pbr'), ' 倍'), hint=('官方估值日期：' + _date(v.get('date'))) if v.get('date') else '可按下方更新官方市場指標。'),
        _field('現金殖利率', _decimal(yield_value, '%'), hint=('官方估值日期：' + _date(v.get('date'))) if v.get('date') else '可按下方更新官方市場指標。'),
        _field('財報 EPS（資料原值）', _decimal(latest_fin.get('eps'), ' 元'),
               hint=f'FinMind 單季資料，期間：{_show(latest_fin.get("period"))}（資料以來源公告為準）。' if latest_fin.get('eps') is not None else '可按下方更新月營收與 EPS。'),
        _field('最新月營收', _fund(last_rev.get('revenue')),
               hint=f'資料月份：{_show(last_rev.get("month"))}；來源：{f.get("revenue_source") or f.get("source") or "已下載檔案"}' if last_rev else '可按下方更新月營收與 EPS。'),
        _field('月營收年增率', _decimal(last_rev.get('yoy'), '%', multiply=100),
               hint=f'資料月份：{_show(last_rev.get("month"))}' if last_rev else '可按下方更新月營收與 EPS。'),
    ]
    if market_cap != '尚無資料' and price:
        market_cap_note = f'市值採 {date} 快取收盤價計算，僅供參考。'
    else:
        market_cap_note = None

    return {
        'code': code,
        'name': name,
        'industry_name': industry_name,
        'market': _show(p.get('market') or stock.get('市場')),
        'quote_close': _decimal(price, ' 元'),
        'quote_date': _date(q.get('trade_date')),
        'profile_updated': str(p.get('updated_at') or profiles.get('updated_at') or '')[:10],
        'valuation_date': _show(v.get('date')),
        'financial_period': _show(latest_fin.get('period')),
        'financial_updated': _show(financials.get('updated_at')),
        'valuation_updated': _show(valuations.get('updated_at')),
        'company_fields': company_fields,
        'contact_fields': contact_fields,
        'industry_fields': industry_fields,
        'financial_fields': financial_fields,
        'market_cap_note': market_cap_note,
        'has_profile': bool(p),
        'has_valuation': bool(v),
        'has_financials': bool(f),
    }
