import os
import json
import sqlite3
import math
import hmac
import secrets
import urllib.request
import urllib.parse
import time
import yfinance as yf
from datetime import datetime, timedelta
from flask import Flask, render_template, request, redirect, url_for, flash, jsonify, session
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from googletrans import Translator
from sqlalchemy import inspect, text
from financial_api import get_company_info, get_monthly_revenue
from company_profile_data import make_company_profile
from company_finance_dashboard import make_finance_dashboard
from price_update_tools import refresh_prices, latest_quotes

# --- 1. 初始化與配置 (指向大寫 Templates 資料夾) ---
app = Flask(__name__, template_folder='Templates', static_folder='static')
app.secret_key = os.environ.get('FLASK_SECRET_KEY') or secrets.token_hex(32)     
basedir = os.path.abspath(os.path.dirname(__file__))
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///' + os.path.join(basedir, 'trading.db')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
db = SQLAlchemy(app)

@app.context_processor
def stock_price_update_context():
    from price_update_tools import price_notice
    return {'price_update_notice': price_notice(basedir)}

# --- 2. Flask-Login 配置 ---
login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'

translator = None

@app.before_request
def check_price_catchup():
    if request.method == 'GET' and request.endpoint in {'index', 'strategy', 'detail'} and current_user.is_authenticated:
        from price_auto_update import maybe_update
        maybe_update(basedir)

# --- 3. 工具函數 ---
def load_stock_names():
    try:
        json_path = os.path.join(basedir, 'stocks.json')
        if os.path.exists(json_path):
            with open(json_path, 'r', encoding='utf-8') as f:
                return json.load(f)
        return {}
    except Exception: 
        return {}

TW_STOCKS_DATA = load_stock_names()

def contains_chinese(s):
    return any('\u4e00' <= char <= '\u9fff' for char in s) if s else False

def translate_to_zh(text):
    global translator
    if not text or text == "N/A": return text
    try:
        if translator is None:
            translator = Translator()
        return translator.translate(text, dest='zh-tw').text
    except Exception: return text

def safe_float(val):
    try:
        if val is None or str(val) == 'nan':
            return None
        return float(val)
    except Exception:
        return None


# ===== 全台股股票名單與詳細產業分類 =====

INDUSTRY_NAMES = {
    "01": "水泥工業",
    "02": "食品工業",
    "03": "塑膠工業",
    "04": "紡織纖維",
    "05": "電機機械",
    "06": "電器電纜",
    "08": "玻璃陶瓷",
    "09": "造紙工業",
    "10": "鋼鐵工業",
    "11": "橡膠工業",
    "12": "汽車工業",
    "14": "建材營造",
    "15": "航運業",
    "16": "觀光餐旅",
    "17": "金融保險",
    "18": "貿易百貨",
    "20": "其他產業",
    "21": "化學工業",
    "22": "生技醫療",
    "23": "油電燃氣",
    "24": "半導體業",
    "25": "電腦及週邊設備",
    "26": "光電業",
    "27": "通信網路業",
    "28": "電子零組件",
    "29": "電子通路業",
    "30": "資訊服務業",
    "31": "其他電子業",
    "32": "文化創意業",
    "33": "農業科技",
    "35": "綠能環保",
    "36": "數位雲端",
    "37": "運動休閒",
    "38": "居家生活",
    "91": "存託憑證"
}

def load_all_stocks():
    file_path = os.path.join(
        basedir, "全部台股基本資料.json"
    )

    with open(file_path, "r", encoding="utf-8") as f:
        stocks = json.load(f)

    for stock in stocks:
        code = str(stock.get("產業代碼", "")).zfill(2)
        stock["產業名稱"] = INDUSTRY_NAMES.get(
            code, f"其他分類（{code}）"
        )

    return stocks


ALL_STOCKS = load_all_stocks()

STOCK_BY_CODE = {
    stock["股票代號"]: stock
    for stock in ALL_STOCKS
}

STOCK_INDUSTRIES = {
    stock["股票代號"]: stock["產業名稱"]
    for stock in ALL_STOCKS
}



def load_daily_cache():
    """一次讀取全部本機日線快取，避免選股時對外連線。"""
    cache_path = os.path.join(basedir, 'stock_prices.db')
    if not os.path.exists(cache_path):
        return {}
    try:
        with sqlite3.connect(cache_path, timeout=10) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute('SELECT * FROM stock_daily_cache').fetchall()
        from growth_data import attach_monthly_growth
        return attach_monthly_growth({row['symbol']: dict(row) for row in rows}, basedir)
    except sqlite3.Error:
        app.logger.exception('選股資料快取讀取失敗')
        return {}


def check_stock(code, strategy, daily_cache):
    """只用預先下載的已收盤股價和指標進行選股。"""
    industry = STOCK_INDUSTRIES.get(code)
    row = daily_cache.get(code)
    if not industry or not row:
        return None
    if strategy.industry != '不限產業' and industry != strategy.industry:
        return None
    price = safe_float(row.get('close'))
    if price is None or not math.isfinite(price) or price <= 0:
        return None
    min_price = float(strategy.min_price or 0)
    max_price = float(strategy.max_price or 0)
    if min_price > 0 and price < min_price:
        return None
    if max_price > 0 and price > max_price:
        return None
    if min_price and max_price:
        price_reason = f'收盤價介於 NT$ {min_price:g}～{max_price:g}'
    elif min_price:
        price_reason = f'收盤價 NT$ {min_price:g} 以上'
    elif max_price:
        price_reason = f'收盤價 NT$ {max_price:g} 以下'
    else:
        price_reason = '不限價格'
    reasons = [f'符合所選產業：{industry}', price_reason]
    stock_type = strategy.strategy_type
    if stock_type == '配息型':
        if not row.get('dividend_count_3y'):
            return None
        reasons.append('近三年有現金股利紀錄')
    elif stock_type == '成長型':
        growth = safe_float(row.get('revenue_growth'))
        if growth is None or not math.isfinite(growth) or growth <= 0:
            return None
        month = row.get('growth_month') or ''
        reasons.append(f'{month} 月營收年增率 +{growth * 100:.2f}%'.strip())
    elif stock_type == '熱門型':
        volume = row.get('volume')
        avg20 = row.get('avg_volume_20')
        if volume is None or avg20 is None or avg20 <= 0:
            return None
        if volume <= avg20 * 1.2:
            return None
        reasons.append('最新交易日成交量高於前20日平均量20%')
    else:
        return None
    return {'symbol': code, 'name': row.get('name') or TW_STOCKS_DATA.get(code, code),
            'industry': industry, 'price': round(price, 2),
            'data_date': row.get('trade_date'), 'reasons': reasons,
            'verification': 'verified'}


def is_empty_df(df):
    return df is None or df.empty

# --- 4. 資料庫模型 ---
class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(50), unique=True, nullable=False)
    password = db.Column(db.String(100), nullable=False)
    watchlist = db.relationship('UserWatchlist', backref='owner', lazy=True)
    trade_logs = db.relationship('TradeLog', backref='owner', lazy=True)
    strategies = db.relationship('Strategy',backref='owner',lazy=True)
    
