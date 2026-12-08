# -*- coding: utf-8 -*-
"""個股詳情：六大指標與月營收比較圖的純本機資料整合。

注意：歷史版 dashboard 的營收柱狀圖用的是固定示範數值。本模組只使用
可追溯的 company_valuations.json、company_financials.json、
company_market_metrics.json、company_profiles.json 及 stock_prices.db。
任何缺值以 None 表示，絕不以 0 或隨機數補空白。
"""
from datetime import date, datetime
from company_profile_data import _load_json, _number


def _format_number(value, digits=2, suffix=''):
    number = _number(value)
    return f'{number:,.{digits}f}{suffix}' if number is not None else '尚無資料'


def _metric(label, value, note):
    return {'label': label, 'value': value, 'note': note}


def _valid_positive(value):
    n = _number(value)
    return n if n is not None and n > 0 else None


def make_finance_dashboard(folder, code, quote=None):
    """回傳 six_metrics、summary、chart；所有股價/財務資料皆來自快取。"""
    code = str(code)
    profiles = _load_json(folder, 'company_profiles.json').get('companies', {})
    financials = _load_json(folder, 'company_financials.json').get('stocks', {})
    valuations = _load_json(folder, 'company_valuations.json').get('stocks', {})
    yahoo_data = _load_json(folder, 'company_market_metrics.json').get('stocks', {})
    p = (profiles.get(code) or {}) if isinstance(profiles, dict) else {}
    f = (financials.get(code) or {}) if isinstance(financials, dict) else {}
    v = (valuations.get(code) or {}) if isinstance(valuations, dict) else {}
    y = (yahoo_data.get(code) or {}) if isinstance(yahoo_data, dict) else {}
    q = quote or {}

    yf_date = str(y.get('updated_at') or '')[:10] or '未知'
    official_date = str(v.get('date') or '')[:10] or '未知'
    latest_quarter = f.get('latest_quarter', {}) if isinstance(f.get('latest_quarter'), dict) else {}

    pe = _valid_positive(v.get('per')) or _valid_positive(y.get('trailingPE'))
    pe_note = f'官方公布日：{official_date}' if _valid_positive(v.get('per')) else f'Yahoo 快取：{yf_date}' if pe else '需先更新官方估值或 Yahoo 資料'

    trailing_eps = _number(y.get('trailingEps'))
    quarter_eps = _number(latest_quarter.get('eps'))
    official_eps = _number(f.get('reported_eps'))
    if trailing_eps is not None:
        eps_display = _format_number(trailing_eps, suffix=' 元')
        eps_note = f'近12個月 EPS（Yahoo 快取：{yf_date}）'
    elif official_eps is not None:
        eps_display = _format_number(official_eps, suffix=' 元')
        period = str(f.get('reported_eps_period') or '未註明期間')
        qtext = period.split('-Q')[-1] if '-Q' in period else ''
        period_type = {'1':'第一季累計', '2':'上半年累計', '3':'前三季累計', '4':'全年累計'}.get(qtext, '公告期間')
        eps_note = f'官方公告 EPS（{period}，{period_type}，資料日 {str(f.get("reported_eps_date") or "未知")}）；非近12個月 EPS' 
    elif quarter_eps is not None:
        eps_display = _format_number(quarter_eps, suffix=' 元')
        eps_note = f'最近一季 EPS（{str(latest_quarter.get("period") or "未註明期間")}）；非全年 EPS'
    else:
        eps_display = '尚無資料'
        eps_note = '需更新財報或 Yahoo 指標'

    yahoo_market_cap = _valid_positive(y.get('marketCap'))
    shares = _valid_positive(p.get('issued_shares'))
    close = _valid_positive(q.get('close'))
    if yahoo_market_cap:
        market_cap = yahoo_market_cap
        cap_note = f'Yahoo 快取市值（{yf_date}）；非即時'
    elif shares and close:
        market_cap = shares * close
        cap_note = f'本機估算：已發行普通股數 × {q.get("trade_date") or "未知日期"} 收盤價；非即時'
    else:
        market_cap = None
        cap_note = '需市值資料或股數與收盤價'

    yld = _number(v.get('yield_percent'))
    # 官方零殖利率是有效數值，不能將 0.0 當成缺值。
    if yld is not None and yld < 0:
        yld = None
    pb = _valid_positive(v.get('pbr')) or _valid_positive(y.get('priceToBook'))

    metrics = [
        _metric('本益比 (P/E)', _format_number(pe, suffix=' 倍'), pe_note),
        _metric('每股盈餘 (EPS)', eps_display, eps_note),
        _metric('市值 (Market Cap)', _format_number(market_cap / 1e8, suffix=' 億元') if market_cap else '尚無資料', cap_note),
        _metric('殖利率 (Dividend Yield)', _format_number(yld, suffix='%'), f'官方公布日：{official_date}；非保證配息' if yld is not None else '請更新官方估值資料'),
        _metric('股價淨值比 (P/B)', _format_number(pb, suffix=' 倍'), f'官方公布日：{official_date}' if _valid_positive(v.get('pbr')) else f'Yahoo 快取：{yf_date}' if pb else '請更新估值資料'),
    ]

    months = {}
    for item in f.get('revenue', []) if isinstance(f.get('revenue'), list) else []:
        if not isinstance(item, dict):
            continue
        m = str(item.get('month', ''))
        if len(m) != 7 or m[4] != '-' or not m[:4].isdigit() or not m[5:].isdigit():
            continue
        month_i = int(m[5:])
        rev = _number(item.get('revenue'))
        if 1 <= month_i <= 12 and rev is not None and rev >= 0:
            months[m] = {'revenue': rev, 'yoy': _number(item.get('yoy'))}

    latest_month = max(months) if months else None
    current_year = int(latest_month[:4]) if latest_month else date.today().year
    prev_year = current_year - 1
    labels = [f'{m}月' for m in range(1, 13)]
    curr, prev, yoy = [], [], []
    for m in range(1, 13):
        current_item = months.get(f'{current_year:04d}-{m:02d}')
        previous_item = months.get(f'{prev_year:04d}-{m:02d}')
        c = current_item['revenue'] if current_item else None
        p_val = previous_item['revenue'] if previous_item else None
        curr.append(round(c / 1e8, 4) if c is not None else None)
        prev.append(round(p_val / 1e8, 4) if p_val is not None else None)
        if c is not None and p_val is not None and p_val > 0:
            yoy.append(round((c / p_val - 1) * 100, 2))
        else:
            # 官方/FinMind 可提供年增率，即使去年月營收缺失也保留實際年增率。
            yoy_value = current_item.get('yoy') if current_item else None
            yoy.append(round(yoy_value * 100, 2) if yoy_value is not None else None)

    month_value, latest_yoy, latest_mom = None, None, None
    if latest_month:
        latest_entry = months[latest_month]
        month_value = latest_entry['revenue']
        previous_year_month = f'{int(latest_month[:4]) - 1}{latest_month[4:]}'
        previous_amount = months.get(previous_year_month, {}).get('revenue')
        if previous_amount is not None and previous_amount > 0:
            latest_yoy = (month_value / previous_amount - 1) * 100
        elif latest_entry.get('yoy') is not None:
            latest_yoy = latest_entry['yoy'] * 100
        y, m = map(int, latest_month.split('-'))
        prior_month = f'{y - 1}-12' if m == 1 else f'{y}-{m-1:02d}'
        prior_amount = months.get(prior_month, {}).get('revenue')
        if prior_amount is not None and prior_amount > 0:
            latest_mom = (month_value / prior_amount - 1) * 100

    def change_display(value):
        if value is None:
            return '尚無資料'
        return f'{value:+.2f}%'

    summary = {
        'latest_month': latest_month or '尚無資料',
        'latest_revenue': _format_number(month_value / 1e8, suffix=' 億元') if month_value is not None else '尚無資料',
        'yoy': change_display(latest_yoy),
        'mom': change_display(latest_mom),
        'yoy_positive': latest_yoy is not None and latest_yoy >= 0,
        'mom_positive': latest_mom is not None and latest_mom >= 0,
    }
    chart = {
        'labels': labels,
        'year': current_year,
        'previous_year': prev_year,
        'current': curr,
        'previous': prev,
        'yoy': yoy,
        'has_data': any(v is not None for v in curr),
        'has_comparison': any(v is not None for v in prev),
        'month_count': len(months),
        'source': str(f.get('revenue_source') or '本地快取；來源未標示'),
        'approximate_month_count': sum(1 for x in (f.get('revenue') or []) if isinstance(x, dict) and x.get('approximate')),

        'updated': str(f.get('revenue_updated_at') or f.get('updated_at') or '')[:19] or '尚無更新紀錄',
    }
    trade_date = str(q.get('trade_date') or '')[:10]
    days_old = None
    try:
        days_old = (date.today() - datetime.strptime(trade_date, '%Y-%m-%d').date()).days
    except (TypeError, ValueError):
        pass
    close_value = _valid_positive(q.get('close'))
    volume_value = _valid_positive(q.get('volume'))
    dividend_count = q.get('dividend_count_3y')
    dividend_count = int(dividend_count) if _number(dividend_count) is not None and _number(dividend_count) >= 0 else None
    dashboard = {
        'close': _format_number(close_value, suffix=' 元') if close_value is not None else '尚無資料',
        'volume': f'{volume_value:,.0f} 股' if volume_value is not None else '尚無可靠數值',
        'dividends': f'{dividend_count} 次' if dividend_count is not None else '尚無資料',
        'close_note': ('交易日 ' + trade_date + ('｜快取已超過 7 天' if days_old is not None and days_old > 7 else '')) if trade_date else '尚無交易日快取',
        'volume_note': ('交易日 ' + trade_date) if volume_value is not None and trade_date else '來源為 0 或缺值，避免誤顯示 0 股',
        'dividends_note': '近三年發放次數，非發放金額',
        'quote_stale': days_old is not None and days_old > 7,
        'official_date': official_date,
        'needs_update': any(m['value'] == '尚無資料' for m in metrics),
        'has_official': any(_valid_positive(v.get(key)) is not None for key in ('per','pbr')) or _number(v.get('yield_percent')) is not None,
    }
    return {'code': code, 'metrics': metrics, 'summary': summary, 'chart': chart, 'overview': dashboard}
