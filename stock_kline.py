# -*- coding: utf-8 -*-
"""台股個股 K 線資料：Yahoo 日 K -> 證交所/櫃買歷史日 K -> 本機快取。

* 只使用真實的 OHLC；不以收盤價或人工數字補 K 棒。
* 所有週 K / 月 K 由實際日 K 彙整，避免第三方 API 的不同日期格式。
* 成功抓取會存到 kline_cache/<code>.json；下次無網路仍可看舊圖。
* 資料快取僅作展示，不會改動 trading.db / 選股快取 stock_prices.db。
"""
import json
import math
import os
import re
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

CACHE_DIR = 'kline_cache'
TW = timezone(timedelta(hours=8))


def _number(v):
    try:
        n = float(str(v).replace(',', '').strip())
        return n if math.isfinite(n) else None
    except (TypeError, ValueError):
        return None


def _valid_candle(time, open_, high, low, close):
    vals = [_number(i) for i in (open_, high, low, close)]
    if any(i is None or i <= 0 for i in vals):
        return None
    op, hi, lo, cl = vals
    if hi < max(op, cl, lo) or lo > min(op, cl, hi):
        return None
    try:
        iso = date.fromisoformat(str(time)[:10]).isoformat()
    except ValueError:
        return None
    return {'time': iso, 'open': round(op, 4), 'high': round(hi, 4),
            'low': round(lo, 4), 'close': round(cl, 4)}


def normalize_candles(items):
    unique = {}
    for entry in items:
        if not isinstance(entry, dict):
            continue
        row = _valid_candle(entry.get('time'), entry.get('open'), entry.get('high'),
                            entry.get('low'), entry.get('close'))
        if row:
            unique[row['time']] = row
    return [unique[k] for k in sorted(unique)][-1000:]


def group_candles(rows, interval):
    """日 K 轉週/月：開=首日開，高=期內最高，低=期內最低，收=末日收。"""
    if interval == '1d':
        return rows[-300:]
    if interval not in ('1wk', '1mo'):
        raise ValueError('不支援的 K 線週期')
    periods = {}
    for row in rows:
        d = date.fromisoformat(row['time'])
        key = f'{d.isocalendar().year}-{d.isocalendar().week:02d}' if interval == '1wk' else d.strftime('%Y-%m')
        if key not in periods:
            periods[key] = dict(row)
        else:
            p = periods[key]
            p['time'] = row['time']
            p['high'] = max(p['high'], row['high'])
            p['low'] = min(p['low'], row['low'])
            p['close'] = row['close']
    return list(periods.values())[-220 if interval == '1wk' else -90:]


def _cache_path(folder, code):
    if not re.fullmatch(r'\d{4}', code):
        raise ValueError('股票代號必須是四位數')
    return Path(folder) / CACHE_DIR / f'{code}.json'


def read_cache(folder, code):
    path = _cache_path(folder, code)
    if not path.is_file():
        return [], ''
    try:
        payload = json.loads(path.read_text(encoding='utf-8'))
        if payload.get('code') != code:
            return [], ''
        data = normalize_candles(payload.get('candles', []))
        return data, str(payload.get('saved_at', ''))
    except (OSError, ValueError, TypeError, AttributeError):
        return [], ''