class UserWatchlist(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    symbol = db.Column(db.String(10), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)

class TradeLog(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    symbol = db.Column(db.String(10), nullable=False)
    action = db.Column(db.String(10))     # 買進 / 賣出
    price = db.Column(db.Float)          # 成交價格
    shares = db.Column(db.Integer, default=1000) # 股數
    tags = db.Column(db.String(100))     # 標籤
    reason = db.Column(db.Text)          # 備註
    result = db.Column(db.Float, default=0.0) # 損益結果 %
    date_posted = db.Column(db.DateTime, default=datetime.now)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)

class StockHistory(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    symbol = db.Column(db.String(10), nullable=False)
    viewed_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)

# --- 投資策略 ---
class Strategy(db.Model):
    id = db.Column(db.Integer, primary_key=True)

    # 策略名稱
    name = db.Column(db.String(100), nullable=False)
    # 每股價格上限，0 代表不限價格
    max_price = db.Column(db.Float, default=0)
    min_price = db.Column(db.Float, default=0)  # 每股價格下限；0 表示不限
    # 策略類型
    strategy_type = db.Column(db.String(30), default='配息型')
    # 使用者感興趣的產業
    industry = db.Column(db.String(30), default='不限產業')

    # 基本面條件
    eps_positive = db.Column(db.Boolean, default=False)
    revenue_growth = db.Column(db.Float, default=0)
    pe_max = db.Column(db.Float, default=0)
    pb_max = db.Column(db.Float, default=0)

    # 技術面條件
    ma20 = db.Column(db.Boolean, default=False)
    ma60 = db.Column(db.Boolean, default=False)

    # 進場設定
    holding_days = db.Column(db.Integer, default=5)

    # 停損 / 停利
    stop_loss = db.Column(db.Float, default=-5)
    take_profit = db.Column(db.Float, default=10)

    # 屬於哪個使用者
    user_id = db.Column(
        db.Integer,
        db.ForeignKey('user.id'),
        nullable=False
    )

    created_at = db.Column(
        db.DateTime,
        default=datetime.now
    )
    
@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

# --- 5. 認證路由 ---
@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        if User.query.filter_by(username=username).first():
            flash('此帳號已被註冊')
            return redirect(url_for('register'))
        new_user = User(username=username, password=generate_password_hash(password, method='pbkdf2:sha256'))
        db.session.add(new_user)
        db.session.commit()
        flash('註冊成功！請登入')
        return redirect(url_for('login'))
    return render_template('login.html', is_register=True)

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username, password = request.form.get('username'), request.form.get('password')
        user = User.query.filter_by(username=username).first()
        if user and check_password_hash(user.password, password):
            login_user(user, remember=False)
            return redirect(url_for('index'))
        flash('帳號或密碼錯誤')
    return render_template('login.html', is_register=False)

@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('login'))

# --- 6. 左側選單核心路由 ---

# (1) 頁面 1: 首頁總覽 (Dashboard)
@app.route('/')
@login_required
def index():
    user_logs_asc = TradeLog.query.filter_by(user_id=current_user.id).order_by(TradeLog.date_posted.asc()).all()
    
    holdings = {}
    realized_pnl = 0.0
    win_trades = 0
    total_closed = 0
    total_cost_basis = 0.0

    for log in user_logs_asc:
        sym = log.symbol
        price = log.price or 0.0
        shares = log.shares or 0
        action = log.action
        
        log.pnl = None
        log.roi = None

        if sym not in holdings:
            holdings[sym] = {'shares': 0, 'cost_basis': 0.0}

        if action == '買進':
            holdings[sym]['shares'] += shares
            holdings[sym]['cost_basis'] += price * shares
            total_cost_basis += price * shares
        elif action == '賣出':
            curr_shares = holdings[sym]['shares']
            curr_cost = holdings[sym]['cost_basis']

            if curr_shares > 0:
                avg_cost = curr_cost / curr_shares
                sell_shares = min(shares, curr_shares)
                cost_of_sold = avg_cost * sell_shares
                
                revenue = price * sell_shares
                pnl = revenue - cost_of_sold
                roi = (pnl / cost_of_sold * 100) if cost_of_sold > 0 else 0.0

                holdings[sym]['shares'] -= sell_shares
                holdings[sym]['cost_basis'] -= cost_of_sold

                realized_pnl += pnl
                total_closed += 1
                if pnl > 0:
                    win_trades += 1
                
                log.pnl = pnl
                log.roi = roi

    current_inventory_value = sum(h['cost_basis'] for h in holdings.values() if h['shares'] > 0)
    total_asset = current_inventory_value + realized_pnl
    win_rate = round((win_trades / total_closed * 100), 1) if total_closed > 0 else 0.0
    total_roi = round((realized_pnl / total_cost_basis * 100), 2) if total_cost_basis > 0 else 0.0

    display_logs = list(reversed(user_logs_asc))

    return render_template(
        'dashboard.html',
        page='dashboard',
        logs=display_logs,
        total_asset=f"{float(total_asset):,.0f}",
        total_roi=total_roi,
        realized_pnl=f"{float(realized_pnl):,.0f}",
        win_rate=win_rate,
        username=current_user.username
    )

# (2) 頁面 2: 股票搜尋
@app.route('/search', methods=['GET', 'POST'])
@login_required
def search():
    query = request.args.get('q', '').upper().strip()
    if request.method == 'POST':
        query = request.form.get('query', '').upper().strip()
        if query:
            return redirect(url_for('detail', symbol=query))
            
    recent_history = StockHistory.query.order_by(StockHistory.viewed_at.desc()).limit(10).all()
    return render_template('dashboard.html', page='search', query=query, history=recent_history, username=current_user.username)

# (3) 頁面 3: 交易日誌
@app.route('/journal')
@login_required
def journal():
    logs = TradeLog.query.filter_by(user_id=current_user.id).order_by(TradeLog.date_posted.desc()).all()
    
    for log in logs:
        if log.action == '買進' and log.price and log.price > 0:
            try:
                ticker = yf.Ticker(log.symbol)
                info = ticker.info or {}
                curr_price = info.get('currentPrice') or info.get('regularMarketPrice') or info.get('previousClose')
                if curr_price:
                    roi = ((curr_price - log.price) / log.price) * 100
                    log.result = round(roi, 1)
                else:
                    log.result = 0.0
            except Exception:
                log.result = 0.0
            
    return render_template('dashboard.html', page='journal', logs=logs, username=current_user.username)

# 將 app.py 原本整段 @app.route('/api/get_price') 到 get_price() 函式替換成以下版本。
# 會保留原本 data['price'] 欄位，故首頁/交易日誌原有自動帶價功能仍可使用。

def cached_price_response(raw_symbol):
    """Use dated local closing prices only when live quote is unavailable."""
    code = raw_symbol.upper().strip().removesuffix('.TWO').removesuffix('.TW')
    try:
        path = os.path.join(basedir, 'stock_prices.db')
        if not os.path.isfile(path):
            return None
        cutoff = (datetime.utcnow() + timedelta(hours=8)).strftime('%Y-%m-%d')
        with sqlite3.connect(path) as conn:
            rows = conn.execute("""
                SELECT trade_date, close FROM (
                    SELECT trade_date, close, 0 AS priority FROM stock_daily_cache WHERE symbol = ?
                    UNION ALL
                    SELECT trade_date, close, 1 AS priority FROM stock_price_history WHERE symbol = ?
                ) WHERE trade_date <= ? AND close > 0
                ORDER BY trade_date DESC, priority ASC
            """, (code, code, cutoff)).fetchall()
        prices = {}
        for day, value in rows:
            if day and math.isfinite(float(value)):
                prices.setdefault(day, float(value))
        if not prices:
            return None
        latest = list(prices.items())
        day, price = latest[0]
        previous = latest[1][1] if len(latest) > 1 else None
        change = round(price - previous, 2) if previous else None
        return jsonify({
            'price': round(price, 2), 'previous_close': previous,
            'change': change,
            'change_percent': round((price - previous) / previous * 100, 2) if previous else None,
            'market_state': 'CACHED', 'market_label': '歷史收盤價（行情來源暫不可用）',
            'data_date': day, 'source': 'local_cache',
            'updated_at': (datetime.utcnow() + timedelta(hours=8)).strftime('%H:%M:%S'),
        })
    except Exception:
        app.logger.exception('本機行情備援讀取失敗')
        return None


