# -*- coding: utf-8 -*-
"""股票投資日誌：以官方開放資料更新估值、月營收，個股 EPS 用 FinMind。

不會在開啟個股頁時自動連線。唯有使用者在網站按下更新按鈕，或
自行執行本檔的 CLI，才會連網；成功後原子寫入本機 JSON 快取。

PowerShell:
    .\\.venv\\Scripts\\python.exe refresh_financial_data.py --market
    .\\.venv\\Scripts\\python.exe refresh_financial_data.py --earnings 1101
    .\\.venv\\Scripts\\python.exe refresh_financial_data.py --all 1101
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests
from market_clock import market_cutoff

ROOT = Path(__file__).resolve().parent
TW = timezone(timedelta(hours=8))
VALUATION_FEEDS = {
    '上市': 'https://openapi.twse.com.tw/v1/exchangeReport/BWIBBU_ALL',
    '上櫃': 'https://www.tpex.org.tw/openapi/v1/tpex_mainboard_peratio_analysis',
}
REVENUE_FEEDS = {
    '上市': 'https://openapi.twse.com.tw/v1/opendata/t187ap05_L',
    '上櫃': 'https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap05_O',
}
FINMIND_API = 'https://api.finmindtrade.com/api/v4/data'
# 使用者電腦可連外時才下載；本機資料只會在更新成功時替換。
HEADERS = {'Accept': 'application/json', 'User-Agent': 'Mozilla/5.0 (StockJournal education project)'}


def _number(v):
    if v is None or isinstance(v, bool):
        return None
    text = str(v).strip().replace(',', '').replace('，', '').replace('%', '')
    if text in ('', '-', '--', '－', 'N/A', 'null', 'None', '不適用', '無資料'):
        return None
    try:
        number = float(text)
        return number if math.isfinite(number) else None
    except (ValueError, TypeError):
        return None


def _field(row, *keys):
    for key in keys:
        v = row.get(key)
        if v is not None and str(v).strip():
            return str(v).strip()
    return ''


def _roc_date(text):
    raw = str(text or '').strip()
    if re.fullmatch(r'\d{7}', raw):
        try:
            return datetime.strptime(str(int(raw[:3]) + 1911) + raw[3:], '%Y%m%d').strftime('%Y-%m-%d')
        except ValueError:
            return ''
    if re.fullmatch(r'\d{8}', raw):
        try:
            return datetime.strptime(raw, '%Y%m%d').strftime('%Y-%m-%d')
        except ValueError:
            return ''
    if re.fullmatch(r'\d{4}-\d{2}-\d{2}', raw):
        return raw
    return ''


def _month(text):
    raw = re.sub(r'[^0-9]', '', str(text or ''))
    if len(raw) == 5:  # 民國 11510 -> 2026-10
        year, month = int(raw[:3]) + 1911, int(raw[3:])
    elif len(raw) == 6:  # 西元 202610
        year, month = int(raw[:4]), int(raw[4:])
    else:
        return ''
    if 2000 <= year <= 2100 and 1 <= month <= 12:
        return f'{year:04d}-{month:02d}'
    return ''


def _read(path):
    if not path.exists():
        return {'stocks': {}}
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(data, dict) or not isinstance(data.get('stocks'), dict):
            raise ValueError('資料結構不是 stocks 物件')
        return data
    except (OSError, UnicodeError, ValueError) as exc:
        raise ValueError(f'{path.name} 原檔無法讀取，為保護舊資料停止更新：{exc}') from exc


def _save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.tmp')
    try:
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
        os.replace(temp, path)
    finally:
        if temp.exists():
            temp.unlink()


def _get_list(session, url, timeout=22):
    res = session.get(url, headers=HEADERS, timeout=timeout)
    res.raise_for_status()
    obj = res.json()
    if not isinstance(obj, list):
        raise ValueError('官方 API 回傳的不是資料清單')
    return obj


# 交易所日收盤與成交量：一批更新全部上市股，避免 Yahoo 逐檔抓取失敗。
OFFICIAL_CLOSE_FEED = 'https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL'

def parse_daily_quote(row):
    """TWSE STOCK_DAY_ALL，TradeVolume 原始單位是「股」，只接受完整交易日。"""
    code = _field(row, 'Code')
    if not re.fullmatch(r'\d{4}', code):
        return None
    date_text = _roc_date(_field(row, 'Date'))
    close = _number(_field(row, 'ClosingPrice'))
    volume = _number(_field(row, 'TradeVolume'))
    if not date_text or close is None or close <= 0 or volume is None or volume <= 0:
        return None
    return code, {'trade_date': date_text, 'close': close, 'volume': volume}


def refresh_official_prices(folder=ROOT, session=None):
    """相容舊入口：實際更新統一轉到上市櫃前一交易日下載器。

    傳入測試 session 時保留原本官方欄位解析路徑，供離線回歸測試。
    """
    if session is None:
        from price_update_tools import refresh_prices
        return refresh_prices(folder)
    folder = Path(folder)
    path = folder / 'stock_prices.db'
    if not path.exists():
        return {'count': 0, 'success': [], 'errors': ['找不到 stock_prices.db，保留舊資料']}
    own = session is None
    sess = session or requests.Session()
    try:
        try:
            rows = _get_list(sess, OFFICIAL_CLOSE_FEED, timeout=28)
            parsed = dict(filter(None, (parse_daily_quote(r) for r in rows if isinstance(r, dict))))
            cutoff = market_cutoff().isoformat()
            parsed = {k:v for k,v in parsed.items() if v['trade_date'] <= cutoff}
            if len(parsed) < 100:
                raise ValueError(f'上市有效行情只有 {len(parsed)} 檔，拒絕更新')
            updated = 0
            with sqlite3.connect(path, timeout=30) as db:
                for code, quote in parsed.items():
                    old = db.execute('SELECT trade_date FROM stock_daily_cache WHERE symbol=?', (code,)).fetchone()
                    if old and str(old[0] or '') > quote['trade_date']:
                        continue
                    # 不更動均量/配息資料；僅更新交易所確實有值的收盤與成交量。
                    if old:
                        db.execute('UPDATE stock_daily_cache SET trade_date=?, close=?, volume=?, price_updated_at=? WHERE symbol=?',
                                   (quote['trade_date'], quote['close'], quote['volume'],
                                    datetime.now(TW).isoformat(timespec='seconds'), code))
                        updated += 1
                db.commit()
            return {'count': updated, 'success': [f'上市官方收盤及成交量 {updated} 檔（TWSE）'], 'errors': []}
        except (requests.RequestException, ValueError, sqlite3.Error) as exc:
            return {'count': 0, 'success': [], 'errors': [f'官方收盤價更新失敗：{str(exc)[:160]}']}
    finally:
        if own:
            sess.close()


def parse_valuation(row, market):
    code = _field(row, 'Code', 'SecuritiesCompanyCode', '股票代號', '證券代號', '代號', '證券代碼')
    if not re.fullmatch(r'\d{4}', code):
        return None
    pe = _number(_field(row, 'PEratio', '本益比', 'PriceEarningRatio', '本益比(倍)'))
    pb = _number(_field(row, 'PBratio', '股價淨值比', 'PriceBookRatio'))
    yld = _number(_field(row, 'DividendYield', 'YieldRatio', '殖利率', '殖利率(%)', '殖利率(％)', '殖利率%', 'Yield'))
    date_str = _roc_date(_field(row, 'Date', '資料日期', '日期', 'DataDate'))
    # 0% 殖利率保留 0；本益比與淨值比在來源中非正數則不顯示。
    result = {
        'date': date_str,
        'per': pe if pe is not None and pe > 0 else None,
        'yield_percent': yld if yld is not None and yld >= 0 else None,
        'pbr': pb if pb is not None and pb > 0 else None,
        'source': 'TWSE' if market == '上市' else 'TPEx',
    }
    return code, result


def refresh_valuations(folder=ROOT, session=None):
    """官方上市/上櫃兩批更新；單一來源失敗，保留舊來源資料。"""
    folder = Path(folder)
    filename = folder / 'company_valuations.json'
    previous = _read(filename)
    stocks = dict(previous['stocks'])
    errors, success, updated = [], [], 0
    own = session is None
    sess = session or requests.Session()
    try:
        for market, url in VALUATION_FEEDS.items():
            try:
                rows = _get_list(sess, url)
                parsed = dict(filter(None, (parse_valuation(row, market) for row in rows if isinstance(row, dict))))
                if len(parsed) < 100:
                    raise ValueError(f'只有 {len(parsed)} 筆有效資料，拒絕覆蓋舊檔')
                for symbol, fresh in parsed.items():
                    prior = stocks.get(symbol) or {}
                    # 不拿較舊的官方回應覆蓋本機較新數值。
                    if prior.get('date') and fresh.get('date') and str(prior['date']) > str(fresh['date']):
                        continue
                    if not (fresh['per'] is not None or fresh['pbr'] is not None or fresh['yield_percent'] is not None):
                        continue
                    stocks[symbol] = fresh
                success.append(f'{market} 讀取 {len(parsed)} 檔（含無數值項目）')
                updated += len(parsed)
            except (requests.RequestException, ValueError) as exc:
                errors.append(f'{market}估值更新失敗：{str(exc)[:160]}')
    finally:
        if own:
            sess.close()
    if success:
        _save(filename, {'updated_at': datetime.now(TW).isoformat(timespec='seconds'), 'stocks': stocks})
    return {'count': updated, 'success': success, 'errors': errors}


def parse_revenue(row, market):
    code = _field(row, '公司代號', 'SecuritiesCompanyCode', 'Code', '代號', '股票代號')
    if not re.fullmatch(r'\d{4}', code):
        return None
    period = _month(_field(row, '資料年月', '年月', 'YearMonth', 'DataMonth', 'Month'))
    if not period:
        return None
    # TWSE/TPEx MOPS 公開資料原始單位為「千元」，轉為本系統統一的「元」。
    amount = _number(_field(row, '營業收入-當月營收', '當月營收', '當月營業收入', '營業收入_當月營收', 'MonthlyRevenue'))
    yoy_percent = _number(_field(row,
        '營業收入-去年同月增減(%)', '營業收入-去年同月增減(％)',
        '去年同月增減(%)', '去年同月增減百分比', '營業收入-去年同月增減百分比', 'YoY'))
    if amount is None or amount < 0:
        return None
    return code, {'month': period, 'revenue': amount * 1000, 'yoy': yoy_percent / 100 if yoy_percent is not None else None}


def _merge_months(previous, new_months):
    saved = {r['month']: dict(r) for r in previous if isinstance(r, dict) and re.fullmatch(r'\d{4}-\d{2}', str(r.get('month') or ''))}
    for row in new_months:
        if row.get('revenue') is not None:
            saved[row['month']] = row
    return [saved[k] for k in sorted(saved)[-24:]]


def refresh_official_revenues(folder=ROOT, session=None):
    """一次獲取所有已申報公司「最新月」營收，保留過往月份。"""
    folder = Path(folder)
    filename = folder / 'company_financials.json'
    previous = _read(filename)
    stocks = dict(previous['stocks'])
    errors, success, updated = [], [], 0
    own = session is None
    sess = session or requests.Session()
    try:
        for market, url in REVENUE_FEEDS.items():
            try:
                rows = _get_list(sess, url)
                parsed = dict(filter(None, (parse_revenue(row, market) for row in rows if isinstance(row, dict))))
                if len(parsed) < 50:
                    raise ValueError(f'只辨識到 {len(parsed)} 筆完整營收資料，保留舊檔')
                for code, revenue in parsed.items():
                    item = dict(stocks.get(code) or {})
                    item['revenue'] = _merge_months(item.get('revenue') or [], [revenue])
                    item['revenue_source'] = 'TWSE MOPS' if market == '上市' else 'TPEx MOPS'
                    item['revenue_updated_at'] = datetime.now(TW).isoformat(timespec='seconds')
                    stocks[code] = item
                success.append(f'{market}月營收 {len(parsed)} 檔')
                updated += len(parsed)
            except (requests.RequestException, ValueError) as exc:
                errors.append(f'{market}月營收更新失敗：{str(exc)[:160]}')
    finally:
        if own:
            sess.close()
    if success:
        _save(filename, {'updated_at': datetime.now(TW).isoformat(timespec='seconds'), 'stocks': stocks})
    return {'count': updated, 'success': success, 'errors': errors}


def refresh_finmind_one(code, folder=ROOT, session=None):
    """僅更新指定股票的單季 EPS；按需更新，避免全市場額度與延遲。"""
    if not re.fullmatch(r'\d{4}', str(code)):
        raise ValueError('股票代號需為四位數')
    # 原有 updater 具備季財報轉換與 FinMind 回應驗證邏輯。
    from update_company_financials import fetch, parse_financial
    folder = Path(folder)
    filename = folder / 'company_financials.json'
    previous = _read(filename)
    stocks = dict(previous['stocks'])
    errors, success = [], []
    token = os.getenv('FINMIND_TOKEN', '').strip()
    start = (date.today() - timedelta(days=900)).isoformat()
    own = session is None
    sess = session or requests.Session()
    try:
        try:
            rows = fetch(sess, 'TaiwanStockFinancialStatements', str(code), start, token)
            parsed = parse_financial(rows)
            if parsed and parsed.get('eps') is not None:
                item = dict(stocks.get(code) or {})
                item['latest_quarter'] = parsed
                item['quarter_source'] = 'FinMind TaiwanStockFinancialStatements'
                item['quarter_updated_at'] = datetime.now(TW).isoformat(timespec='seconds')
                stocks[code] = item
                _save(filename, {'updated_at': datetime.now(TW).isoformat(timespec='seconds'), 'stocks': stocks})
                success.append(f'{code} 單季 EPS（{parsed.get("period") or "未知"}）')
            else:
                errors.append(f'{code} FinMind 沒有回傳可用的 EPS，原有資料已保留')
        except (requests.RequestException, ValueError, RuntimeError) as exc:
            errors.append(f'{code} EPS 更新失敗：{str(exc)[:160]}')
    finally:
        if own:
            sess.close()
    return {'count': len(success), 'success': success, 'errors': errors}


def refresh_earnings(code, folder=ROOT):
    """官方全市場最新月營收 + 指定股票最新單季 EPS。"""
    result = refresh_official_revenues(folder)
    eps = refresh_finmind_one(code, folder)
    return {'count': result['count'] + eps['count'],
            'success': result['success'] + eps['success'], 'errors': result['errors'] + eps['errors']}


def main():
    parser = argparse.ArgumentParser(description='更新公司估值、月營收與單季 EPS 並保存為本機快取')
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--market', action='store_true', help='全市場 PE / PBR / 殖利率')
    group.add_argument('--earnings', metavar='CODE', help='全市場月營收 + 指定股票 EPS，例如 1101')
    group.add_argument('--all', metavar='CODE', help='全市場估值 + 月營收 + 指定股票 EPS')
    args = parser.parse_args()
    try:
        if args.market:
            outcome = refresh_valuations()
        elif args.earnings:
            outcome = refresh_earnings(args.earnings)
        else:
            outcome = refresh_valuations()
            another = refresh_earnings(args.all)
            for key in ('success', 'errors'):
                outcome[key].extend(another[key])
            outcome['count'] += another['count']
        for line in outcome['success']:
            print('成功：', line)
        for line in outcome['errors']:
            print('注意：', line)
        print(f'完成，共更新 {outcome["count"]} 筆（成功來源數：{len(outcome["success"])}）')
        if not outcome['success']:
            raise SystemExit('這次未取得任何新資料。舊檔未被覆蓋。請檢查網路、來源及 API 額度。')
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc





def parse_official_eps(row):
    """TWSE 各產業 EPS 彙總逐公司行，切勿當成「最近單一季 EPS」。"""
    code = _field(row, '公司代號', 'Code')
    if not re.fullmatch(r'\d{4}', code):
        return None
    eps = _number(_field(row, '基本每股盈餘(元)', '基本每股盈餘（元）', '基本每股盈餘'))
    year = _field(row, '年度')
    quarter = _field(row, '季別')
    if eps is None or not year.isdigit() or quarter not in ('1', '2', '3', '4'):
        return None
    year_int = int(year) + 1911 if int(year) < 200 else int(year)
    report_date = _roc_date(_field(row, '出表日期'))
    return code, {'reported_eps': eps,
                  'reported_eps_period': f'{year_int}-Q{quarter}',
                  'reported_eps_date': report_date,
                  'reported_eps_source': 'TWSE t187ap14_L'}


def refresh_official_eps(folder=ROOT, session=None):
    """更新上市公司已公開 EPS（公報所示期間）；不依賴 Yahoo 或 FinMind token。"""
    folder = Path(folder)
    filename = folder / 'company_financials.json'
    previous = _read(filename)
    stocks = dict(previous['stocks'])
    own = session is None
    sess = session or requests.Session()
    try:
        try:
            rows = _get_list(sess, 'https://openapi.twse.com.tw/v1/opendata/t187ap14_L')
            data = dict(filter(None, (parse_official_eps(r) for r in rows if isinstance(r, dict))))
            if len(data) < 100:
                raise ValueError(f'官方 EPS 只有 {len(data)} 檔，保留既有資料')
            for code, record in data.items():
                old = dict(stocks.get(code) or {})
                old_period = str(old.get('reported_eps_period') or '')
                if record['reported_eps_period'] >= old_period:
                    old.update(record)
                stocks[code] = old
            _save(filename, {'updated_at': datetime.now(TW).isoformat(timespec='seconds'), 'stocks': stocks})
            return {'count': len(data), 'success': [f'上市公司 EPS {len(data)} 檔'], 'errors': []}
        except (requests.RequestException, ValueError) as exc:
            return {'count': 0, 'success': [], 'errors': [f'官方 EPS 更新失敗：{str(exc)[:160]}']}
    finally:
        if own:
            sess.close()


def refresh_yahoo_metrics(code, yahoo_symbol, folder=ROOT, ticker_factory=None):
    """按鈕觸發的 Yahoo 指標更新，成功才寫入；只記錄已確認存在的值。"""
    code = str(code).strip()
    if not re.fullmatch(r'\d{4}', code):
        raise ValueError('股票代號需為四位數')
    if not re.fullmatch(r'\d{4}\.(?:TW|TWO)', str(yahoo_symbol).upper()):
        raise ValueError('Yahoo 股票代號格式不正確')
    folder = Path(folder)
    path = folder / 'company_market_metrics.json'
    original = _read(path)
    stocks = dict(original['stocks'])
    try:
        if ticker_factory is None:
            import yfinance as yf
            ticker_factory = yf.Ticker
        info = ticker_factory(yahoo_symbol).info or {}
        if not isinstance(info, dict):
            raise ValueError('Yahoo 股票資料格式不正確')
    except Exception as exc:
        return {'count': 0, 'success': [], 'errors': [f'Yahoo 指標取得失敗：{str(exc)[:160]}']}

    fields = ('trailingPE', 'forwardPE', 'trailingEps', 'marketCap', 'priceToBook')
    saved = dict(stocks.get(code) or {})
    updated = 0
    for field in fields:
        value = _number(info.get(field))
        if value is not None and (field == 'trailingEps' or value > 0):
            saved[field] = value
            updated += 1
    if not updated:
        return {'count': 0, 'success': [], 'errors': [f'{code} Yahoo 尚未提供可用的基本指標；舊資料保留']}
    saved['updated_at'] = datetime.now(TW).isoformat(timespec='seconds')
    stocks[code] = saved
    _save(path, {'updated_at': datetime.now(TW).isoformat(timespec='seconds'), 'stocks': stocks})
    return {'count': updated, 'success': [f'{code} Yahoo 指標 {updated} 個'], 'errors': []}


def refresh_historical_revenues(code, folder=ROOT, session=None):
    """取得指定股票近約 24 個月真實月營收供雙年度圖使用。"""
    code = str(code).strip()
    if not re.fullmatch(r'\d{4}', code):
        raise ValueError('股票代號需為四位數')
    from update_company_financials import fetch, parse_revenue
    folder = Path(folder)
    path = folder / 'company_financials.json'
    original = _read(path)
    stocks = dict(original['stocks'])
    own = session is None
    sess = session or requests.Session()
    try:
        try:
            start = (date.today() - timedelta(days=910)).isoformat()
            token = os.getenv('FINMIND_TOKEN', '').strip()
            rows = fetch(sess, 'TaiwanStockMonthRevenue', code, start, token)
            parsed = parse_revenue(rows)
        except (requests.RequestException, ValueError, RuntimeError) as exc:
            return {'count': 0, 'success': [], 'errors': [f'{code} 歷史月營收下載失敗：{str(exc)[:160]}']}
    finally:
        if own:
            sess.close()
    if not parsed:
        return {'count': 0, 'success': [], 'errors': [f'{code} 找不到可用的歷史月營收，原資料保留']}
    item = dict(stocks.get(code) or {})
    item['revenue'] = _merge_months(item.get('revenue') or [], parsed)
    item['revenue_source'] = 'FinMind TaiwanStockMonthRevenue'
    item['revenue_updated_at'] = datetime.now(TW).isoformat(timespec='seconds')
    stocks[code] = item
    _save(path, {'updated_at': datetime.now(TW).isoformat(timespec='seconds'), 'stocks': stocks})
    return {'count': len(parsed), 'success': [f'{code} 已取得 {len(parsed)} 個月份的營收'], 'errors': []}

if __name__ == '__main__':
    main()