def save_cache(folder, code, items, source):
    path = _cache_path(folder, code)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        'code': code, 'source': source, 'saved_at': datetime.now(TW).isoformat(timespec='seconds'),
        'candles': normalize_candles(items),
    }
    fd, temporary = tempfile.mkstemp(dir=str(path.parent), suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as out:
            json.dump(payload, out, ensure_ascii=False, separators=(',', ':'))
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _fetch_yahoo(yahoo_symbol):
    import yfinance as yf
    frame = yf.Ticker(yahoo_symbol).history(period='3y', interval='1d', auto_adjust=False,
                                           actions=False, timeout=15)
    if frame is None or frame.empty:
        raise ValueError('Yahoo 未回傳歷史價格')
    # DatetimeIndex 可以是 timezone-aware；逐筆使用日期而非 reset_index 的 Date 欄。
    rows = []
    for dt, row in frame.iterrows():
        time = dt.strftime('%Y-%m-%d') if hasattr(dt, 'strftime') else str(dt)[:10]
        candle = _valid_candle(time, row.get('Open'), row.get('High'), row.get('Low'), row.get('Close'))
        if candle:
            rows.append(candle)
    if len(rows) < 3:
        raise ValueError('Yahoo 有效日 K 少於 3 筆')
    return normalize_candles(rows)


def _month_sequence(count=7):
    now = datetime.now(TW).date()
    y, m = now.year, now.month
    for _ in range(count):
        yield y, m
        m -= 1
        if m == 0:
            y, m = y - 1, 12


def _roc_to_iso(raw):
    parts = str(raw).strip().split('/')
    if len(parts) != 3:
        raise ValueError('民國日期格式錯誤')
    y, m, d = (int(p) for p in parts)
    return date(y + 1911 if y < 1911 else y, m, d).isoformat()


def parse_twse(payload):
    """解析證交所 STOCK_DAY 每月日價陣列（日期為民國年）。"""
    if not isinstance(payload, dict) or payload.get('stat') != 'OK':
        return []
    result = []
    for row in payload.get('data', []):
        if not isinstance(row, (list, tuple)) or len(row) < 7:
            continue
        try:
            t = _roc_to_iso(row[0])
        except (ValueError, TypeError):
            continue
        candle = _valid_candle(t, row[3], row[4], row[5], row[6])
        if candle:
            result.append(candle)
    return normalize_candles(result)


def parse_tpex(payload):
    """解析上櫃交易歷史的新版 tables[0].data，若來源改版會安全回空。"""
    if not isinstance(payload, dict):
        return []
    result = []
    tables = payload.get('tables') or []
    for table in tables:
        data = table.get('data') if isinstance(table, dict) else None
        if not isinstance(data, list):
            continue
        for r in data:
            if not isinstance(r, (list, tuple)) or len(r) < 7:
                continue
            try:
                t = _roc_to_iso(r[0])
            except (TypeError, ValueError):
                continue
            c = _valid_candle(t, r[3], r[4], r[5], r[6])
            if c:
                result.append(c)
        if result:
            break
    return normalize_candles(result)


def _fetch_official(code, market, months=7):
    import requests
    result, errs, consecutive_errors = [], [], 0
    with requests.Session() as s:
        s.headers.update({'User-Agent': 'Mozilla/5.0 (compatible; StockJournal/1.0)',
                          'Accept': 'application/json'})
        for year, month in _month_sequence(months):
            try:
                if market == '上市':
                    url = 'https://www.twse.com.tw/rwd/zh/afterTrading/STOCK_DAY'
                    params = {'response': 'json', 'date': f'{year:04d}{month:02d}01', 'stockNo': code}
                    r = s.get(url, params=params, timeout=8)
                    r.raise_for_status()
                    result.extend(parse_twse(r.json()))
                    consecutive_errors = 0
                elif market == '上櫃':
                    url = 'https://www.tpex.org.tw/www/zh-tw/afterTrading/tradingStock'
                    params = {'code': code, 'date': f'{year-1911}/{month:02d}/01', 'response': 'json'}
                    r = s.get(url, params=params, timeout=8)
                    r.raise_for_status()
                    result.extend(parse_tpex(r.json()))
                    consecutive_errors = 0
            except (requests.RequestException, ValueError, TypeError) as e:
                errs.append(str(e)[:90])
                consecutive_errors += 1
                # 連續無法連上官方網站時避免使用者每次都要等 7 次逾時。
                if consecutive_errors >= 2 and not result:
                    break
    data = normalize_candles(result)
    if len(data) < 3:
        raise ValueError('官方歷史資料目前無法取得或不足' + (f'：{errs[0]}' if errs else ''))
    return data


def obtain_kline(folder, code, market, yahoo_symbol, interval, *, force=False, yahoo_fetch=None, official_fetch=None):
    """回傳 (畫面 K 棒, 來源, 提示, error)。失敗會優先回已快取的真資料。"""
    if interval not in ('1d', '1wk', '1mo'):
        return [], '', '', '不支援的週期'
    code = str(code)
    cached, saved_at = read_cache(folder, code)
    # 瀏覽器切換日/週/月不應每次都向 Yahoo 發請求。
    fresh = saved_at.startswith(datetime.now(TW).date().isoformat())
    if cached and fresh and not force:
        return group_candles(cached, interval), '本機 K 線快取', f'歷史資料已快取（{saved_at[:16]}）', ''
    errors = []
    try:
        data = (yahoo_fetch or _fetch_yahoo)(yahoo_symbol)
        data = normalize_candles(data)
        if len(data) < 3:
            raise ValueError('可用歷史價格太少')
        # 舊檔可能長於本次回傳，合併避免更新時減少歷史範圍。
        merged = normalize_candles(cached + data)
        save_cache(folder, code, merged, 'Yahoo Finance')
        return group_candles(merged, interval), 'Yahoo Finance', '已儲存日 K 快取', ''
    except Exception as e:
        errors.append('Yahoo：' + str(e)[:100])
    try:
        data = (official_fetch or _fetch_official)(code, market)
        data = normalize_candles(data)
        if len(data) < 3:
            raise ValueError('有效歷史價格太少')
        merged = normalize_candles(cached + data)
        save_cache(folder, code, merged, '官方歷史股價')
        return group_candles(merged, interval), '官方歷史股價', '已儲存日 K 快取', ''
    except Exception as e:
        errors.append('官方：' + str(e)[:100])
    if cached:
        return group_candles(cached, interval), '離線歷史快取', '目前無法連線，顯示上次成功儲存的資料', ''
    return [], '', '', '無法取得歷史 K 線。請檢查網路，或稍後按「重新載入」。' + '；'.join(errors)[:160]