@app.route('/api/get_price')
@login_required
def get_price():
    raw_symbol = request.args.get('symbol', '').upper().strip()
    if not raw_symbol:
        return jsonify({'price': None, 'error': '缺少股票代號'}), 400

    pure_code = raw_symbol.replace('.TW', '').replace('.TWO', '')
    candidates = [f'{pure_code}.TW', f'{pure_code}.TWO'] if pure_code.isdigit() else [raw_symbol]

    try:
        ticker = None
        info = {}
        for symbol in candidates:
            try:
                candidate = yf.Ticker(symbol)
                candidate_info = candidate.info or {}
            except Exception:
                app.logger.warning('Yahoo quote unavailable: %s', symbol)
                continue
            candidate_price = (
                candidate_info.get('currentPrice')
                or candidate_info.get('regularMarketPrice')
                or candidate_info.get('previousClose')
            )
            if candidate_price is not None:
                ticker = candidate
                info = candidate_info
                break

        if ticker is None:
            fallback = cached_price_response(raw_symbol)
            if fallback is not None:
                return fallback
            return jsonify({'price': None, 'error': '目前查無此股票行情'}), 404

        price = (
            info.get('currentPrice')
            or info.get('regularMarketPrice')
            or info.get('previousClose')
        )
        previous_close = info.get('previousClose')
        change = None
        change_percent = None

        if price is not None and previous_close not in (None, 0):
            change = round(float(price) - float(previous_close), 2)
            change_percent = round((change / float(previous_close)) * 100, 2)

        # regularMarketTime 是 Yahoo 提供的最近一般交易行情時間（Unix timestamp）。
        market_time = info.get('regularMarketTime')
        data_date = None
        if market_time:
            # 台灣時間 UTC+8；不依賴主機所在時區。
            data_date = (
                datetime.utcfromtimestamp(int(market_time)) + timedelta(hours=8)
            ).strftime('%Y-%m-%d')

        state = str(info.get('marketState') or '').upper()
        market_labels = {
            'REGULAR': '交易時段（來源行情可能延遲）',
            'PRE': '盤前時段',
            'POST': '盤後時段',
            'CLOSED': '休市／顯示最近交易日行情',
            'PREPRE': '盤前時段',
            'POSTPOST': '盤後時段',
        }

        return jsonify({
            'price': round(float(price), 2) if price is not None else None,
            'previous_close': round(float(previous_close), 2) if previous_close is not None else None,
            'change': change,
            'change_percent': change_percent,
            'market_state': state,
            'market_label': market_labels.get(state, '最近可取得行情'),
            'data_date': data_date,
            'updated_at': (datetime.utcnow() + timedelta(hours=8)).strftime('%H:%M:%S'),
        })

    except Exception:
        app.logger.exception('API 取得現價失敗：%s', raw_symbol)
        fallback = cached_price_response(raw_symbol)
        if fallback is not None:
            return fallback
        return jsonify({'price': None, 'error': '行情來源暫時無法連線'}), 502


# (4) 頁面 4：我的策略
@app.route('/strategy')
@login_required
def strategy():

    strategies = Strategy.query.filter_by(
        user_id=current_user.id
    ).order_by(
        Strategy.created_at.desc()
    ).all()

    return render_template(
        'dashboard.html',
        page='strategy',
        strategies=strategies,
        username=current_user.username
    )
@app.route('/strategy/create', methods=['GET', 'POST'])
@login_required

def create_strategy():

    if request.method == 'POST':

        # 取得使用者選擇的股票類型
        strategy_type = request.form.get(
            'strategy_type', '配息型'
        )

        # 取得產業
        industry = request.form.get(
            'industry', '不限產業'
        )

        # 價格區間由前端下拉選單傳入；嚴格驗證避免無效值變成不限價格。
        price_options = {
            '0-0': (0, 0), '0-50': (0, 50),
            '50-100': (50, 100), '100-200': (100, 200),
            '200-500': (200, 500), '500-1000': (500, 1000),
            '1000-2000': (1000, 2000), '2000-3000': (2000, 3000),
            '3000-0': (3000, 0),
        }
        price_range = request.form.get('price_range')
        if price_range not in price_options:
            flash('請選擇有效的價格範圍')
            return redirect(url_for('create_strategy'))
        min_price, max_price = price_options[price_range]

        # 驗證股票類型
        if strategy_type not in ['配息型', '成長型', '熱門型']:
            flash('請選擇有效的股票類型')
            return redirect(url_for('create_strategy'))

        if industry != "不限產業" and industry not in INDUSTRY_NAMES.values():
            flash("請選擇有效的產業")
            return redirect(url_for("create_strategy"))

        # 名稱保留完整價格區間，讓使用者確認選到的是 200～500 元而非 500 以下。
        if min_price and max_price:
            price_label = f'{min_price:g}～{max_price:g}元'
        elif min_price:
            price_label = f'{min_price:g}元以上'
        elif max_price:
            price_label = f'{max_price:g}元以下'
        else:
            price_label = '不限價格'
        name = f'{strategy_type}・{industry}・{price_label}'

        # 儲存選股條件
        new_strategy = Strategy(
            name=name,
            strategy_type=strategy_type,
            industry=industry,
            max_price=max_price,
            min_price=min_price,
            user_id=current_user.id
        )

        db.session.add(new_strategy)
        db.session.commit()

        # 儲存後直接開始選股
        return redirect(
            url_for('scan_strategy', strategy_id=new_strategy.id)
        )

    return render_template(
        'dashboard.html',
        page='create_strategy',
        username=current_user.username,
        industries=sorted(set(INDUSTRY_NAMES.values()))
    )

    
@app.route('/strategy/<int:strategy_id>/scan')
@login_required
def scan_strategy(strategy_id):

    strategy = Strategy.query.filter_by(
        id=strategy_id,
        user_id=current_user.id
    ).first_or_404()

    if '～' in (strategy.name or '') and not (strategy.min_price or 0):
        flash('這筆舊策略沒有儲存價格下限，請刪除並重新建立相同價格區間。')
        return redirect(url_for('strategy'))

    if strategy.strategy_type not in ('配息型', '成長型', '熱門型'):
        flash('這是舊版策略，請重新建立新版選股策略。')
        return redirect(url_for('strategy'))

    daily_cache = load_daily_cache()
    if not daily_cache:
        flash('找不到收盤價資料，請先執行 py download_daily_prices.py 更新資料。')
        return redirect(url_for('strategy'))

    daily_cache, omitted_count, latest_trade_date = latest_quotes(daily_cache)
    if omitted_count:
        flash(f'選股採 {latest_trade_date} 收盤資料；另有 {omitted_count} 檔日期不符或缺資料，已略過，請查看更新報告。')
    results = []
    stock_codes = list(STOCK_INDUSTRIES.keys())
    for code in stock_codes:
        result = check_stock(code, strategy, daily_cache)
        if result:
            results.append(result)

    # 二次核對篩選結果，所有價格區間都適用；不符合者絕不出現在頁面。
    lower = float(strategy.min_price or 0)
    upper = float(strategy.max_price or 0)
    results = [item for item in results
               if (not lower or item['price'] >= lower)
               and (not upper or item['price'] <= upper)]
    app.logger.info('策略 %s 價格範圍 %s～%s：符合 %s 檔',
                    strategy.id, lower, upper, len(results))
    results.sort(key=lambda item: item['symbol'])

    return render_template(
        'dashboard.html',
        page='strategy_result',
        strategy=strategy,
        results=results,
        scanned_count=len(stock_codes),
        username=current_user.username
    )
@app.route('/clear_all_strategies', methods=['POST'])
@login_required  # 如果你的頁面有登入保護，記得加上這行
def clear_all_strategies():
    try:
        Strategy.query.filter_by(user_id=current_user.id).delete()
        db.session.commit()
        
        flash('已成功清除所有選股策略！', 'success')
    except Exception as e:
        db.session.rollback() # 視需要加入復原
        flash(f'清除失敗：{str(e)}', 'danger')
        
    return redirect(url_for('strategy'))
    
# (5) AI 投資教練：把第二位組員的分析介面接進共用網站。
def avg_cost_for(symbol):
    code = str(symbol).upper().replace('.TW','').replace('.TWO','')
    logs = TradeLog.query.filter_by(user_id=current_user.id).order_by(TradeLog.date_posted.asc()).all()
    qty, basis = 0, 0.0
    for item in logs:
        if str(item.symbol).upper().replace('.TW','').replace('.TWO','') != code:
            continue
        n, price = int(item.shares or 0), float(item.price or 0)
        if item.action == '買進':
            qty += n
            basis += n * price
        elif item.action == '賣出' and qty > 0:
            n = min(qty,n)
            basis -= (basis/qty)*n
            qty -= n
    return round(basis/qty,2) if qty > 0 else None


# =========================
# 三大法人資料與近五日比例計分
# 法人資料單位為股；比例分母使用同五個交易日的總成交股數。
# =========================
_AI_INST_CACHE = {}
_AI_INST_DIAGNOSTICS = {}


def _ai_inst_number(value):
    if value is None:
        return 0
    text_value = str(value).strip().replace(',', '').replace(' ', '')
    if text_value in ('', '-', '--', '---', 'N/A'):
        return 0
    if text_value.startswith('(') and text_value.endswith(')'):
        text_value = '-' + text_value[1:-1]
    try:
        return int(float(text_value))
    except (TypeError, ValueError):
        return 0


def _ai_inst_get_json(url):
    req = urllib.request.Request(url, headers={
        'User-Agent': 'Mozilla/5.0',
        'Accept': 'application/json,text/plain,*/*',
        'Referer': 'https://www.twse.com.tw/'
    })
    with urllib.request.urlopen(req, timeout=12) as response:
        return json.loads(response.read().decode('utf-8-sig'))


def _ai_inst_find_columns(fields):
    names = [str(x).replace(' ', '').replace('\u3000', '') for x in fields]
    def locate(words, exclude=()):
        for i, name in enumerate(names):
            if all(word in name for word in words) and not any(x in name for x in exclude):
                return i
        return None
    foreign = locate(('外陸資', '買賣超'))
    if foreign is None:
        foreign = locate(('外資', '買賣超'), ('自營商',))
    if foreign is None:
        foreign = locate(('外資及陸資', '買賣超'))
    trust = locate(('投信', '買賣超'))
    dealer = locate(('自營商', '買賣超'))
    return foreign, trust, dealer


def _ai_inst_fetch_twse(trade_date, stock_code):
    url = 'https://www.twse.com.tw/rwd/zh/fund/T86?' + urllib.parse.urlencode({
        'date': trade_date.strftime('%Y%m%d'),
        'selectType': 'ALLBUT0999', 'response': 'json'
    })
    payload = _ai_inst_get_json(url)
    fields, rows = payload.get('fields') or [], payload.get('data') or []
    if not fields or not rows:
        raise RuntimeError('證交所回傳空資料（fields/data 為空）')
    code_idx = next((i for i, x in enumerate(fields) if '證券代號' in str(x)), 0)
    f_idx, t_idx, d_idx = _ai_inst_find_columns(fields)
    if None in (f_idx, t_idx, d_idx):
        raise RuntimeError('證交所欄位名稱無法辨識：外資／投信／自營商買賣超欄位不齊')
    for row in rows:
        if len(row) > max(code_idx, f_idx, t_idx, d_idx) and str(row[code_idx]).strip() == stock_code:
            return {'date': trade_date.strftime('%Y-%m-%d'),
                    'foreign': _ai_inst_number(row[f_idx]),
                    'trust': _ai_inst_number(row[t_idx]),
                    'dealer': _ai_inst_number(row[d_idx])}
    return None


def _ai_inst_tpex_table(payload):
    if not isinstance(payload, dict):
        return [], []
    tables = payload.get('tables')
    if isinstance(tables, list):
        for table in tables:
            if isinstance(table, dict):
                fields = table.get('fields') or table.get('column') or []
                rows = table.get('data') or table.get('rows') or []
                if fields and rows:
                    return fields, rows
    fields, rows = payload.get('fields') or [], payload.get('data') or []
    return (fields, rows) if fields and rows else ([], [])


def _ai_inst_fetch_tpex(trade_date, stock_code):
    roc_date = f'{trade_date.year - 1911}/{trade_date.month:02d}/{trade_date.day:02d}'
    params = urllib.parse.urlencode({
        'type': 'Daily', 'sect': 'EW', 'date': roc_date, 'id': '', 'response': 'json'
    })
    payload = _ai_inst_get_json('https://www.tpex.org.tw/www/zh-tw/insti/dailyTrade?' + params)
    fields, rows = _ai_inst_tpex_table(payload)
    if not fields or not rows:
        raise RuntimeError('櫃買中心回傳空資料（欄位或資料列為空）')
    code_idx = next((i for i, x in enumerate(fields)
                     if '代號' in str(x) or '證券代碼' in str(x)), 0)
    f_idx, t_idx, d_idx = _ai_inst_find_columns(fields)
    if None in (f_idx, t_idx, d_idx):
        raise RuntimeError('櫃買中心欄位名稱無法辨識：外資／投信／自營商買賣超欄位不齊')
    for row in rows:
        if len(row) > max(code_idx, f_idx, t_idx, d_idx) and str(row[code_idx]).strip() == stock_code:
            return {'date': trade_date.strftime('%Y-%m-%d'),
                    'foreign': _ai_inst_number(row[f_idx]),
                    'trust': _ai_inst_number(row[t_idx]),
                    'dealer': _ai_inst_number(row[d_idx])}
    return None


def get_recent_institutional_days(stock_code, yahoo_symbol, limit=5, market_name=None, expected_dates=None):
    """只查行情資料確認有開市的最近 N 個交易日，不以平日推測交易日。"""
    market_text = str(market_name or '')
    if '上櫃' in market_text:
        market = 'tpex'
    elif '上市' in market_text:
        market = 'twse'
    else:
        market = 'tpex' if str(yahoo_symbol).upper().endswith('.TWO') else 'twse'
    source_name = '櫃買中心（上櫃）' if market == 'tpex' else '證交所（上市）'

    # 日期由 Yahoo 日線中實際存在的交易紀錄決定；週末、國定假日及無交易日不會被列為缺漏。
    if expected_dates is None:
        _AI_INST_DIAGNOSTICS[str(stock_code)] = {
            'market': source_name, 'expected_dates': [], 'found_dates': [],
            'errors': [], 'no_data_dates': [],
            'message': '無法建立交易日清單：未提供股價日線日期。'
        }
        return []
    dates = [str(x)[:10] for x in expected_dates][-limit:]
    key = (market, str(stock_code), tuple(dates))
    cached = _AI_INST_CACHE.get(key)
    if cached and time.time() - cached['time'] < 1800:
        _AI_INST_DIAGNOSTICS[str(stock_code)] = dict(cached.get('diagnostic') or {})
        return cached['rows']

    fetcher = _ai_inst_fetch_tpex if market == 'tpex' else _ai_inst_fetch_twse
    found, no_data_dates, errors = [], [], []
    for date_text in dates:
        day = datetime.strptime(date_text, '%Y-%m-%d').date()
        try:
            item = fetcher(day, str(stock_code))
            if item:
                found.append(item)
            else:
                no_data_dates.append(date_text)
            time.sleep(0.10)
        except Exception as exc:
            errors.append({'date': date_text, 'reason': str(exc)[:180]})
            app.logger.warning('取得 %s 三大法人資料失敗 %s：%s', stock_code, date_text, exc)

    diagnostic = {
        'market': source_name,
        'expected_dates': dates,
        'attempted_count': len(dates),
        'found_dates': [x['date'] for x in found],
        'no_data_dates': no_data_dates,
        'errors': errors,
    }
    _AI_INST_DIAGNOSTICS[str(stock_code)] = diagnostic
    _AI_INST_CACHE[key] = {'time': time.time(), 'rows': found, 'diagnostic': diagnostic}
    return found


def _ai_inst_score(net_shares, total_volume):
    """依近五日法人淨買賣股數／近五日成交股數計分。"""
    if total_volume <= 0:
        return None, None
    ratio_pct = net_shares / total_volume * 100
    if ratio_pct >= 2:
        points = 5
    elif ratio_pct >= 1:
        points = 4
    elif ratio_pct >= 0.3:
        points = 2
    elif ratio_pct > -0.3:
        points = 0
    elif ratio_pct > -1:
        points = -2
    elif ratio_pct > -2:
        points = -4
    else:
        points = -5
    return round(ratio_pct, 2), points


def calculate_institutional_scores(df, institutional_days, diagnostic=None):
    """只在 Yahoo 行情近五個交易日與法人資料逐日吻合時評分；列出缺漏細節。"""
    diagnostic = diagnostic or {}
    details = []
    source = diagnostic.get('market', '交易所')
    if df is None or len(df) < 5:
        return {'scores': {}, 'details': ['三大法人暫不計分：股價資料不足，無法建立近5個交易日對照日期。'],
                'total': 0, 'available': False}

    recent = df.tail(5).copy()
    try:
        volume_by_date = {}
        for idx, row in recent.iterrows():
            date_key = idx.strftime('%Y-%m-%d')
            volume_by_date[date_key] = float(row.get('Volume', 0) or 0)
        expected_dates = list(volume_by_date.keys())
        inst_by_date = {str(x.get('date')): x for x in institutional_days}
        missing_dates = [d for d in expected_dates if d not in inst_by_date]

        if missing_dates:
            details.append(f'三大法人資料來源：{source}；已取得 {len(expected_dates) - len(missing_dates)}/5 個對應交易日。')
            details.append('缺少法人日資料日期：' + '、'.join(missing_dates))
            error_map = {x.get('date'): x.get('reason') for x in diagnostic.get('errors', [])}
            for day in missing_dates:
                if day in error_map:
                    details.append(f'{day}：官方資料請求失敗（{error_map[day]}）')
                elif day in diagnostic.get('no_data_dates', []):
                    details.append(f'{day}：來源有回應，但沒有找到此股票的法人資料列（可能休市、代號未匹配或該日資料格式未解析成功）。')
                else:
                    details.append(f'{day}：尚未取得可對應的法人資料。')
            if diagnostic.get('errors'):
                details.append(f'搜尋期間另有 {len(diagnostic["errors"])} 個日期請求錯誤；詳細原因已寫入 Flask 終端機紀錄。')
            return {'scores': {}, 'details': details, 'total': 0, 'available': False}

        bad_volume_dates = [d for d, v in volume_by_date.items() if v <= 0]
        if bad_volume_dates:
            details.append('三大法人暫不計分：以下日期缺少有效成交量：' + '、'.join(bad_volume_dates))
            return {'scores': {}, 'details': details, 'total': 0, 'available': False}

        total_volume = sum(volume_by_date.values())
        if total_volume <= 0:
            return {'scores': {}, 'details': ['三大法人暫不計分：近5日總成交股數為 0 或無效。'],
                    'total': 0, 'available': False}

        score_map = []
        labels = {'foreign': '外資', 'trust': '投信', 'dealer': '自營商'}
        for key, label in labels.items():
            net = sum(_ai_inst_number(inst_by_date[d].get(key)) for d in expected_dates)
            ratio, points = _ai_inst_score(net, total_volume)
            if points is None:
                details.append(f'{label}：近5日成交量分母無效，無法計分。')
                continue
            score_map.append((key, {'ratio': ratio, 'score': points, 'net_shares': net}))
            details.append(f'{label}近5日買賣超比例 {ratio:+.2f}% {points:+d}')

        scores = dict(score_map)
        complete = len(scores) == 3
        if not complete:
            return {'scores': {}, 'details': details + ['三大法人欄位未完整解析，三家法人全部暫不計分。'],
                    'total': 0, 'available': False}
        return {'scores': scores, 'details': details,
                'total': sum(x['score'] for x in scores.values()), 'available': True}
    except Exception as exc:
        app.logger.exception('三大法人評分計算失敗')
        return {'scores': {}, 'details': [f'三大法人比例計算失敗，暫不計分：{str(exc)[:160]}'],
                'total': 0, 'available': False}


def build_ai_analysis(raw_symbol, buy_price=None):
    """股價規則型參考分析，非機器學習；回傳 (資料, 錯誤)。"""

    code = str(raw_symbol).upper().strip().replace('.TW', '').replace('.TWO', '')

    if not code:
        return None, '請先選擇股票'

    stock = STOCK_BY_CODE.get(code, {})

    # 股票名單的 Yahoo 代號若有誤，不可因此完全失去行情備援。
    # 依名單市場優先選擇正確後綴，再嘗試另一市場；只接受代號本身相符的候選。
    market_name = str(stock.get('市場', '') or '')
    if '上櫃' in market_name:
        market_candidates = [code + '.TWO', code + '.TW']
    elif '上市' in market_name:
        market_candidates = [code + '.TW', code + '.TWO']
    else:
        market_candidates = [code + '.TW', code + '.TWO']

    candidates = list(market_candidates)
    preferred = str(stock.get('Yahoo代號', '') or '').strip().upper()
    if preferred:
        preferred_code = preferred.replace('.TW', '').replace('.TWO', '')
        if preferred_code == code:
            candidates.append(preferred)
    if not code.isdigit():
        candidates.append(code)
    candidates = list(dict.fromkeys(candidates))

    # 取得股價資料
    df = None
    ticker = None

    for symbol in candidates:
        try:
            frame = yf.Ticker(symbol).history(
                period='3mo',
                interval='1d',
                auto_adjust=False
            )

            if frame is not None and len(frame.dropna(subset=['Close'])) >= 6:
                df = frame.dropna(subset=['Close'])
                ticker = symbol
                break

        except Exception:
            app.logger.exception('AI 分析資料取得失敗 %s', symbol)

    if df is None:
        return None, '目前無法取得至少六個交易日的股價資料，請確認網路或股票代號。'

    # 整理股價資料
    closes = [float(x) for x in df['Close'].tolist()]
    highs = [float(x) for x in df['High'].tolist()]
    lows = [float(x) for x in df['Low'].tolist()]

    close = closes[-1]
    ma5 = sum(closes[-5:]) / 5
    previous_ma5 = sum(closes[-6:-1]) / 5

    # 判斷是否向上突破 5 日均線
    breakout = (
        close > ma5
        and closes[-2] <= previous_ma5
    )

    # 計算價格區間
    low5 = min(lows[-5:])
    high5 = max(highs[-5:])

    recent_range = max(high5 - low5, close * 0.01)

    sell_low = round(max(close, high5), 2)
    sell_high = round(sell_low + recent_range * 0.5, 2)

    stop = round(
        min(ma5, close) if breakout else low5,
        2
    )

    # =========================
    # 策略評分
    # =========================
    score = 0
    score_details = []

    # ① 收盤價高於 5 日均線：+5
    if close > ma5:
        score += 5
        score_details.append('收盤價高於 5 日均線 +5')

    # ② 向上突破 5 日均線：+15
    if breakout:
        score += 15
        score_details.append('向上突破 5 日均線 +15')

    # ③ 近 5 日股價持續上漲：+10
    recent_closes = closes[-5:]

    if all(
        recent_closes[i] > recent_closes[i - 1]
        for i in range(1, len(recent_closes))
    ):
        score += 10
        score_details.append('近 5 日股價持續上漲 +10')

    # ④ 收盤價低於 5 日均線：-10
    if close < ma5:
        score -= 10
        score_details.append('收盤價低於 5 日均線 -10')

    # ⑤ 跌破前 5 日低點：-15
    previous_low5 = min(lows[-6:-1])

    if close < previous_low5:
        score -= 15
        score_details.append('跌破近 5 日低點 -15')

    # =========================
    # 三大法人近五個交易日獨立計分
    # 每家法人最高 +5、最低 -5；比例以同五日總成交股數為分母。
    # =========================
    institutional_trade_dates = [idx.strftime('%Y-%m-%d') for idx in df.tail(5).index]
    institutional_days = get_recent_institutional_days(
        code, ticker, limit=5, market_name=stock.get('市場'),
        expected_dates=institutional_trade_dates
    )
    institutional_result = calculate_institutional_scores(
        df, institutional_days, _AI_INST_DIAGNOSTICS.get(str(code), {})
    )
    if institutional_result['available']:
        score += institutional_result['total']
        score_details.extend(institutional_result['details'])
    else:
        score_details.extend(institutional_result['details'])

    # =========================
    # 優勢與風險
    # =========================
    pros = []

    if close > ma5:
        pros.append('收盤價高於近五日均價')

    if breakout:
        pros.append('近期股價向上突破五日均價')

    risks = []

    if not breakout:
        risks.append('目前沒有突破五日均價')

    if close < ma5:
        risks.append('收盤價低於近五日均價，應留意波動')

    risks.append('短期價格區間僅由歷史股價推算，並非預測結果')

    # =========================
    # 計算買進成本
    # =========================
    if buy_price is None:
        buy_price = avg_cost_for(code)

    cost = None

    if buy_price is not None and float(buy_price) > 0:
        buy_price = float(buy_price)

        cost = {
            'buy_price': buy_price,
            'spread_low': round(sell_low - buy_price, 2),
            'spread_high': round(sell_high - buy_price, 2),
            'pct_low': (sell_low / buy_price - 1) * 100,
            'pct_high': (sell_high / buy_price - 1) * 100
        }

    # =========================
    # 回傳分析結果
    # =========================
    result = {
        'symbol': ticker,

        'name_zh': TW_STOCKS_DATA.get(
            code,
            stock.get('股票名稱', code)
        ),

        'price': {
            'close': round(close, 2),
            'sell_low': sell_low,
            'sell_high': sell_high,
            'stop_loss': stop,
            'breakout': breakout
        },

        'cost': cost,

        # 策略評分
        'score': score,
        'score_details': score_details,
        'institutional_scores': institutional_result['scores'],
        'institutional_score_total': institutional_result['total'] if institutional_result['available'] else None,
        'institutional_score_available': institutional_result['available'],

        # 分析結果
        'tone': 'up' if score > 0 else ('down' if score < 0 else 'neutral'),

        'verdict': (
            '強勢偏多' if score >= 30
            else '偏多觀察' if score >= 15
            else '中性觀察' if score >= 0
            else '保守觀察'
        ),

        'pros': pros,
        'risks': risks,

        'summary': (
            '以近五日均價和近期高低價進行短線規則分析。'
            '這是規則型風險輔助資訊，不是投資建議，也不是 AI 模型的獲利預測。'
        ),

        'institutional_days': institutional_days,

        'generated_at': datetime.now().strftime('%Y-%m-%d %H:%M')
    }

    return result, None


@app.route('/ai_coach')
@login_required
def ai_coach():
    selected=request.args.get('symbol','').strip()
    buy_price=request.args.get('buy_price',type=float)
    traded={str(x.symbol).upper().replace('.TW','').replace('.TWO','') for x in TradeLog.query.filter_by(user_id=current_user.id).all()}
    viewed={str(x.symbol).upper().replace('.TW','').replace('.TWO','') for x in StockHistory.query.order_by(StockHistory.viewed_at.desc()).limit(10).all()}
    options=[{'symbol':s,'name':TW_STOCKS_DATA.get(s,s)} for s in sorted(traded|viewed) if s]
    analysis,error=build_ai_analysis(selected,buy_price) if selected else (None,None)
    return render_template('dashboard.html',page='ai_coach',options=options,
        selected=selected,buy_price=buy_price,analysis=analysis,error=error,username=current_user.username)

@app.route('/api/ai_analysis/<symbol>')
@login_required
def api_ai_analysis(symbol):
    analysis,error=build_ai_analysis(symbol,request.args.get('buy_price',type=float))
    return (jsonify({'error':error}),404) if error else jsonify(analysis)

# --- 7. 個股詳細頁面與交易操作 API ---
@app.route('/stock/<symbol>', methods=['GET', 'POST'])
@login_required
def detail(symbol):
    raw_symbol = symbol.upper().strip()
    pure_code = raw_symbol.replace('.TWO', '').replace('.TW', '')
    company = STOCK_BY_CODE.get(pure_code)
    if company:
        formatted_symbol = company.get('Yahoo代號', f'{pure_code}.TW')
    else:
        formatted_symbol = raw_symbol

    if request.method == 'POST':
        try:
            new_log = TradeLog(
                symbol=formatted_symbol,
                action=request.form.get('action', '買進'),
                price=float(request.form.get('price', 0)),
                shares=int(request.form.get('shares', 1000)),
                tags=request.form.get('tags', ''),
                reason=request.form.get('reason', ''),
                user_id=current_user.id,
            )
            db.session.add(new_log)
            db.session.commit()
            flash('新增交易紀錄成功！')
        except (ValueError, TypeError) as exc:
            db.session.rollback()
            flash(f'交易資料格式不正確：{exc}')
        return redirect(url_for('detail', symbol=pure_code))

    if not company:
        flash('股票名單中找不到這個代碼，請先更新「全部台股基本資料.json」。')
        return redirect(url_for('search'))

    # 先讀取工作排程器建立的快取，不要求 Yahoo Finance 即時回應。
    cache_path = os.path.join(basedir, 'stock_prices.db')
    quote = None
    if os.path.exists(cache_path):
        try:
            with sqlite3.connect(cache_path, timeout=10) as conn:
                conn.row_factory = sqlite3.Row
                result = conn.execute(
                    'SELECT * FROM stock_daily_cache WHERE symbol = ?', (pure_code,)
                ).fetchone()
                quote = dict(result) if result else None
        except sqlite3.Error:
            app.logger.exception('個股快取查詢失敗：%s', pure_code)

    record = StockHistory.query.filter_by(symbol=formatted_symbol).first()
    if record:
        record.viewed_at = datetime.now()
    else:
        db.session.add(StockHistory(symbol=formatted_symbol))
    db.session.commit()

    stock_logs = TradeLog.query.filter_by(
        symbol=formatted_symbol, user_id=current_user.id
    ).order_by(TradeLog.date_posted.desc()).all()

    basic_info = {
        'code': pure_code,
        'name': company.get('股票名稱', '無資料'),
        'full_name': company.get('公司全名', '無資料'),
        'market': company.get('市場', '無資料'),
        'industry': company.get('產業名稱', '無資料'),
        'yahoo_symbol': formatted_symbol,
    }
    # 公司資訊獨立讀取已下載的 JSON：不在開啟頁面時對外請求，
    # 並保留原有個股圖表、交易日誌及選股流程。
    company_extra = make_company_profile(
        basedir, pure_code, company, quote, INDUSTRY_NAMES
    )
    # 舊版六大基本指標與月營收圖：只使用已下載的快取，不會每次開頁即連網。
    stock_insights = make_finance_dashboard(basedir, pure_code, quote)
    # 更新資料的 POST 使用同一登入工作階段內的隨機 CSRF token。
    csrf_token = session.get('_finance_update_csrf')
    if not csrf_token:
        csrf_token = secrets.token_urlsafe(32)
        session['_finance_update_csrf'] = csrf_token
    return render_template(
        'company_detail.html', company=basic_info, quote=quote,
        company_extra=company_extra, finance_csrf_token=csrf_token,
        stock_insights=stock_insights,
        logs=stock_logs, username=current_user.username,
    )

@app.route('/stock/<symbol>/refresh-finance', methods=['POST'])
@login_required
def refresh_company_finance(symbol):
    """使用者主動更新：平常檢視個股頁只使用本機快取。"""
    code = str(symbol).strip().upper().replace('.TWO', '').replace('.TW', '')
    if code not in STOCK_BY_CODE:
        flash('股票代號不在目前上市櫃名單中。')
        return redirect(url_for('strategy'))
    sent = request.form.get('csrf_token', '')
    expected = session.get('_finance_update_csrf', '')
    if not expected or not hmac.compare_digest(expected, sent):
        flash('財務資料更新驗證失敗，請重新整理頁面再操作。')
        return redirect(url_for('detail', symbol=code) + '?tab=financial#company-info-enhanced')
    scope = request.form.get('scope', 'market')
    if scope not in ('market', 'earnings', 'summary', 'history'):
        flash('未知的更新類型。')
        return redirect(url_for('detail', symbol=code) + '?tab=financial#company-info-enhanced')
    try:
        from refresh_financial_data import (
            refresh_valuations, refresh_earnings,
            refresh_yahoo_metrics, refresh_historical_revenues, refresh_official_eps, refresh_official_prices, refresh_official_revenues,
        )
        if scope == 'market':
            result = refresh_valuations(basedir)
        elif scope == 'earnings':
            result = refresh_earnings(code, basedir)
        elif scope == 'history':
            result = refresh_historical_revenues(code, basedir)
        else:
            # 簡潔版一鍵更新：只補行情、官方估值、EPS、Yahoo 快取；不再耗時下載月營收圖資料。
            # 各來源獨立回報成功/失敗，故某 API 限流不影響其他資料。
            results = [
                refresh_prices(basedir, symbols=[code]),
                refresh_valuations(basedir),
                refresh_official_eps(basedir),
                refresh_yahoo_metrics(code, STOCK_BY_CODE[code].get('Yahoo代號'), basedir),
            ]
            result = {
                'count': sum(item['count'] for item in results),
                'success': [x for item in results for x in item['success']],
                'errors': [x for item in results for x in item['errors']],
            }
        if result['success']:
            flash('成功更新的來源：' + '；'.join(result['success']))
        if result['errors']:
            flash('未成功的來源（可執行「診斷並更新.py」查看）：' + '；'.join(result['errors'])[:900])
        if not result['success'] and not result['errors']:
            flash('這次沒有取得新的數據。請用「診斷並更新.py 股票代號」檢查網路或 API。')
        # 將更新狀態寫入檔案，方便分享錯誤而不需截整張畫面。
        try:
            from pathlib import Path
            from datetime import datetime as _dt
            with (Path(basedir) / '更新診斷結果.txt').open('a', encoding='utf-8') as out:
                out.write(f'[{_dt.now().isoformat(timespec="seconds")}] {code} {scope}\n')
                for line in result.get('success', []):out.write('成功：'+str(line)+'\n')
                for line in result.get('errors', []):out.write('失敗：'+str(line)+'\n')
        except OSError:
            app.logger.warning('無法寫入更新診斷結果')
    except Exception as exc:
        # 避免外部網路服務錯誤使個股頁面整個跳掉。
        app.logger.exception('個股財務資料更新異常：%s', code)
        flash(f'更新失敗，已保留原有資料：{str(exc)[:150]}')
    if scope == 'history':
        return redirect(url_for('detail', symbol=code) + '?tab=financial#company-info-enhanced')
    if scope == 'summary':
        return redirect(url_for('detail', symbol=code) + '#stock-insights')
    return redirect(url_for('detail', symbol=code) + '?tab=financial#company-info-enhanced')


@app.route('/api/kline')
@login_required
def get_kline_api():
    """日／週／月 K 線：Yahoo 先抓、上市櫃官方備援、最後顯示離線快取。

    維持原版 JSONArray 回傳格式，避免破壞 dashboard.html 既有的搜尋 K 線。
    """
    raw = request.args.get('symbol', '').strip().upper()
    code = raw.replace('.TWO', '').replace('.TW', '')
    interval = request.args.get('interval', '1d')
    if code not in STOCK_BY_CODE or interval not in ('1d', '1wk', '1mo'):
        return jsonify([]), 400
    item = STOCK_BY_CODE[code]
    from stock_kline import obtain_kline
    # 後端每次只需要 1 次查價；週月線由已取得日 K 彙整。
    candles, source, note, error = obtain_kline(
        basedir, code, item.get('市場'), item.get('Yahoo代號'), interval,
        force=request.args.get('refresh') == '1',
    )
    if error:
        app.logger.warning('K 線資料取得失敗 %s: %s', code, error)
    response = jsonify(candles)
    response.headers['X-Kline-Source'] = ('cache' if '快取' in source else 'official' if '官方' in source else 'yahoo' if source else 'none')
    response.headers['X-Kline-Status'] = 'unavailable' if error else ('stale' if '離線' in source else 'ok')
    return response

@app.route('/add_trade', methods=['POST'])
@login_required
def add_trade():
    try:
        symbol = request.form.get('symbol', '').upper().strip()
        pure_code = symbol.replace('.TW', '').replace('.TWO', '')
        formatted_symbol = f"{pure_code}.TW" if pure_code.isdigit() else symbol

        new_log = TradeLog(
            symbol=formatted_symbol,
            action=request.form.get('action', '買進'),
            price=float(request.form.get('price', 0)),
            shares=int(request.form.get('shares', 1000)),
            tags=request.form.get('tags', ''),
            user_id=current_user.id
        )
        db.session.add(new_log)
        db.session.commit()
        flash(f"已成功建立 {formatted_symbol} 的交易紀錄！")
    except Exception as e:
        flash(f"新增失敗: {str(e)}")
    return redirect(url_for('index'))


# ==============================
# 刪除選股策略
# ==============================

@app.route('/strategy/<int:strategy_id>/delete', methods=['POST'])
@login_required
def delete_strategy(strategy_id):

    # 找到目前使用者自己的策略
    item = Strategy.query.filter_by(
        id=strategy_id,
        user_id=current_user.id
    ).first_or_404()

    # 刪除策略
    db.session.delete(item)
    db.session.commit()

    flash('選股策略已成功刪除！')

    return redirect(url_for('strategy'))


@app.route('/delete_log/<int:id>')
@login_required
def delete_log(id):
    log = TradeLog.query.get_or_404(id)
    if log.user_id == current_user.id:
        db.session.delete(log)
        db.session.commit()
    return redirect(request.referrer or url_for('index'))



# 組員二新增：即時個股詳情（原本 /stock 功能仍使用穩定的本地快取）
def live_detail(symbol):
    raw_symbol = symbol.upper().strip()
    pure_code = raw_symbol.replace('.TW', '').replace('.TWO', '')
    
    is_tw_stock = pure_code.isdigit()
    formatted_symbol = f"{pure_code}.TW" if is_tw_stock else raw_symbol
    hist_rec = StockHistory.query.filter_by(symbol=formatted_symbol).first()
    if hist_rec:
        hist_rec.viewed_at = datetime.now()
    else:
        db.session.add(StockHistory(symbol=formatted_symbol))
    db.session.commit()

    if request.method == 'POST':
        try:
            new_log = TradeLog(
                symbol=formatted_symbol,
                action=request.form.get('action'),
                price=float(request.form.get('price', 0)),
                shares=int(request.form.get('shares', 1000)),
                tags=request.form.get('tags', ''),
                reason=request.form.get('reason', ''),
                result=float(request.form.get('result') or 0),
                user_id=current_user.id
            )
            db.session.add(new_log)
            db.session.commit()
            flash("新增交易紀錄成功！")
            return redirect(url_for('detail', symbol=formatted_symbol))
        except Exception as e:
            flash(f"紀錄失敗: {str(e)}")

    ticker = yf.Ticker(formatted_symbol)
    try:
        info = ticker.info or {}
    except Exception:
        app.logger.exception("取得 %s 股票資訊失敗", formatted_symbol)
        info = {}

    current_price = info.get('currentPrice') or info.get('regularMarketPrice') or info.get('previousClose')
    if current_price is None and is_tw_stock:
        formatted_symbol = f"{pure_code}.TWO"
        ticker = yf.Ticker(formatted_symbol)
        try:
            info = ticker.info or {}
        except Exception:
            app.logger.exception("取得 %s 股票資訊失敗", formatted_symbol)
            info = {}
        current_price = info.get('currentPrice') or info.get('regularMarketPrice') or info.get('previousClose')

    if not current_price:
        flash("查無此股票資料")
        return redirect(url_for('index'))

    name_zh = TW_STOCKS_DATA.get(pure_code) or (info.get('shortName') if contains_chinese(info.get('shortName')) else translate_to_zh(info.get('shortName') or formatted_symbol))

    # 1. 整理基本面數據
    fundamentals = {
        'pe_ratio': round(info.get('trailingPE'), 2) if info.get('trailingPE') else 'N/A',
        'forward_pe': round(info.get('forwardPE'), 2) if info.get('forwardPE') else 'N/A',
        'eps': round(info.get('trailingEps'), 2) if info.get('trailingEps') else 'N/A',
        'market_cap': f"{info.get('marketCap') / 1e8:,.1f} 億" if info.get('marketCap') else 'N/A',
        'dividend_yield': f"{round(info.get('dividendYield', 0) * 100, 2)}%" if info.get('dividendYield') else 'N/A',
        'pb_ratio': round(info.get('priceToBook'), 2) if info.get('priceToBook') else 'N/A'
    }
        # 2. 取得外部 API 的公司基本資料
    company_info = get_company_info(pure_code) if is_tw_stock else None

        # 3. 取得外部 API 的最近12個月營收
    monthly_revenue = get_monthly_revenue(pure_code) if is_tw_stock else []
       
       
        # 4. K線數據處理
    kline_data = []
    try:
        hist_df = ticker.history(period="3mo")
        if not hist_df.empty:
            hist_df.columns = [c.lower() for c in hist_df.columns]
            for idx, row in hist_df.iterrows():
                time_str = idx.strftime('%Y-%m-%d') if hasattr(idx, 'strftime') else str(idx)[:10]
                kline_data.append({
                    'time': time_str,
                    'open': round(float(row['open']), 2),
                    'high': round(float(row['high']), 2),
                    'low': round(float(row['low']), 2),
                    'close': round(float(row['close']), 2)
                })
    except Exception as e:
        print(f"K線數據讀取失敗: {e}")

    # 3. 營收數據處理
    revenue_comparison = []
    try:
        q_fin = ticker.quarterly_financials
        if is_empty_df(q_fin): q_fin = ticker.quarterly_incomestmt

        if q_fin is not None and not q_fin.empty:
            rev_idx = next((idx for idx in q_fin.index if 'Revenue' in str(idx)), None)
            if rev_idx is not None:
                cols = list(q_fin.columns)
                for i in range(min(4, len(cols))):
                    cur_col = cols[i]
                    prev_col = cols[i+4] if (i+4) < len(cols) else None
                    c_num = safe_float(q_fin.loc[rev_idx, cur_col])
                    p_num = safe_float(q_fin.loc[rev_idx, prev_col]) if prev_col is not None else None

                    yoy_str, yoy_color = "--", "neutral"
                    if c_num and p_num and p_num > 0:
                        yoy_val = round(((c_num - p_num) / p_num) * 100, 2)
                        yoy_str = f"{'+' if yoy_val > 0 else ''}{yoy_val}%"
                        yoy_color = "up" if yoy_val >= 0 else "down"

                    period_str = f"{cur_col.year}-Q{(cur_col.month - 1) // 3 + 1}" if hasattr(cur_col, 'year') else str(cur_col)[:7]

                    revenue_comparison.append({
                        'period': period_str,
                        'current': f"{round(c_num / 1e8, 2):,} 億" if c_num else "--",
                        'previous': f"{round(p_num / 1e8, 2):,} 億" if p_num else "--",
                        'yoy': yoy_str,
                        'yoy_status': yoy_color
                    })
    except Exception as e:
        print(f"營收數據讀取失敗: {e}")

    stock_logs = TradeLog.query.filter_by(symbol=formatted_symbol, user_id=current_user.id).order_by(TradeLog.date_posted.desc()).all()
    
    return render_template('dashboard.html', 
                           page='stock_detail',
                           info={**info, 'name_zh': name_zh, 'symbol': formatted_symbol}, 
                           logs=stock_logs,
                           current=current_price,
                           fundamentals=fundamentals,
                           company_info=company_info,       
                           monthly_revenue=monthly_revenue,  
                           kline_json=json.dumps(kline_data),
                           revenues=revenue_comparison,
                           username=current_user.username)

with app.app_context():
    db.create_all()
    columns = [
        column["name"]
        for column in inspect(db.engine).get_columns("strategy")
    ]

    if "min_price" not in columns:
        with db.engine.begin() as connection:
            connection.execute(text(
                "ALTER TABLE strategy ADD COLUMN min_price FLOAT DEFAULT 0"
            ))
    # 舊策略當初沒記錄最低價，無法可靠還原，保留現有資料；
    # 請重新建立需要價格下限的策略。

    if "industry" not in columns:
        with db.engine.begin() as connection:
            connection.execute(
                text(
                    "ALTER TABLE strategy "
                    "ADD COLUMN industry VARCHAR(30) "
                    "DEFAULT '不限產業'"
                )
            )


if __name__ == '__main__':
    app.run(host='127.0.0.1', debug=False)